"""Fixtures and helpers for the webterminal host suite.

Nothing here imports the application at module scope: the unit and module
layers must run without Flask, and the integration layer talks to a real
gunicorn over TCP.
"""

from __future__ import annotations

import base64
import contextlib
import http.client
import itertools
import json
import os
import re
import signal
import socket
import subprocess
import os
import socket
import sys
import threading
import time
from pathlib import Path
from types import MappingProxyType

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _venv_dir() -> Path:
    """The per-host environment start.sh uses, or WEBTERMINAL_VENV."""

    override = os.environ.get("WEBTERMINAL_VENV")
    if override:
        return Path(override)
    return ROOT / f".venv_{socket.gethostname()}"


VENV = _venv_dir()
PASSWORD = "test-password"
SECRET = "0123456789abcdef0123456789abcdef"
DELETE = object()

_SERVER_SEQ = itertools.count(1)
_HASH: str | None = None


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "slow: takes longer than two seconds")
    config.addinivalue_line(
        "markers", "no_local_sshd: skipped because the host offers no usable local ssh"
    )


# --------------------------------------------------------------------- config


def password_hash(password: str = PASSWORD) -> str:
    """Return a real Werkzeug hash, computed once per interpreter."""

    global _HASH
    if password != PASSWORD:
        from werkzeug.security import generate_password_hash

        return generate_password_hash(password)
    if _HASH is None:
        from werkzeug.security import generate_password_hash

        _HASH = generate_password_hash(password)
    return _HASH


def free_port() -> int:
    """Return a TCP port that was free a moment ago."""

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def target(target_id: str, argv: list[str], label: str | None = None, **extra: object) -> dict:
    """Build one ``[[target]]`` table."""

    table: dict[str, object] = {
        "id": target_id,
        "label": target_id if label is None else label,
        "argv": list(argv),
    }
    table.update(extra)
    return table


def _toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        inner = ", ".join(f"{key} = {_toml_value(item)}" for key, item in value.items())
        return "{ " + inner + " }"
    raise TypeError(f"cannot encode {type(value).__name__} as TOML")


def _toml_table(table: dict) -> list[str]:
    lines = []
    for key, value in table.items():
        if value is DELETE:
            continue
        lines.append(f"{key} = {_toml_value(value)}")
    return lines


def render_toml(document: dict) -> str:
    """Serialize a small document; enough for every shape the schema allows."""

    lines: list[str] = []
    for key, value in document.items():
        if isinstance(value, list) and all(isinstance(item, dict) for item in value):
            for item in value:
                lines.append(f"[[{key}]]")
                lines.extend(_toml_table(item))
                lines.append("")
        elif isinstance(value, dict):
            lines.append(f"[{key}]")
            lines.extend(_toml_table(value))
            lines.append("")
    return "\n".join(lines)


def make_config(
    tmp_path: Path,
    *,
    port: int | None = None,
    name: str = "webterminal.toml",
    mode: int = 0o600,
    **overrides: object,
) -> Path:
    """Write a valid configuration and return its path.

    Keyword arguments are TOML tables: ``server={...}``, ``auth={...}``,
    ``allow={...}``, ``target=[...]``.  A value of :data:`DELETE` removes the
    key; the whole table can be removed the same way.
    """

    port = port or free_port()
    document: dict[str, object] = {
        "server": {
            "bind": "127.0.0.1",
            "port": port,
            "threads": 16,
            "allowed_hosts": [f"127.0.0.1:{port}"],
            "max_sessions": 8,
            "idle_timeout_s": 0,
            "send_stall_timeout_s": 20,
            "certfile": "",
            "keyfile": "",
        },
        "auth": {
            "password_hash": password_hash(),
            "secret_key": SECRET,
            "session_hours": 12,
        },
        "allow": {"clients": ["127.0.0.0/8"]},
        "target": [target("local", ["/bin/sh", "-i"], "Local shell")],
    }

    for table, values in overrides.items():
        if values is DELETE:
            document.pop(table, None)
            continue
        if isinstance(values, dict) and isinstance(document.get(table), dict):
            merged = document[table]
            for key, value in values.items():
                if value is DELETE:
                    merged.pop(key, None)
                else:
                    merged[key] = value
        else:
            document[table] = values

    path = Path(tmp_path) / name
    path.write_text(render_toml(document), encoding="utf-8")
    path.chmod(mode)
    return path


# ----------------------------------------------------------------- HTTP client


class HttpResponse:
    """A finished HTTP response with the full header list preserved."""

    def __init__(self, status: int, reason: str, headers: list[tuple[str, str]], body: bytes):
        self.status = status
        self.reason = reason
        self.headers = headers
        self.body = body

    def header(self, name: str) -> str | None:
        wanted = name.lower()
        for key, value in self.headers:
            if key.lower() == wanted:
                return value
        return None

    def header_values(self, name: str) -> list[str]:
        wanted = name.lower()
        return [value for key, value in self.headers if key.lower() == wanted]

    def set_cookie(self) -> str | None:
        return self.header("Set-Cookie")

    def json(self) -> object:
        return json.loads(self.body)

    def __repr__(self) -> str:  # pragma: no cover - diagnostics only
        return f"<HttpResponse {self.status} {len(self.body)} bytes>"


def split_url(base_url: str) -> tuple[str, int]:
    host_port = base_url.split("://", 1)[1]
    host, _, port = host_port.rpartition(":")
    return host, int(port)


def http_request(
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | str | None = None,
    cookie: str | None = None,
    source_address: tuple[str, int] | None = None,
    host: str | None = None,
    timeout: float = 15.0,
) -> HttpResponse:
    """Send one request and return the parsed response."""

    host_name, port = split_url(base_url)
    connection = http.client.HTTPConnection(
        host_name, port, timeout=timeout, source_address=source_address
    )
    merged = dict(headers or {})
    if cookie is not None:
        merged.setdefault("Cookie", cookie)
    if host is not None:
        merged["Host"] = host
    payload = body.encode("utf-8") if isinstance(body, str) else body
    try:
        connection.request(method, path, body=payload, headers=merged)
        response = connection.getresponse()
        data = response.read()
        return HttpResponse(response.status, response.reason, response.getheaders(), data)
    finally:
        connection.close()


def login_cookie(
    base_url: str,
    password: str = PASSWORD,
    *,
    source_address: tuple[str, int] | None = None,
) -> str:
    """POST the login form and return the ``Cookie`` header value."""

    response = http_request(
        base_url,
        "/login",
        method="POST",
        body=f"password={password}",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        source_address=source_address,
    )
    set_cookie = response.set_cookie()
    if set_cookie is None:
        raise AssertionError(f"login returned {response.status} without Set-Cookie")
    return set_cookie.split(";", 1)[0]


# --------------------------------------------------------------- WebSocket raw


class RawConnection:
    """One handshake result: a refused status, or a live socket we control.

    Used where the ``websockets`` client hides what the test needs: the exact
    refusal status, a chosen ``Host`` header, a chosen source address, or a
    client that never reads a byte.
    """

    def __init__(
        self,
        status: int,
        headers: list[tuple[str, str]],
        body: bytes,
        sock: socket.socket | None,
        leftover: bytes = b"",
    ) -> None:
        self.status = status
        self.headers = headers
        self.body = body
        self.socket = sock
        self._buffer = bytearray(leftover)

    def header(self, name: str) -> str | None:
        wanted = name.lower()
        for key, value in self.headers:
            if key.lower() == wanted:
                return value
        return None

    def close(self) -> None:
        if self.socket is not None:
            try:
                self.socket.close()
            finally:
                self.socket = None

    def __enter__(self) -> "RawConnection":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def raw_upgrade(
    base_url: str,
    target_id: str,
    *,
    cookie: str | None = None,
    origin: str | None = None,
    host: str | None = None,
    headers: dict[str, str] | None = None,
    source_address: tuple[str, int] | None = None,
    timeout: float = 15.0,
) -> RawConnection:
    """Perform the upgrade by hand and keep the socket open on ``101``."""

    host_name, port = split_url(base_url)
    lines = [
        f"GET /ws/{target_id} HTTP/1.1",
        f"Host: {host if host is not None else f'{host_name}:{port}'}",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}",
        "Sec-WebSocket-Version: 13",
    ]
    if cookie is not None:
        lines.append(f"Cookie: {cookie}")
    if origin is not None:
        lines.append(f"Origin: {origin}")
    for key, value in (headers or {}).items():
        lines.append(f"{key}: {value}")
    request = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")

    sock = socket.create_connection((host_name, port), timeout=timeout, source_address=source_address)
    try:
        sock.sendall(request)
        buffer = bytearray()
        while b"\r\n\r\n" not in buffer:
            chunk = sock.recv(65536)
            if not chunk:
                raise AssertionError("connection closed before the response headers")
            buffer += chunk
        head, _, rest = bytes(buffer).partition(b"\r\n\r\n")
        head_lines = head.decode("latin-1").split("\r\n")
        status = int(head_lines[0].split(" ")[1])
        response_headers = []
        for line in head_lines[1:]:
            key, _, value = line.partition(":")
            response_headers.append((key.strip(), value.strip()))

        if status == 101:
            return RawConnection(status, response_headers, b"", sock, rest)

        body = bytearray(rest)
        length = 0
        for key, value in response_headers:
            if key.lower() == "content-length":
                length = int(value)
        while len(body) < length:
            chunk = sock.recv(65536)
            if not chunk:
                break
            body += chunk
        sock.close()
        return RawConnection(status, response_headers, bytes(body), None)
    except BaseException:
        sock.close()
        raise


# ---------------------------------------------------------- WebSocket library


def ws_headers(
    cookie: str | None = None,
    origin: str | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    headers: dict[str, str] = {}
    if cookie is not None:
        headers["Cookie"] = cookie
    if origin is not None:
        headers["Origin"] = origin
    headers.update(extra or {})
    return headers


async def ws_status(
    url: str,
    *,
    cookie: str | None = None,
    origin: str | None = None,
    extra: dict[str, str] | None = None,
    open_timeout: float = 15.0,
) -> int:
    """Return ``101`` on an accepted upgrade, else the refusal status.

    ``websockets`` raises :class:`InvalidStatus` for a refused upgrade, which
    carries the HTTP response; a browser cannot see this.
    """

    import websockets
    from websockets.exceptions import InvalidStatus

    try:
        connection = await websockets.connect(
            url,
            additional_headers=ws_headers(cookie, origin, extra),
            open_timeout=open_timeout,
            max_size=None,
        )
    except InvalidStatus as exc:
        return exc.response.status_code
    await connection.close()
    return 101


async def ws_close_code(
    url: str,
    *,
    cookie: str | None = None,
    origin: str | None = None,
    extra: dict[str, str] | None = None,
    send: bytes | str | None = None,
    drain: float = 20.0,
) -> int | None:
    """Connect, optionally send one frame, and return the close code."""

    import websockets
    from websockets.exceptions import ConnectionClosed

    async with websockets.connect(
        url, additional_headers=ws_headers(cookie, origin, extra), max_size=None
    ) as connection:
        if send is not None:
            await connection.send(send)
        try:
            while True:
                await connection.recv()
        except ConnectionClosed as exc:
            return exc.rcvd.code if exc.rcvd is not None else None


def raw_close_code(conn: RawConnection, timeout: float = 20.0) -> int | None:
    """Read a live :func:`raw_upgrade` socket until its close frame.

    The ``websockets`` client cannot see a close the server sends while the
    process is going away; a raw socket can, so shutdown tests read the frame
    themselves.  Returns ``None`` when the peer vanished without a close frame
    (what a browser reports as ``1006``) or when *timeout* passes first.
    """

    sock = conn.socket
    if sock is None:
        raise AssertionError("raw_close_code needs an open socket")
    buffer = bytearray(conn._buffer)
    conn._buffer.clear()
    deadline = time.monotonic() + timeout
    while True:
        while len(buffer) >= 2:
            opcode = buffer[0] & 0x0F
            length = buffer[1] & 0x7F
            offset = 2
            if length == 126:
                if len(buffer) < 4:
                    break
                length = int.from_bytes(buffer[2:4], "big")
                offset = 4
            elif length == 127:
                if len(buffer) < 10:
                    break
                length = int.from_bytes(buffer[2:10], "big")
                offset = 10
            if len(buffer) < offset + length:
                break
            payload = bytes(buffer[offset : offset + length])
            del buffer[: offset + length]
            if opcode == 0x8:
                return int.from_bytes(payload[:2], "big") if len(payload) >= 2 else None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        sock.settimeout(remaining)
        try:
            chunk = sock.recv(65536)
        except (TimeoutError, OSError):
            return None
        if not chunk:
            return None
        buffer += chunk


# -------------------------------------------------------------- process checks


def _direct_children(pid: int) -> list[int]:
    children = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", "rb") as handle:
                stat = handle.read()
        except OSError:
            continue
        fields = stat[stat.rfind(b")") + 2 :].split()
        if int(fields[1]) == pid:
            children.append(int(entry))
    return children


def descendants(pid: int) -> list[int]:
    """Every process below *pid*, breadth first."""

    found: list[int] = []
    frontier = [pid]
    while frontier:
        current = frontier.pop()
        children = _direct_children(current)
        found.extend(children)
        frontier.extend(children)
    return found


def thread_count(pid: int) -> int:
    """Number of threads in *pid*; the session's two threads must go away."""

    try:
        return len(os.listdir(f"/proc/{pid}/task"))
    except OSError:
        return -1


def fd_count(pid: int) -> int:
    try:
        return len(os.listdir(f"/proc/{pid}/fd"))
    except OSError:
        return -1


# ------------------------------------------------------------------ live server


class LiveServer:
    """One gunicorn process running ``webterminal.app:build()``."""

    def __init__(self, process: subprocess.Popen, config_path: Path, log_path: Path, port: int):
        self.process = process
        self.config_path = config_path
        self.log_path = log_path
        self.port = port
        self.base_url = f"http://127.0.0.1:{port}"
        self.ws_base = f"ws://127.0.0.1:{port}"
        # Fetched once at startup, before a test can throttle the peer.
        self.default_cookie: str | None = None
        # Set by a test that stops the server on purpose (T-0065); the leak
        # check otherwise treats a dead server as a failure.
        self.stopped_by_test = False

    # -- addresses ---------------------------------------------------------

    def url(self, path: str) -> str:
        return self.base_url + path

    def ws_url(self, target_id: str = "local") -> str:
        return f"{self.ws_base}/ws/{target_id}"

    @property
    def origin(self) -> str:
        return self.base_url

    # -- requests ----------------------------------------------------------

    @property
    def client(self) -> "LiveServer":
        return self

    def request(self, path: str, **kwargs: object) -> HttpResponse:
        return http_request(self.base_url, path, **kwargs)

    def get(self, path: str, **kwargs: object) -> HttpResponse:
        return self.request(path, **kwargs)

    def post_form(self, path: str, data: str, **kwargs: object) -> HttpResponse:
        return self.request(
            path,
            method="POST",
            body=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            **kwargs,
        )

    def login(self, password: str = PASSWORD, **kwargs: object) -> str:
        return login_cookie(self.base_url, password, **kwargs)

    def capacity(self, cookie: str | None = None) -> dict:
        cookie = cookie or self.default_cookie or self.login()
        response = self.request("/api/capacity", cookie=cookie)
        assert response.status == 200, f"/api/capacity returned {response.status}"
        return dict(response.json())

    # -- processes ---------------------------------------------------------

    def worker_pids(self) -> list[int]:
        return _direct_children(self.process.pid)

    def session_pids(self) -> list[int]:
        pids: list[int] = []
        for worker in self.worker_pids():
            pids.extend(_direct_children(worker))
        return pids

    def alive(self) -> bool:
        return self.process.poll() is None

    def log_text(self) -> str:
        try:
            return self.log_path.read_text(errors="replace")
        except OSError:
            return ""

    def log_tail(self, lines: int = 40) -> str:
        try:
            text = self.log_path.read_text(errors="replace")
        except OSError:
            return "<no log>"
        return "\n".join(text.splitlines()[-lines:])

    def started_pids(self) -> list[int]:
        """Child pids the views logged at ``session start``, in order."""

        pattern = re.compile(r"session start .*pid=(\d+) ")
        return [int(match.group(1)) for match in pattern.finditer(self.log_text())]

    def ended_sessions(self) -> list[str]:
        """``session end`` log lines, so a test can prove a reason and a pid."""

        return [
            line
            for line in self.log_text().splitlines()
            if "session end " in line
        ]

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(5)
        for stream in (self.process.stdout, self.process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def start_server(tmp_path: Path, *, wait_timeout: float = 25.0, **overrides: object) -> LiveServer:
    """Write a config, start gunicorn, and wait until ``/login`` answers."""

    server_table = dict(overrides.pop("server", {}) or {})
    port = server_table.get("port") or free_port()
    server_table["port"] = port
    server_table.setdefault("allowed_hosts", [f"127.0.0.1:{port}"])
    overrides["server"] = server_table
    threads = server_table.get("threads", 16)

    sequence = next(_SERVER_SEQ)
    config_path = make_config(tmp_path, port=port, name=f"webterminal-{sequence}.toml", **overrides)
    log_path = Path(tmp_path) / f"gunicorn-{sequence}.log"

    gunicorn = VENV / "bin" / "gunicorn"
    command = [str(gunicorn)] if gunicorn.exists() else [sys.executable, "-m", "gunicorn"]
    command += [
        "--workers",
        "1",
        "--worker-class",
        "gthread",
        "--threads",
        str(threads),
        "--bind",
        f"127.0.0.1:{port}",
        "--graceful-timeout",
        "15",
        "--max-requests",
        "0",
        "webterminal.app:build()",
    ]

    environment = dict(os.environ)
    environment["WEBTERMINAL_CONFIG"] = str(config_path)
    environment["PYTHONUNBUFFERED"] = "1"

    log = log_path.open("wb")
    process = subprocess.Popen(
        command,
        cwd=str(ROOT),
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    server = LiveServer(process, config_path, log_path, port)

    deadline = time.monotonic() + wait_timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            log.close()
            raise AssertionError(
                f"gunicorn exited with {process.returncode}\n{server.log_tail()}"
            )
        try:
            response = http_request(server.base_url, "/login", timeout=2.0)
        except OSError:
            time.sleep(0.05)
            continue
        if response.status == 200:
            server.default_cookie = login_cookie(server.base_url)
            return server
        time.sleep(0.05)

    log.close()
    server.close()
    raise AssertionError(f"gunicorn did not answer /login in {wait_timeout}s\n{server.log_tail()}")


def wait_until(predicate, timeout: float = 6.0, interval: float = 0.05):
    """Poll *predicate* until it returns something truthy or the deadline passes."""

    deadline = time.monotonic() + timeout
    result = predicate()
    while not result and time.monotonic() < deadline:
        time.sleep(interval)
        result = predicate()
    return result


@contextlib.contextmanager
def hard_deadline(seconds: float):
    """Fail the enclosing test if *seconds* pass, wherever it is blocked.

    Used by the shutdown test, where a hung socket read would otherwise outlive
    the wall-clock cap in the test plan.
    """

    def expired(_signum, _frame) -> None:
        raise TimeoutError(f"hard deadline of {seconds:.0f}s exceeded")

    previous_handler = signal.signal(signal.SIGALRM, expired)
    previous_timer = signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, *previous_timer)
        signal.signal(signal.SIGALRM, previous_handler)


def pid_exists(pid: int) -> bool:
    """True while *pid* is a live or zombie process this user can see."""

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_for_used(server: LiveServer, used: int, timeout: float = 8.0, cookie: str | None = None):
    """Wait until ``/api/capacity`` reports *used*; return the last report."""

    cookie = cookie or server.default_cookie or server.login()

    def probe():
        try:
            state = server.capacity(cookie)
        except (OSError, AssertionError):
            return False
        return state if state["used"] == used else False

    return wait_until(probe, timeout=timeout)


def assert_no_leak(servers: list[LiveServer]) -> None:
    """T-0059: every server this test started ends with ``used == 0``.

    Unconditional: a server that died on its own is a failure too, unless the
    test declared it stopped the server on purpose (``stopped_by_test``).
    """

    problems = []
    for server in servers:
        if not server.alive():
            if not server.stopped_by_test:
                problems.append(
                    f"port {server.port}: the server died during the test "
                    f"(exit {server.process.returncode})\n{server.log_tail()}"
                )
            continue
        state = wait_for_used(server, 0, timeout=8.0)
        if state is None:
            problems.append(
                f"port {server.port}: /api/capacity never reported used == 0"
            )
    if problems:
        pytest.fail("T-0059: " + "; ".join(problems))


def _teardown(servers: list[LiveServer]) -> None:
    try:
        assert_no_leak(servers)
    finally:
        for server in reversed(servers):
            server.close()


# -------------------------------------------------------------- server fixtures


@pytest.fixture
def server(tmp_path: Path):
    """One default server: 16 threads, 8 sessions, one local target."""

    servers = [start_server(tmp_path)]
    try:
        yield servers[0]
    finally:
        _teardown(servers)


@pytest.fixture
def server_factory(tmp_path: Path):
    """Start servers with per-test configuration overrides."""

    servers: list[LiveServer] = []

    def _make(**overrides: object) -> LiveServer:
        started = start_server(tmp_path, **overrides)
        servers.append(started)
        return started

    try:
        yield _make
    finally:
        _teardown(servers)


# ------------------------------------------------------------- session fixture


def session_problems(session) -> list[str]:
    """T-0059: a finished ``TerminalSession``: done, child reaped, master closed."""

    if not session._started:
        return []

    label = f"target={session._target.id} pid={session.pid}"
    problems: list[str] = []
    if not session.done:
        problems.append(f"{label}: the supervisor is still running")
    if session.pid > 0:
        if not session._child_reaped:
            problems.append(f"{label}: the child was never reaped")
        elif pid_exists(session.pid):
            problems.append(f"{label}: the reaped child is still visible")
    if session._master != -1:
        problems.append(f"{label}: the master fd {session._master} is still open")
    return problems


@pytest.fixture
def session_factory():
    """Build :class:`TerminalSession` objects and stop them at teardown."""

    from webterminal.config import Limits
    from webterminal.terminal import TerminalSession

    made = []

    def _make(
        argv: list[str],
        *,
        env: dict[str, str] | None = None,
        limits: Limits | None = None,
        stopping: threading.Event | None = None,
        target_id: str = "local",
        cwd: str | None = None,
    ) -> TerminalSession:
        from webterminal.config import Target

        spec = Target(
            id=target_id,
            label=target_id,
            argv=tuple(argv),
            cwd=cwd,
            env=MappingProxyType(dict(env or {})),
        )
        session = TerminalSession(
            spec,
            limits
            or Limits(send_stall_timeout_s=20, idle_timeout_s=0),
            stopping or threading.Event(),
        )
        made.append(session)
        return session

    yield _make

    problems: list[str] = []
    for session in made:
        if not session.done:
            session.request_stop("test teardown")
            session.wait(8.0)
        problems.extend(session_problems(session))
    if problems:
        pytest.fail("T-0059: " + "; ".join(problems))


def pytest_report_header(config: pytest.Config) -> str:
    return f"webterminal host suite: root={ROOT}"
