"""T-0056 … T-0059 — close codes, the idle clock, overflow, and the stall abort."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from conftest import raw_upgrade, target, wait_for_used


def _code(url: str, cookie: str, origin: str, *, send=None, timeout: float = 30.0):
    from conftest import ws_close_code

    return asyncio.run(
        asyncio.wait_for(
            ws_close_code(url, cookie=cookie, origin=origin, send=send), timeout=timeout
        )
    )


@pytest.fixture
def session_server(tmp_path: Path, server_factory):
    """Four live sessions; a two second idle clock; a five second stall floor."""

    broken = tmp_path / "broken-target"
    broken.write_text("#!/nonexistent/interpreter\n")
    broken.chmod(0o755)

    return server_factory(
        server={
            "max_sessions": 4,
            "idle_timeout_s": 2,
            "send_stall_timeout_s": 5,
        },
        target=[
            target("local", ["/bin/sh", "-i"], "Local shell"),
            target("clean", ["/bin/sh", "-c", "exit 0"], "exit 0"),
            target("exit3", ["/bin/sh", "-c", "exit 3"], "exit 3"),
            target("flood", ["/bin/sh", "-c", "yes"], "flood"),
            target("broken", [str(broken)], "broken"),
        ],
    )


def test_clean_exit_closes_1000(session_server) -> None:
    """T-0056: a child that exits zero closes the socket with 1000."""

    cookie = session_server.login()
    code = _code(session_server.ws_url("clean"), cookie, session_server.origin)

    assert code == 1000
    assert wait_for_used(session_server, 0) is not None


def test_non_zero_exit_closes_4001(session_server) -> None:
    """T-0056: a child that exits non-zero closes the socket with 4001."""

    cookie = session_server.login()
    code = _code(session_server.ws_url("exit3"), cookie, session_server.origin)

    assert code == 4001
    assert wait_for_used(session_server, 0) is not None


def test_exec_failure_closes_4001(session_server) -> None:
    """T-0056: an exec that dies before the program runs is 4001 as well."""

    cookie = session_server.login()
    code = _code(session_server.ws_url("broken"), cookie, session_server.origin)

    assert code == 4001
    assert wait_for_used(session_server, 0) is not None


@pytest.mark.slow
def test_idle_session_closes_4000(session_server) -> None:
    """T-0058: two silent seconds close the socket with 4000."""

    cookie = session_server.login()
    started = time.monotonic()
    code = _code(session_server.ws_url("local"), cookie, session_server.origin)
    elapsed = time.monotonic() - started

    assert code == 4000
    assert elapsed >= 2.0
    assert wait_for_used(session_server, 0) is not None


def test_input_overflow_closes_4003(session_server) -> None:
    """T-0056: more than 1 MiB of unread input closes with 4003."""

    cookie = session_server.login()
    code = _code(
        session_server.ws_url("local"),
        cookie,
        session_server.origin,
        send=b"x" * (1024 * 1024 + 1),
    )

    assert code == 4003
    assert wait_for_used(session_server, 0) is not None


@pytest.mark.slow
def test_a_client_that_stops_reading_is_aborted(tmp_path: Path, server_factory) -> None:
    """T-0057: no completed send for five seconds aborts the stalled session."""

    live = server_factory(
        server={"max_sessions": 2, "send_stall_timeout_s": 5},
        target=[target("flood", ["/bin/sh", "-c", "yes"], "flood")],
    )
    cookie = live.login()

    stalled = raw_upgrade(live.base_url, "flood", cookie=cookie, origin=live.origin)
    assert stalled.status == 101
    assert wait_for_used(live, 1, timeout=5.0) is not None

    started = time.monotonic()
    state = wait_for_used(live, 0, timeout=10.0)
    elapsed = time.monotonic() - started
    stalled.close()

    assert state is not None, "the stalled session never released its slot"
    assert 4.0 <= elapsed <= 8.0, f"the stall abort took {elapsed:.1f}s"


def test_capacity_returns_to_zero_after_sessions(session_server) -> None:
    """T-0059: every finished session returns its slot to the registry."""

    cookie = session_server.login()
    for target_id, expected in (("clean", 1000), ("exit3", 4001)):
        assert _code(session_server.ws_url(target_id), cookie, session_server.origin) == expected
        state = wait_for_used(session_server, 0)
        assert state is not None and state["used"] == 0
        assert state["max"] == 4
