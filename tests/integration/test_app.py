"""T-0060 … T-0068 — app wiring, cookie attributes, the launch line, imports."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import (
    ROOT,
    SECRET,
    free_port,
    hard_deadline,
    make_config,
    raw_close_code,
    raw_upgrade,
    wait_for_used,
    wait_until,
    ws_status,
)

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
OFFSITE = ("127.0.0.2", 0)
BAD_HOST = "evil.example:8080"
BAD_ORIGIN = "http://evil.example:8080"


def test_websocket_gate_order_ends_in_101(server_factory) -> None:
    """T-0060: 403, 401, 400, 400, then a valid upgrade is 101."""

    live = server_factory(allow={"clients": ["127.0.0.1/32"]})
    cookie = live.login()

    off_site = raw_upgrade(
        live.base_url, "local", cookie=cookie, origin=live.origin, source_address=OFFSITE
    )
    assert off_site.status == 403
    off_site.close()

    assert asyncio.run(ws_status(live.ws_url("local"), origin=live.origin)) == 401

    bad_host = raw_upgrade(
        live.base_url, "local", cookie=cookie, origin=live.origin, host=BAD_HOST
    )
    assert bad_host.status == 400
    bad_host.close()

    bad_origin = raw_upgrade(live.base_url, "local", cookie=cookie, origin=BAD_ORIGIN)
    assert bad_origin.status == 400
    bad_origin.close()

    accepted = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert accepted.status == 101
    accepted.close()
    assert wait_for_used(live, 0) is not None


def test_endpoint_and_check_matrix(server_factory) -> None:
    """T-0061: every route answers each check with its own refusal.

    Rows are checks, columns are endpoints.  ``login`` and ``static`` are the
    only cookie-exempt endpoints; the capacity gate exists only on the socket
    route.
    """

    live = server_factory(allow={"clients": ["127.0.0.1/32"]})
    cookie = live.login()

    # allowlist
    for path in ("/", "/settings", "/login", "/api/capacity", "/static/app.css"):
        assert live.request(path, source_address=OFFSITE).status == 403, path
    off_site = raw_upgrade(live.base_url, "local", source_address=OFFSITE)
    assert off_site.status == 403
    off_site.close()

    # cookie: enforced everywhere except login and static
    assert live.request("/").status == 302
    assert live.request("/settings").status == 302
    assert live.request("/login").status == 200
    assert live.request("/static/app.css").status == 200
    assert live.request("/api/capacity").status == 302
    assert asyncio.run(ws_status(live.ws_url("local"), origin=live.origin)) == 401

    # Host: enforced everywhere, including the cookie-exempt page
    assert live.request("/", cookie=cookie, host=BAD_HOST).status == 400
    assert live.request("/settings", cookie=cookie, host=BAD_HOST).status == 400
    assert live.request("/login", host=BAD_HOST).status == 400
    assert live.request("/api/capacity", cookie=cookie, host=BAD_HOST).status == 400
    bad_host = raw_upgrade(
        live.base_url, "local", cookie=cookie, origin=live.origin, host=BAD_HOST
    )
    assert bad_host.status == 400
    bad_host.close()

    # Origin: the socket handshake and the login POST only
    assert live.request("/", cookie=cookie, headers={"Origin": BAD_ORIGIN}).status == 200
    assert (
        live.request("/settings", cookie=cookie, headers={"Origin": BAD_ORIGIN}).status
        == 200
    )
    assert live.request("/api/capacity", cookie=cookie, headers={"Origin": BAD_ORIGIN}).status == 200
    assert live.request("/login", headers={"Origin": BAD_ORIGIN}).status == 200
    bad_origin = raw_upgrade(live.base_url, "local", cookie=cookie, origin=BAD_ORIGIN)
    assert bad_origin.status == 400
    bad_origin.close()
    wrong_post = live.request(
        "/login", method="POST", body="password=x", headers={**FORM, "Origin": BAD_ORIGIN}
    )
    assert wrong_post.status == 400


def test_settings_page_is_the_console_with_the_page_open(server) -> None:
    """T-0069: `/settings` serves the page view; `/` serves the console view."""

    cookie = server.default_cookie
    console = server.request("/", cookie=cookie)
    page = server.request("/settings", cookie=cookie)
    assert console.status == 200
    assert page.status == 200

    console_html = console.body.decode("utf-8")
    page_html = page.body.decode("utf-8")

    assert 'id="wt-settings-page" hidden' in console_html
    assert 'id="wt-app" inert' not in console_html
    assert '"initial_view": "console"' in console_html
    assert 'id="wt-settings-page" hidden' not in page_html
    assert 'id="wt-app" inert' in page_html
    assert '"initial_view": "settings"' in page_html
    assert "<title>Settings — Web terminal</title>" in page_html
    assert "wt-settings-dialog" not in console_html
    assert "wt-settings-dialog" not in page_html


def test_capacity_applies_only_to_the_socket_route(server_factory) -> None:
    """T-0061: with the single slot taken, only the socket route is refused."""

    live = server_factory(server={"max_sessions": 1})
    cookie = live.login()

    held = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert held.status == 101
    assert wait_until(lambda: len(live.session_pids()) == 1, timeout=5.0)

    assert live.request("/", cookie=cookie).status == 200
    assert live.request("/settings", cookie=cookie).status == 200
    assert live.request("/login").status == 200
    capacity = live.request("/api/capacity", cookie=cookie)
    assert capacity.status == 200
    assert capacity.json()["full"] is True
    assert capacity.json()["used"] == 1

    refused = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert refused.status == 503
    refused.close()

    held.close()
    assert wait_for_used(live, 0) is not None


def test_a_new_route_is_authenticated_by_default(tmp_path: Path) -> None:
    """T-0062: a route added after startup falls under the cookie gate."""

    from webterminal import config as config_module
    from webterminal.app import create_app

    config_path = make_config(tmp_path, name="inprocess.toml")
    loaded = config_module.load(config_path)
    app = create_app(loaded)
    app.add_url_rule("/tmp-test", endpoint="tmp_test", view_func=lambda: "ok")

    client = app.test_client()
    host = f"127.0.0.1:{loaded.port}"

    anonymous = client.get("/tmp-test", headers={"Host": host})
    assert anonymous.status_code == 302
    assert anonymous.headers["Location"].endswith("/login")

    off_list = client.get(
        "/tmp-test",
        headers={"Host": host},
        environ_overrides={"REMOTE_ADDR": "10.9.9.9"},
    )
    assert off_list.status_code == 403


def test_login_cookie_attributes_over_http(server) -> None:
    """T-0063: HttpOnly, SameSite=Strict, Path=/, no Secure on plain HTTP."""

    response = server.request(
        "/login",
        method="POST",
        body="password=test-password",
        headers=FORM,
    )

    assert response.status == 303
    set_cookie = response.set_cookie()
    assert set_cookie is not None
    attributes = [part.strip() for part in set_cookie.split(";")]
    name, _, _value = attributes[0].partition("=")
    assert name == "wt_session"
    assert "HttpOnly" in attributes
    assert "SameSite=Strict" in attributes
    assert "Path=/" in attributes
    assert "Secure" not in attributes


def _cookie_value(set_cookie: str) -> str:
    return set_cookie.split(";", 1)[0].split("=", 1)[1]


def _decode_session(cookie_value: str) -> dict:
    from flask import Flask
    from flask.sessions import SecureCookieSessionInterface

    decoder = Flask("decode-only")
    decoder.secret_key = SECRET
    decoder.config["SESSION_COOKIE_NAME"] = "wt_session"
    serializer = SecureCookieSessionInterface().get_signing_serializer(decoder)
    return dict(serializer.loads(cookie_value))


def test_the_cookie_expiry_does_not_slide(server) -> None:
    """T-0064: a second authenticated request leaves ``exp`` where it was."""

    login = server.request("/login", method="POST", body="password=test-password", headers=FORM)
    cookie = login.set_cookie()
    assert cookie is not None
    first = _decode_session(_cookie_value(cookie))

    assert abs(first["exp"] - (time.time() + 12 * 3600)) < 120, "exp is not issue time + TTL"

    time.sleep(1.0)
    second = server.request("/", cookie=cookie.split(";", 1)[0])
    assert second.status == 200

    assert second.set_cookie() is None, "an unmodified session must not be re-issued"
    assert _decode_session(_cookie_value(cookie))["exp"] == first["exp"]


@pytest.mark.slow
def test_sigterm_closes_the_sockets_and_leaves_no_child(server_factory) -> None:
    """T-0065: ``SIGTERM`` closes both terminals and leaves nothing behind.

    (a) each open socket receives a close frame with ``1001``;
    (b) the registry is empty when the process goes.  gunicorn closes its
        listener before the views release their slots, so no ``/api/capacity``
        request is served during teardown — the measurement is in the comment
        below.  The test therefore asserts the last snapshot it can take while
        the process still answers, then proves the release from the two
        ``session end reason=shutdown`` lines (logged only after
        ``_release_slot``), and asserts that the same fetch fails once the
        process is gone;
    (c) after the exit neither session's child is alive, and the pids come from
        the server's own ``session start`` log lines.
    """

    with hard_deadline(20.0):
        live = server_factory(server={"max_sessions": 2})
        live.stopped_by_test = True
        cookie = live.login()

        opened = [
            raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
            for _ in range(2)
        ]
        assert [conn.status for conn in opened] == [101, 101]
        assert wait_until(lambda: len(live.session_pids()) == 2, timeout=5.0)

        held = live.capacity(cookie)
        assert held == {"max": 2, "used": 2, "full": True}, held

        reports: list[dict] = [{} for _ in opened]

        def watch(conn, report: dict) -> None:
            report["code"] = raw_close_code(conn, timeout=15.0)
            report["at"] = time.monotonic()

        readers = [
            threading.Thread(target=watch, args=(conn, report), daemon=True)
            for conn, report in zip(opened, reports)
        ]
        for reader in readers:
            reader.start()

        # The last snapshot the process can serve: 2 (both slots held) right up
        # to the signal; the listener closes a few ms later, so the probe stops
        # at its first refusal instead of hammering a doomed socket.
        served: list[tuple[float, int]] = []
        stop = threading.Event()

        def probe() -> None:
            while not stop.is_set():
                try:
                    state = live.capacity(cookie)
                except (OSError, AssertionError):
                    return
                served.append((time.monotonic(), state["used"]))
                time.sleep(0.02)

        poller = threading.Thread(target=probe, daemon=True)
        poller.start()

        started = time.monotonic()
        live.process.send_signal(signal.SIGTERM)
        assert live.process.wait(20.0) == 0, "gunicorn did not exit cleanly"
        exited = time.monotonic()

        stop.set()
        poller.join(2.0)
        for reader in readers:
            reader.join(5.0)

        # (a) the client sees the shutdown close on both sockets
        codes = {report.get("code") for report in reports}
        assert codes == {1001}, f"close codes seen by the client: {codes}"
        first_close = min(report["at"] for report in reports)

        # (b) the last snapshot the process served still holds both slots; the
        # slots go with the views, whose end lines are only written after
        # _release_slot.  A snapshot that did land after a close must read 0.
        assert served, "the server never answered /api/capacity during shutdown"
        assert served[-1][1] == 2, f"the last served snapshot: {served[-1]}"
        assert all(used == 0 for at, used in served if at >= first_close), (
            f"a slot was still reserved after both sockets closed: {served}"
        )
        ends = live.ended_sessions()
        shutdown_ends = [line for line in ends if "reason=shutdown" in line]
        assert len(shutdown_ends) == 2, f"session end lines: {ends}"

        for conn in opened:
            conn.close()

        # (c) no child of either session survives the process
        pids = live.started_pids()
        assert len(pids) == 2, f"pids in the log: {pids}"
        assert len(set(pids)) == 2, f"the two sessions shared a pid: {pids}"

        def gone(child: int) -> bool:
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                return False
            return False

        assert wait_until(lambda: all(gone(child) for child in pids), timeout=5.0), (
            f"children survived the shutdown: {[p for p in pids if not gone(p)]}"
        )
        for child in pids:
            with pytest.raises(ProcessLookupError):
                os.kill(child, 0)

        # the process is gone, so even the capacity route cannot answer
        assert not live.alive()
        with pytest.raises(OSError):
            live.request("/api/capacity", cookie=cookie, timeout=1.0)

        print(
            f"T-0065: 1001 at {first_close - started:.3f}s, "
            f"exit at {exited - started:.3f}s, last served snapshot used="
            f"{served[-1][1]}"
        )


def test_start_sh_builds_the_documented_command(tmp_path: Path) -> None:
    """T-0066: ``start.sh run`` passes one worker, gthread, and the configured threads."""

    sandbox = tmp_path / "sandbox"
    binary_dir = sandbox / "venv" / "bin"
    binary_dir.mkdir(parents=True)
    shutil.copy2(ROOT / "start.sh", sandbox / "start.sh")
    shutil.copy2(ROOT / "pyproject.toml", sandbox / "pyproject.toml")
    # A shim, not a symlink: the venv is detected from the executable's real
    # path, so a symlink into a venv-less directory loses site-packages.
    (binary_dir / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (binary_dir / "python").chmod(0o755)
    stamp = sandbox / "venv" / ".pyproject.sha256"
    stamp.write_text(
        hashlib.sha256((sandbox / "pyproject.toml").read_bytes()).hexdigest() + "\n"
    )

    recorder = binary_dir / "gunicorn"
    recorder.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$@" > "$(dirname "$0")/../args.txt"\n'
    )
    recorder.chmod(0o755)

    port = free_port()
    config_path = make_config(
        sandbox, port=port, server={"threads": 12, "max_sessions": 4}
    )
    result = subprocess.run(
        [str(sandbox / "start.sh"), "--config", str(config_path), "run"],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(sandbox),
        env={**os.environ, "WEBTERMINAL_VENV": str(sandbox / "venv")},
    )
    assert result.returncode == 0, result.stderr

    recorded = (sandbox / "venv" / "args.txt").read_text().splitlines()
    assert recorded[-1] == "webterminal.app:build()"
    assert recorded[recorded.index("--workers") + 1] == "1"
    assert recorded[recorded.index("--worker-class") + 1] == "gthread"
    assert recorded[recorded.index("--threads") + 1] == "12"
    assert recorded[recorded.index("--bind") + 1] == f"127.0.0.1:{port}"
    assert recorded[recorded.index("--graceful-timeout") + 1] == "15"
    assert recorded[recorded.index("--max-requests") + 1] == "0"


def test_importing_the_package_starts_nothing() -> None:
    """T-0067: a bare import creates no thread and opens no file descriptor."""

    probe = (
        "import json, os, threading\n"
        "before = len(os.listdir('/proc/self/fd'))\n"
        "import webterminal\n"
        "after = len(os.listdir('/proc/self/fd'))\n"
        "print(json.dumps({'threads': threading.active_count(),\n"
        "                  'before': before, 'after': after}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(ROOT),
    )
    assert result.returncode == 0, result.stderr

    report = json.loads(result.stdout)
    assert report["threads"] == 1
    assert report["after"] == report["before"]


@pytest.mark.slow
def test_login_throttle_per_peer(server) -> None:
    """T-0068: five padded failures, then 429; another peer is still 401."""

    timings = []
    for attempt in range(5):
        started = time.monotonic()
        response = server.request(
            "/login",
            method="POST",
            body="password=wrong",
            headers=FORM,
            source_address=("127.0.0.1", 0),
        )
        timings.append(time.monotonic() - started)
        assert response.status == 401, f"attempt {attempt + 1}"

    assert all(
        elapsed >= 0.3 for elapsed in timings
    ), f"a failed login returned before the 300 ms floor: {[round(t, 3) for t in timings]}"

    blocked = server.request(
        "/login",
        method="POST",
        body="password=wrong",
        headers=FORM,
        source_address=("127.0.0.1", 0),
    )
    assert blocked.status == 429
    retry_after = blocked.header("Retry-After")
    assert retry_after is not None
    assert 0 < int(retry_after) <= 60

    other_peer = server.request(
        "/login",
        method="POST",
        body="password=wrong",
        headers=FORM,
        source_address=("127.0.0.2", 0),
    )
    assert other_peer.status == 401, "the throttle leaked to another allowlisted peer"
