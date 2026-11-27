"""Security predicates and the login throttle.

Nothing here imports Flask or reads a request object: the same functions gate
the HTTP request and re-check inside the WebSocket view before any fork.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import threading
from ipaddress import IPv4Network, IPv6Address, IPv6Network, ip_address
from typing import Mapping
from urllib.parse import urlsplit

from werkzeug.security import check_password_hash

DEFAULT_THROTTLE_WINDOW_S = 60.0
DEFAULT_MAX_FAILURES = 5
DEFAULT_MAX_ENTRIES = 1024


def client_in_networks(
    remote_addr: str | None,
    networks: tuple[IPv4Network | IPv6Network, ...],
) -> bool:
    """Return True only when *remote_addr* parses and is inside a network."""

    if not remote_addr or not networks:
        return False
    try:
        address = ip_address(remote_addr)
    except ValueError:
        return False
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    for network in networks:
        try:
            if address in network:
                return True
        except TypeError:
            continue
    return False


def host_ok(host: str | None, allowed_hosts: frozenset[str]) -> bool:
    """Return True when the Host header matches an allowed spelling."""

    if not host:
        return False
    return host.lower() in allowed_hosts


def origin_ok(
    origin: str | None,
    allowed_origins: frozenset[str],
    secure: bool,
    required: bool,
) -> bool:
    """Validate an Origin header against the configured transport and origins.

    *allowed_origins* holds ``host:port`` spellings; a bare host is present only
    when its port is the default for the scheme.
    """

    if not origin:
        return not required
    if origin == "null":
        return False
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    expected_scheme = "https" if secure else "http"
    if parts.scheme != expected_scheme:
        return False
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return False
    if not parts.netloc:
        return False
    return parts.netloc.lower() in allowed_origins


def password_matches(password_hash: str, cleartext: str) -> bool:
    """Check *cleartext* against *password_hash*; never raise."""

    if not cleartext:
        return False
    try:
        return bool(check_password_hash(password_hash, cleartext))
    except Exception:
        return False


def cookie_payload(password_hash: str, ttl_s: int, now: float) -> dict[str, object]:
    """Build the signed-session payload; Flask signs it, this only fills it."""

    return {"exp": int(now + ttl_s), "pw": _password_tag(password_hash)}


def cookie_valid(
    payload: Mapping[str, object],
    password_hash: str,
    now: float,
) -> bool:
    """Return True while the cookie is unexpired and names the current password."""

    expires = payload.get("exp")
    if not isinstance(expires, int) or isinstance(expires, bool):
        return False
    if expires <= now:
        return False
    tag = payload.get("pw")
    if not isinstance(tag, str):
        return False
    return hmac.compare_digest(tag, _password_tag(password_hash))


def _password_tag(password_hash: str) -> str:
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


class Throttle:
    """A bounded failed-login table with a fixed 60 second window.

    ``begin`` reserves an attempt, so the check and the accounting are one
    atomic step that happens before the password is hashed.
    """

    def __init__(
        self,
        window_s: float = DEFAULT_THROTTLE_WINDOW_S,
        max_failures: int = DEFAULT_MAX_FAILURES,
        max_entries: int = DEFAULT_MAX_ENTRIES,
    ) -> None:
        self._window_s = float(window_s)
        self._max_failures = int(max_failures)
        self._max_entries = int(max_entries)
        self._failures: dict[str, list[float]] = {}
        self._reserved: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def retry_after(self, client: str, now: float) -> int:
        """Seconds until the client may try again; 0 means it may try now."""

        with self._lock:
            return self._retry_after_locked(client, now)

    def begin(self, client: str, now: float) -> int:
        """Reserve one attempt and return the wait; 0 means it may proceed.

        A refused attempt reserves nothing.  An attempt that is never resolved
        expires with the same window as a failure.
        """

        with self._lock:
            retry = self._retry_after_locked(client, now)
            if retry > 0:
                return retry
            self._reserved.setdefault(client, []).append(float(now))
            self._prune_size()
            return 0

    def record_failure(self, client: str, now: float) -> None:
        """Turn one attempt into a failure, reserved earlier or not."""

        with self._lock:
            self._prune_expired(now)
            reserved = self._reserved.get(client)
            if reserved:
                reserved.pop()
                if not reserved:
                    del self._reserved[client]
            stamps = self._failures.setdefault(client, [])
            stamps.append(float(now))
            if len(stamps) > self._max_failures:
                del stamps[0]
            self._prune_size()

    def record_success(self, client: str) -> None:
        """Clear the client's failures after a successful login."""

        with self._lock:
            self._failures.pop(client, None)
            self._reserved.pop(client, None)

    def _retry_after_locked(self, client: str, now: float) -> int:
        self._prune_expired(now)
        stamps = self._failures.get(client, [])
        reserved = self._reserved.get(client, [])
        if len(stamps) + len(reserved) < self._max_failures:
            return 0
        oldest = min(sequence[0] for sequence in (stamps, reserved) if sequence)
        remaining = self._window_s - (now - oldest)
        if remaining <= 0:
            return 0
        return min(int(self._window_s), max(0, math.ceil(remaining)))

    def _prune_expired(self, now: float) -> None:
        for table in (self._failures, self._reserved):
            for client in list(table):
                stamps = table[client]
                while stamps and now - stamps[0] >= self._window_s:
                    stamps.pop(0)
                if not stamps:
                    del table[client]

    def _prune_size(self) -> None:
        for table in (self._failures, self._reserved):
            while len(table) > self._max_entries:
                oldest = min(table, key=lambda client: table[client][0])
                del table[oldest]
