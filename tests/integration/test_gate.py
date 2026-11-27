"""T-0050 … T-0055 — the request gate in front of a real gunicorn worker."""

from __future__ import annotations

import asyncio

from conftest import raw_upgrade, wait_for_used, wait_until, ws_status

OFFSITE = ("127.0.0.2", 0)


def test_upgrade_without_a_cookie_is_refused(server) -> None:
    """T-0050: no cookie means HTTP 401, never a 101 and never a forked child."""

    status = asyncio.run(ws_status(server.ws_url("local"), origin=server.origin))

    assert status == 401
    assert server.session_pids() == []
    assert server.capacity()["used"] == 0


def test_gate_stops_at_the_first_failing_check(server_factory) -> None:
    """T-0051: 403, 401, 400, 400 — allowlist, cookie, Host, Origin, in order."""

    live = server_factory(allow={"clients": ["127.0.0.1/32"]})
    cookie = live.login()

    off_site = raw_upgrade(
        live.base_url,
        "local",
        cookie=cookie,
        origin=live.origin,
        source_address=OFFSITE,
    )
    assert off_site.status == 403, "the allowlist must run before the cookie check"
    off_site.close()

    assert asyncio.run(ws_status(live.ws_url("local"), origin=live.origin)) == 401

    bad_host = raw_upgrade(
        live.base_url, "local", cookie=cookie, origin=live.origin, host="evil.example:8080"
    )
    assert bad_host.status == 400
    bad_host.close()

    bad_origin = raw_upgrade(
        live.base_url, "local", cookie=cookie, origin="http://evil.example:8080"
    )
    assert bad_origin.status == 400
    bad_origin.close()

    missing_origin = raw_upgrade(live.base_url, "local", cookie=cookie)
    assert missing_origin.status == 400
    missing_origin.close()

    assert live.session_pids() == []
    assert live.capacity(cookie)["used"] == 0


def test_off_list_client_is_refused_everywhere(server_factory) -> None:
    """T-0052: the IP allowlist applies to /login, /static, /api/capacity, /ws."""

    live = server_factory(allow={"clients": ["127.0.0.1/32"]})

    for path in ("/login", "/static/app.css", "/api/capacity"):
        response = live.request(path, source_address=OFFSITE)
        assert response.status == 403, path
        assert response.body == b"forbidden", path

    refused = raw_upgrade(live.base_url, "local", source_address=OFFSITE)
    assert refused.status == 403
    refused.close()

    assert live.request("/login").status == 200


def test_unknown_target_is_404_and_reserves_nothing(server) -> None:
    """T-0053: an unknown target id is refused after the upgrade is reserved."""

    cookie = server.login()
    status = asyncio.run(
        ws_status(server.ws_url("nope"), cookie=cookie, origin=server.origin)
    )

    assert status == 404
    assert server.session_pids() == []
    assert server.capacity(cookie)["used"] == 0


def test_capacity_refusal_carries_retry_after(server_factory) -> None:
    """T-0054: at the cap the upgrade is 503 with ``Retry-After: 5``."""

    live = server_factory(server={"max_sessions": 1})
    cookie = live.login()

    first = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert first.status == 101
    assert wait_until(lambda: len(live.session_pids()) == 1, timeout=5.0)

    second = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert second.status == 503
    assert second.header("Retry-After") == "5"
    assert second.body == b"max sessions reached"
    second.close()

    assert len(live.session_pids()) == 1
    first.close()
    assert wait_for_used(live, 0) is not None


def test_the_slot_is_released_before_the_next_upgrade(server_factory) -> None:
    """T-0055: a refused upgrade forks nothing; after the close the next one does."""

    live = server_factory(server={"max_sessions": 1})
    cookie = live.login()

    first = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert first.status == 101
    assert wait_until(lambda: len(live.session_pids()) == 1, timeout=5.0)

    second = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert second.status == 503
    second.close()
    assert len(live.session_pids()) == 1, "the refused upgrade forked a child"

    first.close()
    assert wait_for_used(live, 0) is not None

    third = raw_upgrade(live.base_url, "local", cookie=cookie, origin=live.origin)
    assert third.status == 101
    assert wait_until(lambda: len(live.session_pids()) == 1, timeout=5.0)
    assert live.capacity(cookie)["used"] == 1

    third.close()
    assert wait_for_used(live, 0) is not None


def test_plain_http_get_to_the_socket_route_is_400(server) -> None:
    """A GET without ``Upgrade`` is 400 and reserves nothing."""

    response = server.request("/ws/local")

    assert response.status == 400
    assert response.body == b"bad host"
    assert server.capacity()["used"] == 0


def test_plain_http_get_respects_the_allowlist(server_factory) -> None:
    """The allowlist runs before the upgrade check, even for a plain GET."""

    live = server_factory(allow={"clients": ["127.0.0.1/32"]})
    response = live.request("/ws/local", source_address=OFFSITE)

    assert response.status == 403
