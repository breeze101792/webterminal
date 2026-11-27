"""One PTY from fork to reap: the child, the master fd, and teardown.

This is the only module allowed to fork.  The supervisor thread is the sole
owner of the master fd, the pid, and every call that acts on them.
"""

from __future__ import annotations

import ctypes
import errno
import logging
import os
import queue
import selectors
import signal
import termios
import threading
import time
from typing import Any

from .config import Limits, Target

logger = logging.getLogger(__name__)

DEFAULT_ROWS = 24
DEFAULT_COLS = 80
SELECT_TICK_S = 0.2
PAUSE_SLEEP_S = 0.05
RESIZE_MIN_INTERVAL_S = 0.05
HUP_WAIT_S = 2.0
TERM_WAIT_S = 2.0
KILL_WAIT_S = 1.0
REAP_POLL_S = 0.02
PR_SET_PDEATHSIG = 1

_END = object()
_libc: Any = None


class SpawnError(Exception):
    """The PTY or child could not be started."""


class TerminalSession:
    """One child under one PTY, with an input queue, an output queue, and a clock."""

    def __init__(self, target: Target, limits: Limits, stopping: threading.Event) -> None:
        self._target = target
        self._limits = limits
        self._stopping = stopping

        self._input: queue.SimpleQueue[bytes] = queue.SimpleQueue()
        self._output: queue.SimpleQueue[object] = queue.SimpleQueue()
        self._counter_lock = threading.Lock()
        self._input_pending = 0
        self._output_pending = 0
        self._pending_input = bytearray()

        self._stop_event = threading.Event()
        self._pid_ready = threading.Event()
        self._close_reason = ""
        self._started = False
        self._start_error: str | None = None
        self._thread: threading.Thread | None = None

        self._master = -1
        self._pid = 0
        self._owner_tid = 0
        self._exit_status: int | None = None
        self._done = False
        self._finished = False
        self._torn_down = False
        self._child_reaped = False
        self._eof = False
        self._reading_paused = False

        self._pending_resize: tuple[int, int] | None = None
        self._applied_size = (DEFAULT_ROWS, DEFAULT_COLS)
        self._last_resize_ioctl = 0.0

        now = time.monotonic()
        self._last_pty_output = now
        self._last_send_progress = now
        self.last_client_input = now

    # ------------------------------------------------------------------ start

    def start(self, timeout: float = 5.0) -> int:
        """Fork the target in the supervisor thread and return its pid."""

        if self._started:
            raise RuntimeError("TerminalSession.start() may be called once")
        self._started = True
        now = time.monotonic()
        self._last_pty_output = now
        self._last_send_progress = now
        self.last_client_input = now

        self._thread = threading.Thread(
            target=self._supervisor_main,
            name=f"wt-supervisor-{self._target.id}",
            daemon=True,
        )
        try:
            self._thread.start()
        except BaseException as exc:
            self._start_error = f"{type(exc).__name__}: {exc}"
            self._thread = None
            self._finish()
            raise SpawnError(self._start_error) from exc

        if not self._pid_ready.wait(timeout):
            self.request_stop("error")
            self._thread.join(1.0)
            raise SpawnError("timed out waiting for the child")
        if self._start_error is not None:
            raise SpawnError(self._start_error)
        return self._pid

    def _supervisor_main(self) -> None:
        spawned = False
        try:
            self._spawn()
            spawned = True
            self._run_loop()
        except BaseException as exc:
            if spawned:
                logger.exception("supervisor failed target=%s", self._target.id)
                self.request_stop("error")
            else:
                self._start_error = f"{type(exc).__name__}: {exc}"
                logger.error("spawn failed target=%s: %s", self._target.id, self._start_error)
        finally:
            try:
                if self._master != -1 or self._pid > 0:
                    self._teardown()
            except BaseException:
                logger.exception("teardown failed target=%s", self._target.id)
            finally:
                self._finish()

    def _spawn(self) -> None:
        master, slave = os.openpty()
        self._master = master
        try:
            os.set_blocking(master, False)
            termios.tcsetwinsize(slave, (DEFAULT_ROWS, DEFAULT_COLS))
            parent_pid = os.getpid()
            env = self._exec_env()
            _load_libc()
            pid = os.fork()
        except BaseException:
            _safe_close(slave)
            self._close_master()
            raise

        if pid == 0:
            self._child_body(master, slave, parent_pid, env)
            os._exit(127)  # unreachable; _child_body always exits

        self._pid = pid
        self._owner_tid = threading.get_ident()
        _safe_close(slave)
        self._pid_ready.set()

    def _child_body(self, master: int, slave: int, parent_pid: int, env: dict[str, str]) -> None:
        try:
            os.close(master)
            os.login_tty(slave)
            _set_pdeathsig(signal.SIGKILL)
            if os.getppid() != parent_pid:
                os._exit(1)
            if self._target.cwd:
                os.chdir(self._target.cwd)
            os.execvpe(self._target.argv[0], list(self._target.argv), env)
        finally:
            os._exit(127)

    def _exec_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.update(self._target.env)
        if "TERM" not in self._target.env:
            env["TERM"] = "xterm-256color"
        return env

    # -------------------------------------------------------------- supervisor

    def _run_loop(self) -> None:
        self._check_owner()
        selector = selectors.DefaultSelector()
        selector.register(self._master, selectors.EVENT_READ)
        try:
            while True:
                if self._stopping.is_set():
                    self.request_stop("shutdown")
                if self._stop_event.is_set():
                    break

                now = time.monotonic()
                self._apply_resize(now)
                self._drain_input()
                self._update_pause()

                if self._reading_paused:
                    time.sleep(PAUSE_SLEEP_S)
                else:
                    if selector.select(SELECT_TICK_S):
                        self._read_master()

                if self._eof:
                    self._reap_once()
                    self.request_stop("child")
                    break
                if self._reap_once():
                    self.request_stop("child")
                    break
        finally:
            selector.close()

    def _update_pause(self) -> None:
        with self._counter_lock:
            pending = self._output_pending
        if self._reading_paused:
            if pending <= self._limits.output_low_water:
                self._reading_paused = False
        elif pending >= self._limits.output_high_water:
            self._reading_paused = True

    def _read_master(self) -> None:
        self._check_owner()
        try:
            chunk = os.read(self._master, self._limits.frame_bytes)
        except BlockingIOError:
            return
        except OSError as exc:
            if exc.errno != errno.EIO:
                logger.warning(
                    "ERR-TERM-0001: read failed target=%s pid=%s: %s",
                    self._target.id,
                    self._pid,
                    exc,
                )
            self._eof = True
            return

        if not chunk:
            self._eof = True
            return

        self._last_pty_output = time.monotonic()
        with self._counter_lock:
            self._output_pending += len(chunk)
            pending = self._output_pending
        if pending > self._limits.output_high_water + self._limits.frame_bytes:
            with self._counter_lock:
                self._output_pending -= len(chunk)
            logger.error(
                "ERR-TERM-0005: output queue over high water target=%s pid=%s",
                self._target.id,
                self._pid,
            )
            self.request_stop("error")
            return
        try:
            self._output.put_nowait(chunk)
        except queue.Full:  # pragma: no cover - SimpleQueue is unbounded
            with self._counter_lock:
                self._output_pending -= len(chunk)
            logger.error(
                "ERR-TERM-0005: output queue full target=%s pid=%s",
                self._target.id,
                self._pid,
            )
            self.request_stop("error")

    def _drain_input(self) -> None:
        self._check_owner()
        while True:
            try:
                chunk = self._input.get_nowait()
            except queue.Empty:
                break
            self._pending_input.extend(chunk)

        if not self._pending_input or self._master == -1:
            return
        try:
            written = os.write(self._master, self._pending_input)
        except BlockingIOError:
            return
        except OSError as exc:
            logger.warning(
                "ERR-TERM-0002: write failed target=%s pid=%s: %s",
                self._target.id,
                self._pid,
                exc,
            )
            self._eof = True
            return
        if written:
            del self._pending_input[:written]
            with self._counter_lock:
                self._input_pending = max(0, self._input_pending - written)

    def _apply_resize(self, now: float) -> None:
        self._check_owner()
        requested = self._pending_resize
        if requested is None or requested == self._applied_size:
            return
        if now - self._last_resize_ioctl < RESIZE_MIN_INTERVAL_S:
            return
        if self._master == -1:
            return
        try:
            termios.tcsetwinsize(self._master, requested)
        except OSError as exc:
            logger.warning(
                "ERR-TERM-0004: resize failed target=%s pid=%s: %s",
                self._target.id,
                self._pid,
                exc,
            )
            return
        self._applied_size = requested
        self._last_resize_ioctl = now

    def _reap_once(self) -> bool:
        self._check_owner()
        if self._child_reaped or self._pid <= 0:
            return True
        try:
            waited_pid, status = os.waitpid(self._pid, os.WNOHANG)
        except ChildProcessError:
            self._child_reaped = True
            return True
        except OSError as exc:
            if exc.errno == errno.EINTR:
                return False
            logger.warning(
                "waitpid failed target=%s pid=%s: %s", self._target.id, self._pid, exc
            )
            self._child_reaped = True
            return True
        if waited_pid == self._pid:
            self._child_reaped = True
            self._exit_status = os.waitstatus_to_exitcode(status)
            return True
        return False

    # ---------------------------------------------------------------- teardown

    def _teardown(self) -> None:
        if self._torn_down:
            return
        self._torn_down = True

        fd = self._master
        if fd != -1:
            try:
                foreground = os.tcgetpgrp(fd)
            except OSError:
                foreground = -1
            own_pgrp = os.getpgrp()
            for pgrp in {foreground, self._pid}:
                if pgrp > 0 and pgrp != own_pgrp:
                    self._killpg(pgrp, signal.SIGHUP)
            self._close_master()

        if self._pid > 0 and not self._child_reaped:
            if not self._poll_reap(HUP_WAIT_S):
                self._killpg(self._pid, signal.SIGTERM)
                if not self._poll_reap(TERM_WAIT_S):
                    self._killpg(self._pid, signal.SIGKILL)
                    if not self._poll_reap(KILL_WAIT_S):
                        logger.error(
                            "ERR-TERM-0003: unreapable child target=%s pid=%s",
                            self._target.id,
                            self._pid,
                        )

    def _poll_reap(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while True:
            if self._reap_once():
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(REAP_POLL_S)

    def _close_master(self) -> None:
        fd = self._master
        if fd == -1:
            return
        try:
            os.close(fd)
        except OSError as exc:
            logger.warning("closing master %s failed: %s", fd, exc)
        finally:
            self._master = -1

    def _killpg(self, pgrp: int, sig: int) -> None:
        try:
            os.killpg(pgrp, sig)
        except OSError:
            pass

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._done = True
        try:
            self._output.put_nowait(_END)
        except queue.Full:  # pragma: no cover
            pass
        self._pid_ready.set()

    def _check_owner(self) -> None:
        if self._owner_tid and threading.get_ident() != self._owner_tid:
            raise RuntimeError("master fd touched outside the supervisor thread")

    # ---------------------------------------------------------------- public

    def feed(self, data: bytes) -> None:
        """Queue terminal input; overflow aborts the session with ``4003``."""

        if not data:
            return
        with self._counter_lock:
            if self._input_pending + len(data) > self._limits.input_cap_bytes:
                overflow = True
            else:
                overflow = False
                self._input_pending += len(data)
        if overflow:
            self.request_stop("overflow")
            return
        self._input.put(data)

    def resize(self, rows: int, cols: int) -> None:
        """Record a new window size; invalid values are logged and ignored."""

        if not valid_size(rows) or not valid_size(cols):
            logger.warning(
                "ignoring invalid resize target=%s rows=%r cols=%r",
                self._target.id,
                rows,
                cols,
            )
            return
        self._pending_resize = (rows, cols)

    def next_output(self, timeout: float) -> bytes | None:
        """Return the next output chunk, or None on a timeout or end sentinel."""

        try:
            item = self._output.get(timeout=timeout)
        except queue.Empty:
            return None
        if item is _END:
            return None
        chunk = bytes(item)  # type: ignore[arg-type]
        with self._counter_lock:
            self._output_pending = max(0, self._output_pending - len(chunk))
        return chunk

    def mark_progress(self) -> None:
        """Called by the sender after a completed WebSocket send."""

        self._last_send_progress = time.monotonic()

    def last_progress(self) -> float:
        """Monotonic time of the last completed send."""

        return self._last_send_progress

    def output_pending(self) -> bool:
        """True while output is queued for the sender."""

        with self._counter_lock:
            return self._output_pending > 0

    def request_stop(self, reason: str) -> None:
        """Ask the supervisor to tear down; the first reason wins."""

        if not self._stop_event.is_set():
            self._close_reason = reason
        self._stop_event.set()

    def wait(self, timeout: float) -> bool:
        """Join the supervisor; False means it is stuck."""

        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    @property
    def pid(self) -> int:
        return self._pid

    @property
    def done(self) -> bool:
        return self._done

    @property
    def exit_status(self) -> int | None:
        return self._exit_status

    @property
    def close_reason(self) -> str:
        return self._close_reason

    @property
    def last_pty_output(self) -> float:
        return self._last_pty_output


def valid_size(value: object) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1 <= value <= 65535
    )


def _safe_close(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


def _load_libc() -> Any:
    global _libc
    if _libc is None:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl.argtypes = [
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        libc.prctl.restype = ctypes.c_int
        _libc = libc
    return _libc


def _set_pdeathsig(sig: int) -> None:
    if _libc is not None:
        _libc.prctl(PR_SET_PDEATHSIG, sig, 0, 0, 0)
