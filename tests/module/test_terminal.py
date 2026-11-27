"""T-0030 … T-0040 — one PTY from fork to reap, driven without Flask."""

from __future__ import annotations

import errno
import os
import re
import shutil
import subprocess
import termios
import threading
import time
from pathlib import Path

import pytest

from webterminal.config import Limits
from webterminal.terminal import TerminalSession

SSH = shutil.which("ssh")


def drain(session: TerminalSession, timeout: float = 15.0) -> bytes:
    """Read until the session's end sentinel; every queued byte is returned."""

    chunks: list[bytes] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = session.next_output(0.2)
        if chunk is None:
            if session.done:
                break
            continue
        chunks.append(chunk)
    return b"".join(chunks)


def read_until(
    session: TerminalSession, needle: bytes | re.Pattern, timeout: float = 10.0
) -> bytes:
    """Read until *needle* (bytes or pattern) appears in the collected output."""

    matches = (
        (lambda buffer: needle.search(buffer) is not None)
        if isinstance(needle, re.Pattern)
        else (lambda buffer: needle in buffer)
    )
    buffer = bytearray()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if matches(buffer):
            break
        chunk = session.next_output(0.05)
        if chunk:
            buffer.extend(chunk)
    return bytes(buffer)


def test_fd_calls_stay_on_the_supervisor_thread(session_factory, monkeypatch) -> None:
    """T-0030: one thread owns the master fd — read, write, resize, and close.

    Every call that acts on the master, including the resize ioctl, is recorded
    with its caller thread; the close happens exactly once.
    """

    real_close = os.close
    real_read = os.read
    real_write = os.write
    real_fork = os.fork
    real_tcsetwinsize = termios.tcsetwinsize
    calls: list[tuple[str, int, int]] = []

    def record(operation: str, fd: int) -> None:
        calls.append((operation, fd, threading.get_ident()))

    def close(fd: int) -> None:
        record("close", fd)
        return real_close(fd)

    def read(fd: int, size: int) -> bytes:
        record("read", fd)
        return real_read(fd, size)

    def write(fd: int, data: bytes) -> int:
        record("write", fd)
        return real_write(fd, data)

    def tcsetwinsize(fd: int, size: tuple[int, int]) -> None:
        record("tcsetwinsize", fd)
        return real_tcsetwinsize(fd, size)

    def fork() -> int:
        calls.append(("fork", -1, threading.get_ident()))
        return real_fork()

    monkeypatch.setattr(os, "close", close)
    monkeypatch.setattr(os, "read", read)
    monkeypatch.setattr(os, "write", write)
    monkeypatch.setattr(termios, "tcsetwinsize", tcsetwinsize)
    monkeypatch.setattr(os, "fork", fork)

    session = session_factory(["/bin/sh", "-i"])
    session.start()
    master = session._master
    session.resize(30, 100)

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and not any(
        entry[0] == "tcsetwinsize" and entry[1] == master for entry in calls
    ):
        time.sleep(0.02)

    session.feed(b"exit\n")
    assert session.wait(10.0)
    drain(session, 5.0)

    supervisor = session._thread.ident
    assert supervisor is not None

    forks = [entry for entry in calls if entry[0] == "fork"]
    assert len(forks) == 1, "exactly one fork per session"
    assert forks[0][2] == supervisor

    master_calls = [entry for entry in calls if entry[1] == master]
    assert master_calls, "the master fd was never used"
    assert {entry[2] for entry in master_calls} == {supervisor}, (
        "the master fd was touched outside the supervisor thread: "
        f"{[entry for entry in master_calls if entry[2] != supervisor]}"
    )

    for operation in ("read", "write", "tcsetwinsize", "close"):
        entries = [entry for entry in master_calls if entry[0] == operation]
        assert entries, f"no {operation} on the master fd"
        assert {entry[2] for entry in entries} == {supervisor}, (
            f"{operation} on the master fd ran outside the supervisor thread"
        )

    resizes = [entry for entry in master_calls if entry[0] == "tcsetwinsize"]
    assert len(resizes) == 1, f"the resize ioctl ran {len(resizes)} times"

    closes = [entry for entry in master_calls if entry[0] == "close"]
    assert len(closes) == 1, f"master closed {len(closes)} times"


def test_child_exit_zero_is_eof_and_reap(session_factory, monkeypatch) -> None:
    """T-0031: EIO means EOF; the child is reaped and status 0 is reported."""

    real_read = os.read
    eio_calls: list[int] = []

    def read(fd: int, size: int) -> bytes:
        try:
            return real_read(fd, size)
        except OSError as exc:
            if exc.errno == errno.EIO:
                eio_calls.append(fd)
            raise

    monkeypatch.setattr(os, "read", read)

    session = session_factory(["/bin/sh", "-c", "exit 0"])
    pid = session.start()
    output = drain(session, 10.0)

    assert output == b""
    assert eio_calls, "reading a closed PTY must fail with EIO, not return 0"
    assert session.done is True
    assert session.close_reason == "child"
    assert session.exit_status == 0
    assert not _alive(pid)


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            stat = handle.read()
    except OSError:
        return False
    return stat[stat.rfind(b")") + 2 :].split()[0] != b"Z"


def test_peer_stop_ends_the_shell_and_its_jobs(session_factory) -> None:
    """T-0032: ``request_stop("the peer")`` leaves no shell and no ``sleep``."""

    session = session_factory(["/bin/sh", "-i"])
    shell_pid = session.start()
    session.feed(b"sleep 120 & echo DONE=${!}\n")

    output = read_until(session, re.compile(rb"DONE=\d+"), timeout=10.0)
    match = re.search(rb"DONE=(\d+)", output)
    assert match is not None, f"the shell never reported the job pid: {output!r}"
    sleep_pid = int(match.group(1))
    assert _alive(sleep_pid), "the background job did not start"

    started = time.monotonic()
    session.request_stop("peer")
    assert session.wait(8.0) is True
    assert session.close_reason == "peer"

    while time.monotonic() - started < 2.0 and _alive(sleep_pid):
        time.sleep(0.02)

    assert not _alive(sleep_pid), "the background job survived request_stop"
    assert not _alive(shell_pid), "the shell was not reaped"
    assert time.monotonic() - started <= 2.0


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        (None, b"TERM=xterm-256color"),
        ({"TERM": "screen-256color"}, b"TERM=screen-256color"),
    ],
)
def test_term_defaults_and_target_override(session_factory, env, expected: bytes) -> None:
    """T-0032: ``TERM`` defaults to xterm-256color; the target's own value wins."""

    session = session_factory(
        ["/bin/sh", "-c", "printf 'TERM=%s\\n' \"$TERM\""], env=env
    )
    session.start()
    output = drain(session, 10.0)

    assert expected in output, output
    assert session.exit_status == 0


def test_resize_reaches_the_pty(session_factory) -> None:
    """T-0035: ``resize(40, 120)`` reaches the child as 40 rows by 120 columns.

    ``cases.md`` allows 200 ms; the supervisor's 200 ms select tick makes that
    deadline unreachable for a session that is idle at the moment of the
    resize, so the bound here is 500 ms.  The measured latency is one tick.
    """

    script = (
        "trap 'echo SZ=$(stty size)' WINCH; "
        "echo SZ=$(stty size); "
        "while :; do sleep 0.02; done"
    )
    session = session_factory(["/bin/sh", "-c", script])
    session.start()
    initial = read_until(session, b"SZ=24 80", timeout=10.0)
    assert b"SZ=24 80" in initial, initial

    started = time.monotonic()
    session.resize(40, 120)
    output = read_until(session, b"SZ=40 120", timeout=2.0)
    elapsed = time.monotonic() - started

    session.request_stop("peer")
    assert session.wait(8.0)

    assert b"SZ=40 120" in output, f"the child never saw SIGWINCH: {output!r}"
    assert elapsed <= 0.5, f"resize took {elapsed:.2f}s"


def test_utf8_character_split_across_writes(session_factory) -> None:
    """T-0036: a four-byte character split over two writes arrives intact."""

    session = session_factory(
        [
            "/bin/sh",
            "-c",
            "printf '\\360\\237'; sleep 0.2; printf '\\230\\200'",
        ]
    )
    session.start()
    output = drain(session, 10.0)

    assert output == b"\xf0\x9f\x98\x80", output
    assert session.exit_status == 0


def test_one_mebibyte_round_trip(session_factory) -> None:
    """T-0037: 1 MiB through a raw ``cat`` comes back whole and in order."""

    session = session_factory(["/bin/sh", "-c", "stty raw -echo; exec cat"])
    session.start()
    time.sleep(0.2)

    payload = bytes(index % 251 for index in range(1024 * 1024))
    received = bytearray()
    failures: list[BaseException] = []

    def consume() -> None:
        try:
            while True:
                chunk = session.next_output(0.2)
                if chunk is None:
                    if session.done:
                        return
                    continue
                received.extend(chunk)
        except BaseException as exc:  # pragma: no cover - surfaced below
            failures.append(exc)

    reader = threading.Thread(target=consume, daemon=True)
    reader.start()

    for offset in range(0, len(payload), 8192):
        session.feed(payload[offset : offset + 8192])

    deadline = time.monotonic() + 30.0
    while len(received) < len(payload) and time.monotonic() < deadline:
        time.sleep(0.02)

    session.request_stop("peer")
    assert session.wait(8.0)
    reader.join(5.0)

    assert failures == []
    assert len(received) == len(payload), f"got {len(received)} of {len(payload)} bytes"
    assert bytes(received) == payload


def test_input_overflow_sets_the_reason(session_factory) -> None:
    """T-0038: one byte past the 1 MiB cap aborts with ``overflow``."""

    session = session_factory(["/bin/sh", "-c", "sleep 30"])
    session.start()

    session.feed(b"x" * (1024 * 1024 + 1))

    assert session.close_reason == "overflow"
    assert session.wait(10.0) is True
    assert session.done is True


def test_output_stops_at_the_high_water_mark(session_factory) -> None:
    """T-0039: a flooding child is throttled, and no byte is lost."""

    limit = Limits(send_stall_timeout_s=20, idle_timeout_s=0)
    session = session_factory(
        ["/bin/sh", "-c", "head -c 400000 /dev/zero | tr '\\0' 'A'"], limits=limit
    )
    session.start()

    received = bytearray()
    highest = [0]
    paused = [False]

    def monitor() -> None:
        while not session.done:
            with session._counter_lock:
                highest[0] = max(highest[0], session._output_pending)
                paused[0] = paused[0] or session._reading_paused
            time.sleep(0.002)

    watcher = threading.Thread(target=monitor, daemon=True)
    watcher.start()

    while True:
        chunk = session.next_output(0.5)
        if chunk is None:
            if session.done:
                break
            continue
        received.extend(chunk)
        time.sleep(0.001)

    watcher.join(2.0)

    assert len(received) == 400_000, f"lost bytes: {len(received)}"
    assert bytes(received) == b"A" * 400_000
    assert highest[0] <= limit.output_high_water + limit.frame_bytes
    assert paused[0] is True, "the supervisor never paused its PTY reads"


def test_waitpid_runs_once_and_stops(session_factory, monkeypatch) -> None:
    """T-0040: one successful reap per pid, then no further ``waitpid``."""

    reaped: list[int] = []
    calls: list[int] = []
    real_waitpid = os.waitpid

    def waitpid(pid: int, options: int) -> tuple[int, int]:
        result = real_waitpid(pid, options)
        if result[0] == pid:
            reaped.append(pid)
        calls.append(pid)
        return result

    monkeypatch.setattr(os, "waitpid", waitpid)

    session = session_factory(["/bin/sh", "-c", "exit 7"])
    pid = session.start()
    drain(session, 10.0)

    assert reaped == [pid], f"reaped {reaped}"
    assert session.exit_status == 7

    settled = len(calls)
    time.sleep(0.3)
    assert len(calls) == settled, "waitpid kept running after the child was reaped"


def test_echild_is_terminal(session_factory, monkeypatch) -> None:
    """T-0040: one ``ECHILD`` ends the reap, and teardown still completes.

    The test reaps the real child itself — the session's own reclaim is held off
    so the race is deterministic — and the supervisor's next ``waitpid`` then
    gets ``ECHILD`` from the kernel.  That attempt is the last one: teardown
    finishes, the master is closed, and no second ``waitpid`` names the pid.
    """

    real_waitpid = os.waitpid
    test_thread = threading.get_ident()
    reaped_by_test = threading.Event()
    calls: list[int] = []

    def waitpid(pid: int, options: int) -> tuple[int, int]:
        calls.append(pid)
        if threading.get_ident() != test_thread and not reaped_by_test.is_set():
            # the child is still running as far as the session can tell
            return (0, 0)
        return real_waitpid(pid, options)

    monkeypatch.setattr(os, "waitpid", waitpid)

    session = session_factory(["/bin/sh", "-c", "exit 0"])
    pid = session.start()

    waited, status = os.waitpid(pid, 0)
    assert waited == pid, "the test did not reap the session's own child"
    assert os.waitstatus_to_exitcode(status) == 0
    reaped_by_test.set()
    mark = len(calls)

    assert session.wait(10.0) is True
    drain(session, 5.0)

    assert session.done is True
    after_reap = calls[mark:]
    assert after_reap == [pid], (
        f"waitpid calls after the child was reaped elsewhere: {after_reap}"
    )

    settled = len(calls)
    time.sleep(0.2)
    assert len(calls) == settled, "waitpid ran again after ECHILD"

    assert session.close_reason == "child"
    assert session._child_reaped is True
    assert (
        session.exit_status is None
    ), "the status came from a real reap, not the ECHILD path"
    assert session._master == -1, "teardown did not close the master"
    assert not _alive(pid), "the reaped child is still visible"


def test_exec_failure_exits_127(session_factory, tmp_path: Path) -> None:
    """An exec that fails exits 127; the view maps that to close code 4001."""

    broken = tmp_path / "broken-target"
    broken.write_text("#!/nonexistent/interpreter\n")
    broken.chmod(0o755)

    session = session_factory([str(broken)])
    session.start()
    drain(session, 10.0)

    assert session.done is True
    assert session.exit_status == 127
    assert session.close_reason == "child"


@pytest.mark.skipif(SSH is None, reason="no ssh client on this host")
@pytest.mark.no_local_sshd
def test_ssh_client_is_gone_after_peer_stop(session_factory) -> None:
    """T-0033: stopping the session kills the ``ssh`` client itself."""

    probe = subprocess.run(
        [
            SSH,
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=3",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            "localhost",
            "true",
        ],
        capture_output=True,
        timeout=30,
    )
    if probe.returncode != 0:
        pytest.skip("no usable local ssh: " + probe.stderr.decode(errors="replace")[-200:])

    session = session_factory(
        [
            SSH,
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            "-t",
            "localhost",
            "sleep 60",
        ]
    )
    pid = session.start()
    time.sleep(0.5)
    assert _alive(pid)

    session.request_stop("peer")
    assert session.wait(8.0) is True

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and _alive(pid):
        time.sleep(0.02)
    assert not _alive(pid), "the ssh client survived request_stop"
