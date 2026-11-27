"""T-0010 … T-0017 — client, Host, Origin, password, cookie, throttle."""

from __future__ import annotations

import time
from ipaddress import ip_network

import pytest
from werkzeug.security import generate_password_hash

from webterminal import auth

NETWORKS = (
    ip_network("192.168.1.0/24"),
    ip_network("2001:db8::/32"),
)
ALLOWED_HOSTS = frozenset({"192.168.1.20:8080", "devbox.lan:8080"})


@pytest.mark.parametrize(
    ("remote", "networks", "expected"),
    [
        ("192.168.1.5", NETWORKS, True),
        ("192.168.2.5", NETWORKS, False),
        ("2001:db8::1", NETWORKS, True),
        ("::ffff:192.168.1.5", NETWORKS, True),
        (None, NETWORKS, False),
        ("", NETWORKS, False),
        ("example.com", NETWORKS, False),
        ("192.168.1.5", (), False),
    ],
)
def test_client_in_networks(remote, networks, expected: bool) -> None:
    """T-0010: a client is inside only when its address parses and matches."""

    assert auth.client_in_networks(remote, networks) is expected


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("192.168.1.20:8080", True),
        ("192.168.1.21:8080", False),
        ("DEVBOX.LAN:8080", True),
        (None, False),
        ("devbox.lan", False),
    ],
)
def test_host_ok(host, expected: bool) -> None:
    """T-0011: the Host check is a lowercased exact-set membership test."""

    assert auth.host_ok(host, ALLOWED_HOSTS) is expected


@pytest.mark.parametrize(
    ("origin", "secure", "required", "expected"),
    [
        ("http://h:8080", False, True, True),
        ("http://h:8080", True, True, False),
        ("https://h:8080", True, True, True),
        ("http://evil:8080", False, True, False),
        (None, False, True, False),
        (None, False, False, True),
    ],
)
def test_origin_ok(origin, secure: bool, required: bool, expected: bool) -> None:
    """T-0012: Origin must match the transport scheme and an allowed host."""

    assert auth.origin_ok(origin, frozenset({"h:8080"}), secure, required) is expected


def test_origin_rejects_userinfo_and_path() -> None:
    """A crafted Origin is refused even when its host is allowed."""

    hosts = frozenset({"h:8080"})
    assert auth.origin_ok("http://user@h:8080", hosts, False, True) is False
    assert auth.origin_ok("http://h:8080/", hosts, False, True) is True
    assert auth.origin_ok("http://h:8080/x", hosts, False, True) is False
    assert auth.origin_ok("null", hosts, False, True) is False


def test_password_matches() -> None:
    """T-0013: a wrong or empty password is refused, never raises."""

    stored = generate_password_hash("correct horse")
    other = generate_password_hash("another password")

    assert auth.password_matches(stored, "correct horse") is True
    assert auth.password_matches(stored, "wrong") is False
    assert auth.password_matches(stored, "") is False
    assert auth.password_matches(other, "correct horse") is False
    assert auth.password_matches("not-a-hash", "correct horse") is False


def test_cookie_payload_round_trip() -> None:
    """T-0014: a fresh payload validates; each mutation is refused."""

    stored = generate_password_hash("correct horse")
    now = 1_000_000.0
    payload = auth.cookie_payload(stored, 3600, now)

    assert auth.cookie_valid(payload, stored, now) is True
    assert auth.cookie_valid({**payload, "exp": int(now) - 1}, stored, now) is False
    assert auth.cookie_valid({**payload, "exp": "1999999"}, stored, now) is False
    assert auth.cookie_valid({**payload, "pw": "0123456789abcdef"}, stored, now) is False
    assert auth.cookie_valid({"exp": payload["exp"]}, stored, now) is False
    assert auth.cookie_valid({**payload, "exp": True}, stored, now) is False


def test_cookie_is_bound_to_the_password() -> None:
    """T-0015: changing the password invalidates every issued cookie."""

    old = generate_password_hash("old password")
    new = generate_password_hash("new password")
    payload = auth.cookie_payload(old, 3600, 1_000.0)

    assert auth.cookie_valid(payload, old, 1_000.0) is True
    assert auth.cookie_valid(payload, new, 1_000.0) is False


def test_throttle_window_and_success() -> None:
    """T-0016: five attempts pass, the sixth is refused, 60 s clears it."""

    throttle = auth.Throttle()
    client = "192.168.1.20"
    now = 500.0

    for attempt in range(5):
        assert throttle.retry_after(client, now) == 0, f"attempt {attempt + 1} was refused"
        throttle.record_failure(client, now)

    retry = throttle.retry_after(client, now)
    assert 0 < retry <= 60

    assert throttle.retry_after(client, now + 59.0) > 0
    assert throttle.retry_after(client, now + 60.0) == 0

    throttle.record_failure(client, now + 60.0)
    throttle.record_success(client)
    assert throttle.retry_after(client, now + 60.0) == 0


def test_throttle_table_is_bounded() -> None:
    """T-0017: 5000 clients cannot grow the table past ``max_entries``."""

    throttle = auth.Throttle()
    started = time.monotonic()
    for index in range(5000):
        throttle.record_failure(f"10.0.0.{index}", 100.0)
    elapsed = time.monotonic() - started

    assert len(throttle._failures) <= 1024
    assert "10.0.0.4999" in throttle._failures, "the newest client was evicted"
    assert elapsed < 10.0, f"bounded insert took {elapsed:.1f}s"

    for _ in range(5):
        throttle.record_failure("10.9.9.9", 100.0)
    assert throttle.retry_after("10.9.9.9", 100.0) > 0
