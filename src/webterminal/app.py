"""Composition root: Flask settings, the request gate, routes, and shutdown."""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from datetime import timedelta
from pathlib import Path

from flask import Flask, Response, current_app, g, redirect, request
from flask_sock import Sock
from werkzeug.routing import WebsocketMismatch

from . import auth, config, views
from .registry import CapacityReached, Registry

_COOKIE_EXEMPT = frozenset({"login", "static"})
_STATIC_ENDPOINT = "static"
_CONTENT_SECURITY_POLICY = (
    # xterm.js positions its layers with inline style attributes, so style-src
    # must allow them. Scripts stay same-origin with no inline execution.
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self'; connect-src 'self'; base-uri 'none'; object-src 'none'; "
    "frame-ancestors 'none'"
)


def create_app(cfg: config.Config) -> Flask:
    """Return a fully wired Flask app for a validated configuration."""

    _configure_logging()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=cfg.secret_key,
        SESSION_COOKIE_NAME=cfg.cookie_name,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_SECURE=cfg.cookie_secure,
        PERMANENT_SESSION_LIFETIME=timedelta(seconds=cfg.session_ttl_s),
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=4096,
        SOCK_SERVER_OPTIONS={"ping_interval": 25, "max_message_size": 2 * 1024 * 1024},
        TEMPLATES_AUTO_RELOAD=False,
    )

    state = {
        "config": cfg,
        "registry": Registry(cfg.max_sessions),
        "stopping": threading.Event(),
        "throttle": auth.Throttle(),
    }
    app.extensions["webterminal"] = state

    app.before_request(_make_gate(cfg, state["registry"]))
    app.add_url_rule("/", endpoint="index", view_func=views.index, methods=["GET"])
    app.add_url_rule(
        "/settings",
        endpoint="settings",
        view_func=views.settings,
        methods=["GET"],
    )
    app.add_url_rule("/login", endpoint="login", view_func=views.login, methods=["GET", "POST"])
    app.add_url_rule(
        "/api/capacity",
        endpoint="capacity",
        view_func=views.capacity,
        methods=["GET"],
    )

    sock = Sock(app)
    sock.route("/ws/<target_id>")(views.ws)

    app.after_request(_add_headers)
    app.teardown_request(_release_unconsumed_slot)
    _install_signal_handlers(state["stopping"])
    return app


def _make_gate(cfg: config.Config, registry: Registry):
    """Build the ordered gate: allowlist, exemption, cookie, Host, Origin, capacity."""

    def gate() -> Response | None:
        if not auth.client_in_networks(request.remote_addr, cfg.allowed_networks):
            return _plain("forbidden", 403)

        # Werkzeug rejects a plain HTTP request to a websocket rule before
        # dispatch; answer it here so the allowlist still runs first.
        if isinstance(request.routing_exception, WebsocketMismatch):
            return _plain("bad host", 400)

        endpoint = request.endpoint
        is_ws = _is_ws()
        # An upgrade to a path with no matching rule still gets the status the
        # contract promises, never a redirect the browser cannot follow.
        upgrade_requested = is_ws or request.headers.get("Upgrade", "").lower() == "websocket"

        if endpoint not in _COOKIE_EXEMPT:
            if not views.cookie_ok(cfg):
                if upgrade_requested or request.method == "POST":
                    return _plain("unauthorized", 401)
                return redirect("/login", code=302)

        if not auth.host_ok(request.headers.get("Host"), cfg.allowed_hosts):
            return _plain("bad host", 400)

        if endpoint == "login" and request.method == "POST":
            if not auth.origin_ok(
                request.headers.get("Origin"),
                cfg.allowed_origins,
                cfg.cookie_secure,
                required=False,
            ):
                return _plain("bad host", 400)

        if is_ws:
            if not auth.origin_ok(
                request.headers.get("Origin"),
                cfg.allowed_origins,
                cfg.cookie_secure,
                required=True,
            ):
                return _plain("bad host", 400)
            if request.headers.get("Upgrade", "").lower() != "websocket":
                return _plain("bad host", 400)
            try:
                slot = registry.reserve()
            except CapacityReached:
                response = _plain("max sessions reached", 503)
                response.headers["Retry-After"] = "5"
                return response
            target = cfg.target_by_id.get((request.view_args or {}).get("target_id", ""))
            if target is None:
                registry.release(slot)
                return _plain("no such target", 404)
            g.wt_slot = slot
            g.wt_target = target
        return None

    return gate


def _is_ws() -> bool:
    rule = request.url_rule
    return rule is not None and bool(getattr(rule, "websocket", False))


def _release_unconsumed_slot(_exc: BaseException | None) -> None:
    """Release a slot the gate reserved when no view took ownership of it.

    flask-sock builds ``simple_websocket.Server`` before the view body runs and
    can raise there, so the view's own ``finally`` never executes; without this
    the slot stays reserved for the full sweep grace period.
    """

    slot = g.pop("wt_slot", None)
    if slot is None or g.get("wt_slot_consumed", False):
        return
    registry: Registry = current_app.extensions["webterminal"]["registry"]
    registry.release(slot)


def _plain(body: str, status: int) -> Response:
    return Response(body, status=status, mimetype="text/plain")


def _add_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    if response.mimetype == "text/html":
        response.headers.setdefault("Content-Security-Policy", _CONTENT_SECURITY_POLICY)
    if request.endpoint != _STATIC_ENDPOINT:
        response.headers["Cache-Control"] = "no-store"
    return response


def _install_signal_handlers(stopping: threading.Event) -> None:
    logger = logging.getLogger(__name__)
    if threading.current_thread() is not threading.main_thread():
        logger.warning("ERR-APP-0002: signal handlers not installed outside the main thread")
        return

    for signum in (signal.SIGTERM, signal.SIGINT):
        previous = signal.getsignal(signum)

        def handler(received: int, frame, _previous=previous) -> None:
            # Ctrl-C in `run` may leave the process before any teardown runs;
            # `systemctl stop` (SIGTERM) is the graceful path.
            stopping.set()
            if callable(_previous):
                _previous(received, frame)
            elif _previous == signal.SIG_DFL:
                signal.signal(received, signal.SIG_DFL)
                os.kill(os.getpid(), received)

        try:
            signal.signal(signum, handler)
        except (ValueError, OSError) as exc:
            logger.warning("ERR-APP-0002: could not install signal handler %s: %s", signum, exc)


def _configure_logging() -> None:
    if logging.getLogger().handlers:
        return
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _log_transport(logger: logging.Logger, cfg: config.Config) -> None:
    logger.info(
        "webterminal transport=%s bind=%s port=%s max_sessions=%s",
        "tls" if cfg.cookie_secure else "plain",
        cfg.bind,
        cfg.port,
        cfg.max_sessions,
    )


def build() -> Flask:
    """Gunicorn factory: load ``WEBTERMINAL_CONFIG`` and build the app."""

    raw_path = os.environ.get("WEBTERMINAL_CONFIG")
    if not raw_path:
        raise RuntimeError("WEBTERMINAL_CONFIG is not set")
    try:
        cfg = config.load(Path(raw_path))
    except config.ConfigError as exc:
        for problem in exc.problems:
            print(problem, file=sys.stderr)
        raise SystemExit(2) from None
    app = create_app(cfg)
    _log_transport(app.logger, cfg)
    return app


def cli(argv: list[str] | None = None) -> int:
    """Console-script entry point (``webterminal = webterminal.app:cli``)."""

    from .__main__ import main

    return main(argv)
