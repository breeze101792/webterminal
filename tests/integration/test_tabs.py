"""T-0090 … T-0094 — several sockets from one client, and how they end."""

from __future__ import annotations

import asyncio
import os
import threading
import time

import pytest

from conftest import (
    fd_count,
    raw_upgrade,
    target,
    thread_count,
    wait_for_used,
    wait_until,
)


def _open_sessions(live, cookie: str, count: int, target_id: str = "local"):
    sessions = []
    for _ in range(count):
        opened = raw_upgrade(live.base_url, target_id, cookie=cookie, origin=live.origin)
        assert opened.status == 101, f"upgrade {len(sessions) + 1} failed: {opened.status}"
        sessions.append(opened)
    return sessions


def test_eight_sockets_then_a_ninth(server_factory) -> None:
    """T-0090: eight upgrades, eight pids, ``used == 8``, the ninth is 503."""

    live = server_factory(server={"max_sessions": 8})
    cookie = live.login()

    sessions = _open_sessions(live, cookie, 8)
    assert wait_until(lambda: len(live.session_pids()) == 8, timeout=8.0)

    pids = live.session_pids()
    assert len(set(pids)) == 8, f"pids are not distinct: {pids}"
    assert live.capacity(cookie)["used"] == 8

    ninth = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert ninth.status == 503
    ninth.close()
    assert len(live.session_pids()) == 8

    for session in sessions:
        session.close()
    assert wait_for_used(live, 0, timeout=8.0) is not None


def test_a_slot_is_reused_immediately(server_factory) -> None:
    """T-0091: closing one of eight frees its slot; ``used`` never exceeds 8."""

    live = server_factory(server={"max_sessions": 8})
    cookie = live.login()

    sessions = _open_sessions(live, cookie, 8)
    assert wait_until(lambda: len(live.session_pids()) == 8, timeout=8.0)

    sessions[-1].close()
    assert wait_for_used(live, 7, timeout=8.0) is not None

    replacement = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert replacement.status == 101
    assert live.capacity(cookie)["used"] <= 8
    assert wait_until(lambda: len(live.session_pids()) == 8, timeout=8.0)

    for session in sessions[:-1] + [replacement]:
        session.close()
    assert wait_for_used(live, 0, timeout=8.0) is not None


async def _stream_until(url: str, cookie: str, origin: str, stop: threading.Event) -> dict:
    """Receive from one socket until *stop*; report bytes and an unexpected close."""

    import websockets
    from websockets.exceptions import ConnectionClosed

    report = {"frames": 0, "closed": False}
    async with websockets.connect(
        url, additional_headers={"Cookie": cookie, "Origin": origin}, max_size=None
    ) as connection:
        await connection.send(b"while :; do echo tick; sleep 0.05; done\n")
        try:
            while not stop.is_set():
                try:
                    await asyncio.wait_for(connection.recv(), 0.2)
                except asyncio.TimeoutError:
                    continue
                report["frames"] += 1
        except ConnectionClosed:
            report["closed"] = True
    return report


def test_one_child_ending_leaves_the_other_session(server_factory) -> None:
    """T-0092: one session exits, the other keeps streaming, ``used == 1``."""

    live = server_factory(server={"max_sessions": 2})
    cookie = live.login()
    origin = live.origin

    async def scenario() -> tuple:
        import websockets
        from websockets.exceptions import ConnectionClosed

        url = live.ws_url("local")
        headers = {"Cookie": cookie, "Origin": origin}
        async with websockets.connect(url, additional_headers=headers, max_size=None) as ending:
            async with websockets.connect(url, additional_headers=headers, max_size=None) as alive:
                await alive.send(b"while :; do echo tick; sleep 0.05; done\n")
                await asyncio.wait_for(alive.recv(), 10.0)
                await ending.send(b"exit 3\n")
                code = None
                try:
                    while True:
                        await asyncio.wait_for(ending.recv(), 15.0)
                except ConnectionClosed as exc:
                    code = exc.rcvd.code if exc.rcvd is not None else None
                during = live.capacity(cookie)
                frames = 0
                for _ in range(3):
                    await asyncio.wait_for(alive.recv(), 5.0)
                    frames += 1
                return code, during, frames

    code, during, frames = asyncio.run(asyncio.wait_for(scenario(), timeout=45.0))

    assert code == 4001, f"the exiting session closed with {code}"
    assert frames == 3, "the surviving session stopped streaming"
    assert during["used"] == 1, during
    assert wait_for_used(live, 0) is not None


@pytest.mark.slow
def test_only_the_stalled_session_aborts(server_factory) -> None:
    """T-0093: one client stops reading; the other keeps receiving."""

    live = server_factory(
        server={"max_sessions": 2, "send_stall_timeout_s": 5},
        target=[
            target("local", ["/bin/sh", "-i"], "Local shell"),
            target("flood", ["/bin/sh", "-c", "yes"], "flood"),
        ],
    )
    cookie = live.login()

    stalled = raw_upgrade(live.base_url, "flood", cookie=cookie, origin=live.origin)
    assert stalled.status == 101
    assert wait_until(lambda: len(live.session_pids()) == 1, timeout=8.0)

    stop = threading.Event()
    report: dict = {}

    def stream() -> None:
        report.update(
            asyncio.run(
                asyncio.wait_for(
                    _stream_until(live.ws_url("local"), cookie, live.origin, stop),
                    timeout=45.0,
                )
            )
        )

    reader = threading.Thread(target=stream)
    reader.start()
    assert wait_until(lambda: len(live.session_pids()) == 2, timeout=8.0)

    worker = live.worker_pids()[0]
    threads_with_two = thread_count(worker)

    started = time.monotonic()
    state = wait_for_used(live, 1, timeout=12.0)
    elapsed = time.monotonic() - started
    stalled.close()

    stop.set()
    reader.join(15.0)

    assert state is not None, "the stalled session never released its slot"
    assert 4.0 <= elapsed <= 10.0, f"the stall abort took {elapsed:.1f}s"
    assert report.get("closed") is False, "the reading session was closed too"
    assert report.get("frames", 0) > 0, "the reading session received nothing"
    assert thread_count(worker) <= threads_with_two - 2, (
        "the stalled session's supervisor and sender threads are still running"
    )

    assert wait_for_used(live, 0) is not None


def test_four_sockets_closed_together_leave_nothing(server_factory) -> None:
    """T-0094: four closes in 50 ms tear down within 6 s, with no fd or zombie."""

    live = server_factory(server={"max_sessions": 4})
    cookie = live.login()

    live.request("/login")
    worker = live.worker_pids()[0]
    fds_before = fd_count(worker)

    sessions = _open_sessions(live, cookie, 4)
    assert wait_until(lambda: len(live.session_pids()) == 4, timeout=8.0)
    pids = live.session_pids()

    started = time.monotonic()
    for session in sessions:
        session.close()
    closed_within = time.monotonic() - started
    assert closed_within < 0.05 + 0.05, "closing four sockets took too long"

    assert wait_for_used(live, 0, timeout=6.0) is not None
    assert time.monotonic() - started <= 6.0

    assert live.session_pids() == []
    for pid in pids:
        assert not os.path.exists(f"/proc/{pid}"), f"pid {pid} survived teardown"
    assert wait_until(lambda: fd_count(worker) == fds_before, timeout=5.0), (
        f"fds leaked: {fds_before} before, {fd_count(worker)} after"
    )
