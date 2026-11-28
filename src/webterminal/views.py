"""Flask routes and the glue between one WebSocket and one terminal session."""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
import threading
import time
from typing import Any

from flask import Response, current_app, g, jsonify, redirect, render_template, request, session
from flask_sock import ConnectionClosed

from . import auth
from .config import Config, Target
from .registry import Registry
from .terminal import SpawnError, TerminalSession, valid_size

logger = logging.getLogger(__name__)

LOGIN_FLOOR_S = 0.3
SENDER_JOIN_S = 2.0
SUPERVISOR_WAIT_S = 6.0

_CLOSE_CODES = {
    "idle": 4000,
    "stalled": 4002,
    "overflow": 4003,
    "shutdown": 1001,
    "error": 1011,
}
_CONTROL_KEYS = frozenset({"type", "cols", "rows"})


def index() -> str:
    """Render the console page for an authenticated request."""

    return _render_console("console")


def settings() -> str:
    """Render the console page with the Settings page already open."""

    return _render_console("settings")


def login() -> Response | str:
    """Show the login form or exchange the password for a signed session."""

    cfg: Config = _state()["config"]
    if request.method == "GET":
        if cookie_ok(cfg):
            return redirect("/", code=302)
        return render_template("login.html", cleartext=not cfg.cookie_secure)

    started = time.monotonic()
    throttle: auth.Throttle = _state()["throttle"]
    client = _throttle_key(request.remote_addr)
    now = time.time()
    retry = throttle.begin(client, now)
    if retry > 0:
        response = _plain("too many attempts", 429)
        response.headers["Retry-After"] = str(retry)
        return response

    password = request.form.get("password", "")
    if auth.password_matches(cfg.password_hash, password):
        session.clear()
        session.permanent = True
        session.update(auth.cookie_payload(cfg.password_hash, cfg.session_ttl_s, time.time()))
        throttle.record_success(client)
        return redirect("/", code=303)

    throttle.record_failure(client, now)
    _pad_to(started, LOGIN_FLOOR_S)
    return _plain("wrong password", 401)


def capacity() -> Response:
    """Report process-wide capacity for the page's advisory probe."""

    state = _state()
    cfg: Config = state["config"]
    registry: Registry = state["registry"]
    used = len(registry.snapshot())
    return jsonify({"max": cfg.max_sessions, "used": used, "full": registry.full()})


def ws(ws: Any, target_id: str) -> None:
    """Run one reserved slot as a PTY session for one tab."""

    state = _state()
    cfg: Config = state["config"]
    registry: Registry = state["registry"]
    stopping: threading.Event = state["stopping"]

    slot = g.get("wt_slot")
    target: Target | None = g.get("wt_target")
    peer = request.remote_addr or "?"
    sid = getattr(slot, "id", "-")
    session: TerminalSession | None = None
    sender: threading.Thread | None = None
    started = False
    failed = False
    close_code: int | None = 1011

    if slot is None or target is None:
        logger.error("ERR-VIEW-0002: gate left no slot or target sid=%s target=%s", sid, target_id)
        if slot is not None:
            _release_slot(registry, slot)
        _safe_close(ws, 1011)
        return

    try:
        if not (
            auth.client_in_networks(request.remote_addr, cfg.allowed_networks)
            and cookie_ok(cfg)
            and auth.origin_ok(
                request.headers.get("Origin"),
                cfg.allowed_origins,
                cfg.cookie_secure,
                True,
            )
        ):
            logger.error("ERR-VIEW-0002: websocket re-check failed sid=%s", sid)
            return

        try:
            session = TerminalSession(target, cfg.limits, stopping)
            registry.attach(slot, session)
            pid = session.start()
        except SpawnError as exc:
            logger.error(
                "ERR-VIEW-0003: spawn failed sid=%s target=%s: %s",
                sid,
                target.id,
                exc,
            )
            close_code = 4001
            return

        started = True
        logger.info(
            "session start sid=%s target=%s pid=%s peer=%s",
            sid,
            target.id,
            pid,
            peer,
        )
        sender = threading.Thread(
            target=_sender_loop,
            args=(ws, session, sid),
            name=f"wt-sender-{sid}",
            daemon=True,
        )
        sender.start()
        session.last_client_input = time.monotonic()

        while True:
            try:
                message = ws.receive(timeout=1.0)
            except (ConnectionClosed, OSError):
                break

            if message is None:
                now = time.monotonic()
                if stopping.is_set():
                    session.request_stop("shutdown")
                    break
                if (
                    cfg.idle_timeout_s > 0
                    and now - max(session.last_client_input, session.last_pty_output)
                    > cfg.idle_timeout_s
                ):
                    session.request_stop("idle")
                    break
                if (
                    session.output_pending()
                    and now - session.last_progress() > cfg.send_stall_timeout_s
                ):
                    session.request_stop("stalled")
                    _shutdown_socket(ws)
                    break
                if session.done:
                    break
            elif isinstance(message, str):
                decoded = _decode_control(message)
                if decoded is None:
                    logger.warning("ignoring control frame sid=%s", sid)
                else:
                    _kind, rows, cols = decoded
                    session.resize(rows, cols)
            elif isinstance(message, bytes):
                session.feed(message)
                session.last_client_input = time.monotonic()
            else:
                logger.warning("ignoring frame of type %s sid=%s", type(message).__name__, sid)
    except Exception:
        logger.exception("ERR-VIEW-0005: websocket failed sid=%s target=%s", sid, target_id)
        failed = True
        close_code = 1011
    finally:
        try:
            if session is not None:
                if failed:
                    session.request_stop("error")
                elif not session.done:
                    session.request_stop("peer")
                if not session.wait(SUPERVISOR_WAIT_S):
                    logger.error(
                        "ERR-VIEW-0004: supervisor stuck sid=%s target=%s",
                        sid,
                        target_id,
                    )
                if sender is not None:
                    sender.join(SENDER_JOIN_S)
                if started and not failed:
                    close_code = _close_code(session)
        finally:
            try:
                if close_code is not None:
                    ws.close(close_code)
            except (ConnectionClosed, OSError):
                pass
            _shutdown_socket(ws)
            if slot is not None:
                _release_slot(registry, slot)
            if started and session is not None:
                logger.info(
                    "session end sid=%s target=%s pid=%s peer=%s reason=%s status=%s",
                    sid,
                    target.id,
                    session.pid,
                    peer,
                    session.close_reason,
                    session.exit_status,
                )


def _render_console(initial_view: str) -> str:
    """Render the console document in the requested view."""

    cfg: Config = _state()["config"]
    return render_template(
        "console.html",
        initial_view=initial_view,
        targets=[{"id": target.id, "label": target.label} for target in cfg.targets],
        default_target=cfg.targets[0].id,
        max_sessions=cfg.max_sessions,
        cleartext=not cfg.cookie_secure,
        session_hours=cfg.session_ttl_s // 3600,
    )


def _sender_loop(ws: Any, session: TerminalSession, sid: str) -> None:
    """The only thread that writes data frames for one session."""

    try:
        while True:
            chunk = session.next_output(0.5)
            if chunk is None:
                if session.done:
                    break
                continue
            ws.send(chunk)
            session.mark_progress()
    except (ConnectionClosed, OSError):
        return
    except Exception:
        logger.exception("sender failed sid=%s", sid)


def _decode_control(message: str) -> tuple[str, int, int] | None:
    """Parse a client control frame; never raise and never reject the socket."""

    try:
        value = json.loads(message)
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict):
        return None
    if set(value.keys()) != _CONTROL_KEYS:
        return None
    if value.get("type") != "resize":
        return None
    cols = value.get("cols")
    rows = value.get("rows")
    if not valid_size(cols) or not valid_size(rows):
        return None
    return "resize", rows, cols


def _encode_control(rows: int, cols: int) -> str:
    """Encode the one control frame the protocol defines (used by tests)."""

    return json.dumps(
        {"type": "resize", "cols": cols, "rows": rows},
        separators=(",", ":"),
    )


def _close_code(session: TerminalSession) -> int | None:
    reason = session.close_reason
    if reason == "child":
        return 1000 if session.exit_status == 0 else 4001
    if reason == "peer":
        return None
    return _CLOSE_CODES.get(reason, 1011)


def _release_slot(registry: Registry, slot: Any) -> None:
    """Release a reserved slot and tell the request teardown not to repeat it."""

    registry.release(slot)
    g.wt_slot_consumed = True


def _shutdown_socket(ws: Any) -> None:
    sock = getattr(ws, "sock", None)
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _safe_close(ws: Any, code: int) -> None:
    try:
        ws.close(code)
    except (ConnectionClosed, OSError):
        pass


def cookie_ok(cfg: Config) -> bool:
    """True while the request's session cookie is unexpired and names this password."""

    return auth.cookie_valid(dict(session), cfg.password_hash, time.time())


def _throttle_key(remote_addr: str | None) -> str:
    if not remote_addr:
        return "unknown"
    try:
        address = ipaddress.ip_address(remote_addr.strip())
    except ValueError:
        return remote_addr
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


def _pad_to(started: float, floor_s: float) -> None:
    remaining = floor_s - (time.monotonic() - started)
    if remaining > 0:
        time.sleep(remaining)


def _plain(body: str, status: int) -> Response:
    return Response(body, status=status, mimetype="text/plain")


def _state() -> dict[str, Any]:
    return current_app.extensions["webterminal"]
