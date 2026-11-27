"""Load and validate ``webterminal.toml``.

The module is a leaf: it never imports Flask and never opens a socket.  It
collects every validation failure into one :class:`ConfigError` so the process
can refuse to start with a complete list instead of one problem per restart.
"""

from __future__ import annotations

import os
import re
import stat
import tomllib
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from werkzeug.security import check_password_hash

COOKIE_NAME = "wt_session"
MAX_CONFIG_BYTES = 1024 * 1024
MIN_SECRET_BYTES = 32
DEFAULT_PORTS = {"http": 80, "https": 443}

# A secret or config file that another local account can read is a secret that
# account already has; group and other must have no access at all.
_SHARED_MODE_BITS = stat.S_IRGRP | stat.S_IROTH | stat.S_IWGRP | stat.S_IWOTH

_BANNED_SECRETS = frozenset(
    {
        "change-me",
        "CHANGEME",
        "changeme",
        "your-secret-key",
        "replace-me",
    }
)
_TARGET_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HOSTNAME_RE = re.compile(
    r"^(?!-)[a-z0-9-]{1,63}(?<!-)(?:\.(?!-)[a-z0-9-]{1,63}(?<!-))*\.?$"
)

TOP_KEYS = frozenset({"server", "auth", "allow", "target"})
SERVER_KEYS = frozenset(
    {
        "bind",
        "port",
        "threads",
        "allowed_hosts",
        "max_sessions",
        "idle_timeout_s",
        "send_stall_timeout_s",
        "certfile",
        "keyfile",
    }
)
SERVER_REQUIRED = frozenset({"allowed_hosts"})
AUTH_KEYS = frozenset({"password_hash", "secret_key", "secret_key_file", "session_hours"})
AUTH_REQUIRED = frozenset({"password_hash"})
ALLOW_KEYS = frozenset({"clients"})
ALLOW_REQUIRED = frozenset({"clients"})
TARGET_KEYS = frozenset({"id", "label", "argv", "cwd", "env"})
TARGET_REQUIRED = frozenset({"id", "label", "argv"})


class ConfigError(Exception):
    """One or more configuration problems, each already prefixed by the file."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


@dataclass(frozen=True, slots=True)
class Target:
    """One executable the client may start, addressed by an opaque id."""

    id: str
    label: str
    argv: tuple[str, ...]
    cwd: str | None
    env: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Limits:
    """Wire-contract and backpressure limits shared by every session."""

    send_stall_timeout_s: float
    idle_timeout_s: float
    input_cap_bytes: int = 1_048_576
    output_high_water: int = 262_144
    output_low_water: int = 65_536
    frame_bytes: int = 4096


@dataclass(frozen=True, slots=True)
class Config:
    """The immutable, fully validated configuration."""

    bind: str
    port: int
    threads: int
    allowed_hosts: frozenset[str]
    # Origin netlocs a page may present.  Every entry is ``host:port``; the bare
    # host is present only when that port is the default for the scheme, so a
    # page on another service of the same host (same site, other origin) cannot
    # authenticate with this server's cookie.
    allowed_origins: frozenset[str]
    max_sessions: int
    idle_timeout_s: float
    send_stall_timeout_s: float
    certfile: Path | None
    keyfile: Path | None
    cookie_secure: bool
    allowed_networks: tuple[IPv4Network | IPv6Network, ...]
    password_hash: str
    secret_key: bytes
    session_ttl_s: int
    targets: tuple[Target, ...]
    target_by_id: Mapping[str, Target]
    limits: Limits
    cookie_name: str = COOKIE_NAME
    expected_origin_scheme: str = "http"


def load(path: Path) -> Config:
    """Read *path* and return a validated :class:`Config`.

    Raises :class:`ConfigError` listing every failure.  The password hash and
    the signing secret never appear in a problem message.
    """

    path = Path(path)
    raw, file_mode = _read_config(path)

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError([_msg(path, "ERR-CFG-0002", f"not valid UTF-8: {exc}")]) from None

    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError([_msg(path, "ERR-CFG-0002", str(exc))]) from None

    problems: list[str] = []

    if file_mode & _SHARED_MODE_BITS:
        problems.append(
            _msg(path, "ERR-CFG-0011", "config file is readable or writable by group or other")
        )

    if not isinstance(document, dict):  # defensive; tomllib always returns a dict
        raise ConfigError([_msg(path, "ERR-CFG-0002", "top level is not a table")])

    _check_keys(path, problems, document, "", TOP_KEYS, TOP_KEYS)

    server = _table(path, problems, document, "server")
    auth = _table(path, problems, document, "auth")
    allow = _table(path, problems, document, "allow")
    _check_keys(path, problems, server, "server.", SERVER_KEYS, SERVER_REQUIRED)
    _check_keys(path, problems, auth, "auth.", AUTH_KEYS, AUTH_REQUIRED)
    _check_keys(path, problems, allow, "allow.", ALLOW_KEYS, ALLOW_REQUIRED)

    bind = _server_bind(path, problems, server)
    port = _server_port(path, problems, server)
    threads = _server_threads(path, problems, server)
    max_sessions = _server_max_sessions(path, problems, server, threads)
    idle_timeout_s = _server_idle_timeout(path, problems, server)
    send_stall_timeout_s = _server_send_stall(path, problems, server)
    certfile, keyfile = _tls_pair(path, problems, server)
    scheme = "https" if certfile else "http"
    allowed_hosts, allowed_origins = _server_allowed_hosts(path, problems, server, port, scheme)
    allowed_networks = _allow_clients(path, problems, allow)
    password_hash = _auth_password_hash(path, problems, auth)
    secret_key = _auth_secret(path, problems, auth)
    session_ttl_s = _auth_session_hours(path, problems, auth)
    targets = _targets(path, problems, document)

    if problems:
        raise ConfigError(problems)

    limits = Limits(
        send_stall_timeout_s=send_stall_timeout_s,
        idle_timeout_s=idle_timeout_s,
    )
    return Config(
        bind=bind,
        port=port,
        threads=threads,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
        max_sessions=max_sessions,
        idle_timeout_s=idle_timeout_s,
        send_stall_timeout_s=send_stall_timeout_s,
        certfile=certfile,
        keyfile=keyfile,
        cookie_secure=certfile is not None,
        allowed_networks=allowed_networks,
        password_hash=password_hash,
        secret_key=secret_key,
        session_ttl_s=session_ttl_s,
        targets=targets,
        target_by_id=MappingProxyType({target.id: target for target in targets}),
        limits=limits,
        cookie_name=COOKIE_NAME,
        expected_origin_scheme=scheme,
    )


def _read_config(path: Path) -> tuple[bytes, int]:
    """Read the config through one fd, so the mode checked is the mode read."""

    fd = -1
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        info = os.fstat(fd)
        if info.st_size > MAX_CONFIG_BYTES:
            raise ConfigError(
                [_msg(path, "ERR-CFG-0001", "config file is larger than 1 MiB")]
            )
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            raw = handle.read()
        return raw, info.st_mode
    except OSError as exc:
        raise ConfigError(
            [_msg(path, "ERR-CFG-0001", f"cannot read config: {exc.strerror or exc}")]
        ) from None
    finally:
        if fd >= 0:
            os.close(fd)


def _msg(path: Path, code: str, message: str) -> str:
    return f"{path}: {code}: {message}"


def _check_keys(
    path: Path,
    problems: list[str],
    table: Mapping[str, Any],
    prefix: str,
    allowed: frozenset[str],
    required: frozenset[str],
) -> None:
    for key in table:
        if key not in allowed:
            problems.append(_msg(path, "ERR-CFG-0003", f"unknown key {prefix}{key}"))
    for key in sorted(required):
        if key not in table:
            problems.append(_msg(path, "ERR-CFG-0003", f"missing key {prefix}{key}"))


def _table(
    path: Path,
    problems: list[str],
    document: Mapping[str, Any],
    name: str,
) -> Mapping[str, Any]:
    value = document.get(name, {})
    if name not in document:
        problems.append(_msg(path, "ERR-CFG-0003", f"missing table [{name}]"))
        return {}
    if not isinstance(value, dict):
        problems.append(_msg(path, "ERR-CFG-0003", f"[{name}] must be a table"))
        return {}
    return value


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _server_bind(path: Path, problems: list[str], server: Mapping[str, Any]) -> str:
    # start.sh exports the effective bind address, so a --host/HOST override
    # reaches the app and the Origin check derives from the same value.
    override = os.environ.get("WEBTERMINAL_BIND")
    label = "WEBTERMINAL_BIND" if override else "server.bind"
    bind = override if override else server.get("bind", "0.0.0.0")
    if not isinstance(bind, str):
        problems.append(_msg(path, "ERR-CFG-0009", f"{label} must be a string"))
        return "0.0.0.0"
    try:
        ip_address(bind)
    except ValueError:
        problems.append(_msg(path, "ERR-CFG-0009", f"{label} is not an IP literal: {bind}"))
        return "0.0.0.0"
    return bind


def _server_port(path: Path, problems: list[str], server: Mapping[str, Any]) -> int:
    override = os.environ.get("WEBTERMINAL_PORT")
    label = "WEBTERMINAL_PORT" if override else "server.port"
    if override:
        try:
            port = int(override, 10)
        except ValueError:
            problems.append(_msg(path, "ERR-CFG-0009", f"{label} is not an integer: {override}"))
            return 8080
    else:
        port = server.get("port", 8080)
    if not _is_int(port):
        problems.append(_msg(path, "ERR-CFG-0009", f"{label} must be an integer"))
        return 8080
    if not 1 <= port <= 65535:
        problems.append(_msg(path, "ERR-CFG-0009", f"{label} must be 1..65535"))
        return 8080
    return port


def _server_threads(path: Path, problems: list[str], server: Mapping[str, Any]) -> int:
    threads = server.get("threads", 16)
    if not _is_int(threads):
        problems.append(_msg(path, "ERR-CFG-0009", "server.threads must be an integer"))
        return 16
    if not 2 <= threads <= 256:
        problems.append(_msg(path, "ERR-CFG-0009", "server.threads must be 2..256"))
        return 16
    return threads


def _server_max_sessions(
    path: Path,
    problems: list[str],
    server: Mapping[str, Any],
    threads: int,
) -> int:
    max_sessions = server.get("max_sessions", 8)
    if not _is_int(max_sessions):
        problems.append(_msg(path, "ERR-CFG-0009", "server.max_sessions must be an integer"))
        return 8
    if max_sessions < 1:
        problems.append(_msg(path, "ERR-CFG-0009", "server.max_sessions must be at least 1"))
        return 8
    if max_sessions + 8 > threads:
        problems.append(
            _msg(
                path,
                "ERR-CFG-0009",
                f"server.max_sessions + 8 must not exceed server.threads ({threads})",
            )
        )
    return max_sessions


def _server_idle_timeout(path: Path, problems: list[str], server: Mapping[str, Any]) -> float:
    value = server.get("idle_timeout_s", 0)
    if not _is_int(value):
        problems.append(_msg(path, "ERR-CFG-0009", "server.idle_timeout_s must be an integer"))
        return 0.0
    if value < 0:
        problems.append(_msg(path, "ERR-CFG-0009", "server.idle_timeout_s must be >= 0"))
        return 0.0
    return float(value)


def _server_send_stall(path: Path, problems: list[str], server: Mapping[str, Any]) -> float:
    value = server.get("send_stall_timeout_s", 20)
    if not _is_int(value):
        problems.append(
            _msg(path, "ERR-CFG-0009", "server.send_stall_timeout_s must be an integer")
        )
        return 20.0
    if value < 5:
        problems.append(
            _msg(path, "ERR-CFG-0009", "server.send_stall_timeout_s must be >= 5")
        )
        return 20.0
    return float(value)


def _tls_pair(
    path: Path,
    problems: list[str],
    server: Mapping[str, Any],
) -> tuple[Path | None, Path | None]:
    cert_raw = server.get("certfile", "")
    key_raw = server.get("keyfile", "")
    if not isinstance(cert_raw, str):
        problems.append(_msg(path, "ERR-CFG-0010", "server.certfile must be a string path"))
        cert_raw = ""
    if not isinstance(key_raw, str):
        problems.append(_msg(path, "ERR-CFG-0010", "server.keyfile must be a string path"))
        key_raw = ""

    certfile = Path(cert_raw) if cert_raw else None
    keyfile = Path(key_raw) if key_raw else None
    if (certfile is None) != (keyfile is None):
        problems.append(_msg(path, "ERR-CFG-0010", "server.certfile and server.keyfile must both be set or both empty"))
        return None, None
    for label, file_path in (("certfile", certfile), ("keyfile", keyfile)):
        if file_path is None:
            continue
        if not file_path.exists():
            problems.append(_msg(path, "ERR-CFG-0010", f"server.{label} does not exist: {file_path}"))
        elif not os.access(file_path, os.R_OK):
            problems.append(_msg(path, "ERR-CFG-0010", f"server.{label} is not readable: {file_path}"))
    return certfile, keyfile


def _server_allowed_hosts(
    path: Path,
    problems: list[str],
    server: Mapping[str, Any],
    port: int,
    scheme: str,
) -> tuple[frozenset[str], frozenset[str]]:
    raw = server.get("allowed_hosts")
    if not _is_str_list(raw) or not raw:
        problems.append(
            _msg(path, "ERR-CFG-0007", "server.allowed_hosts must be a non-empty list of strings")
        )
        return frozenset(), frozenset()

    default_port = DEFAULT_PORTS[scheme]
    hosts: set[str] = set()
    origins: set[str] = set()
    for entry in raw:
        parsed = _split_host_entry(entry)
        if parsed is None:
            problems.append(
                _msg(
                    path,
                    "ERR-CFG-0007",
                    f"allowed host must be lowercase host or host:port: {entry!r}",
                )
            )
            continue
        host, entry_port = parsed
        hosts.add(entry)
        if entry_port is None:
            hosts.add(f"{host}:{port}")
        origin_port = port if entry_port is None else entry_port
        origins.add(f"{host}:{origin_port}")
        if origin_port == default_port:
            origins.add(host)
    return frozenset(hosts), frozenset(origins)


def _split_host_entry(entry: str) -> tuple[str, int | None] | None:
    """Return ``(host, port-or-None)`` for a valid Host header value."""

    if not entry or entry != entry.lower():
        return None
    if "://" in entry or "/" in entry or any(character.isspace() for character in entry):
        return None

    if entry.startswith("["):
        end = entry.find("]")
        if end < 0:
            return None
        host = entry[1:end]
        rest = entry[end + 1 :]
        try:
            address = ip_address(host)
        except ValueError:
            return None
        if not isinstance(address, IPv6Address):
            return None
        if not rest:
            return host, None
        if not rest.startswith(":"):
            return None
        port_text = rest[1:]
        if not port_text.isdigit():
            return None
        port = int(port_text)
        if not 1 <= port <= 65535:
            return None
        return host, port

    if entry.count(":") > 1:
        return None
    if ":" in entry:
        host, port_text = entry.rsplit(":", 1)
        if not port_text.isdigit():
            return None
        port = int(port_text)
        if not 1 <= port <= 65535:
            return None
    else:
        host, port = entry, None

    if not host:
        return None
    try:
        ip_address(host)
    except ValueError:
        if len(host) > 253 or _HOSTNAME_RE.fullmatch(host) is None:
            return None
    return host, port


def _allow_clients(
    path: Path,
    problems: list[str],
    allow: Mapping[str, Any],
) -> tuple[IPv4Network | IPv6Network, ...]:
    raw = allow.get("clients")
    if not _is_str_list(raw) or not raw:
        problems.append(
            _msg(path, "ERR-CFG-0006", "allow.clients must be a non-empty list of CIDRs")
        )
        return ()

    networks: list[IPv4Network | IPv6Network] = []
    for entry in raw:
        try:
            network = ip_network(entry, strict=True)
        except ValueError:
            problems.append(_msg(path, "ERR-CFG-0006", f"invalid CIDR in allow.clients: {entry!r}"))
            continue
        if network.prefixlen == 0:
            problems.append(
                _msg(path, "ERR-CFG-0006", f"allow.clients must not contain a /0 network: {entry!r}")
            )
            continue
        networks.append(network)
    return tuple(networks)


def _auth_password_hash(
    path: Path,
    problems: list[str],
    auth: Mapping[str, Any],
) -> str:
    value = auth.get("password_hash")
    if value is None:
        return ""
    if not isinstance(value, str):
        problems.append(_msg(path, "ERR-CFG-0005", "auth.password_hash must be a string"))
        return ""
    if not (value.startswith("scrypt:") or value.startswith("pbkdf2:")):
        problems.append(
            _msg(path, "ERR-CFG-0005", "auth.password_hash must start with scrypt: or pbkdf2:")
        )
        return ""
    parts = value.split("$")
    if len(parts) != 3 or not all(parts) or len(parts[0].split(":")) < 3:
        problems.append(_msg(path, "ERR-CFG-0005", "auth.password_hash is not a valid Werkzeug hash"))
        return ""
    try:
        accepts_empty = check_password_hash(value, "")
    except Exception:
        problems.append(_msg(path, "ERR-CFG-0005", "auth.password_hash is not a valid Werkzeug hash"))
        return ""
    if accepts_empty:
        problems.append(_msg(path, "ERR-CFG-0005", "auth.password_hash must not accept an empty password"))
        return ""
    return value


def _auth_secret(
    path: Path,
    problems: list[str],
    auth: Mapping[str, Any],
) -> bytes:
    inline = auth.get("secret_key", "")
    file_name = auth.get("secret_key_file", "")
    if not isinstance(inline, str):
        problems.append(_msg(path, "ERR-CFG-0003", "auth.secret_key must be a string"))
        inline = ""
    if not isinstance(file_name, str):
        problems.append(_msg(path, "ERR-CFG-0003", "auth.secret_key_file must be a string"))
        file_name = ""

    if bool(inline) == bool(file_name):
        problems.append(
            _msg(
                path,
                "ERR-CFG-0003",
                "set exactly one of auth.secret_key and auth.secret_key_file",
            )
        )
        return b""

    if inline:
        secret = inline.encode("utf-8")
        _check_secret(path, problems, secret, inline, "auth.secret_key")
        return secret

    secret_path = Path(file_name)
    first_line = _read_secret_line(path, problems, secret_path)
    if first_line is None:
        return b""
    text = first_line.strip()
    secret = text.encode("utf-8")
    _check_secret(path, problems, secret, text, "auth.secret_key_file")
    return secret


def _read_secret_line(path: Path, problems: list[str], secret_path: Path) -> str | None:
    """Read the first line through one fd; None means a problem was recorded."""

    fd = -1
    try:
        fd = os.open(secret_path, os.O_RDONLY | os.O_NOFOLLOW)
        info = os.fstat(fd)
        if info.st_mode & _SHARED_MODE_BITS:
            problems.append(
                _msg(
                    path,
                    "ERR-CFG-0004",
                    f"auth.secret_key_file {secret_path} is readable or writable by group or other",
                )
            )
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            fd = -1
            return handle.readline()
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(
            _msg(path, "ERR-CFG-0004", f"cannot read auth.secret_key_file {secret_path}: {exc}")
        )
        return None
    finally:
        if fd >= 0:
            os.close(fd)


def _check_secret(path: Path, problems: list[str], secret: bytes, text: str, key: str) -> None:
    if len(secret) < MIN_SECRET_BYTES:
        problems.append(_msg(path, "ERR-CFG-0004", f"{key} must be at least {MIN_SECRET_BYTES} bytes"))
    if text in _BANNED_SECRETS:
        problems.append(_msg(path, "ERR-CFG-0004", f"{key} is a placeholder value"))


def _auth_session_hours(
    path: Path,
    problems: list[str],
    auth: Mapping[str, Any],
) -> int:
    value = auth.get("session_hours", 12)
    if not _is_int(value):
        problems.append(_msg(path, "ERR-CFG-0009", "auth.session_hours must be an integer"))
        return 12 * 3600
    if not 1 <= value <= 720:
        problems.append(_msg(path, "ERR-CFG-0009", "auth.session_hours must be 1..720"))
        return 12 * 3600
    return value * 3600


def _targets(
    path: Path,
    problems: list[str],
    document: Mapping[str, Any],
) -> tuple[Target, ...]:
    raw = document.get("target")
    if not isinstance(raw, list) or not raw:
        problems.append(_msg(path, "ERR-CFG-0008", "at least one [[target]] is required"))
        return ()

    targets: list[Target] = []
    seen_ids: set[str] = set()
    for index, table in enumerate(raw):
        prefix = f"target[{index}]."
        if not isinstance(table, dict):
            problems.append(_msg(path, "ERR-CFG-0008", f"{prefix[:-1]} must be a table"))
            continue
        _check_keys(path, problems, table, prefix, TARGET_KEYS, TARGET_REQUIRED)

        target_id = table.get("id")
        valid_id = True
        if target_id is None:
            valid_id = False
        elif not isinstance(target_id, str) or _TARGET_ID_RE.fullmatch(target_id) is None:
            problems.append(
                _msg(path, "ERR-CFG-0008", f"{prefix}id must match ^[a-z0-9][a-z0-9_-]{{0,31}}$")
            )
            valid_id = False
        elif target_id in seen_ids:
            problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}id is duplicated: {target_id}"))
            valid_id = False
        else:
            seen_ids.add(target_id)

        label = table.get("label")
        valid_label = True
        if not isinstance(label, str) or not 1 <= len(label) <= 64:
            problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}label must be 1..64 characters"))
            valid_label = False

        argv_raw = table.get("argv")
        argv: tuple[str, ...] = ()
        valid_argv = True
        if not _is_str_list(argv_raw) or not argv_raw:
            problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}argv must be a non-empty list of strings"))
            valid_argv = False
        else:
            argv = tuple(argv_raw)
            if not os.path.isabs(argv[0]):
                problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}argv[0] must be an absolute path"))
                valid_argv = False
            elif not os.access(argv[0], os.X_OK):
                problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}argv[0] is not executable: {argv[0]}"))
                valid_argv = False

        cwd_raw = table.get("cwd", "")
        cwd: str | None = None
        valid_cwd = True
        if not isinstance(cwd_raw, str):
            problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}cwd must be a string"))
            valid_cwd = False
        elif cwd_raw:
            if not os.path.isabs(cwd_raw):
                problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}cwd must be absolute"))
                valid_cwd = False
            elif not os.path.isdir(cwd_raw):
                problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}cwd is not a directory: {cwd_raw}"))
                valid_cwd = False
            elif not os.access(cwd_raw, os.R_OK | os.X_OK):
                problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}cwd is not readable: {cwd_raw}"))
                valid_cwd = False
            else:
                cwd = cwd_raw

        env_raw = table.get("env", {})
        env: dict[str, str] = {}
        valid_env = True
        if not isinstance(env_raw, dict):
            problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}env must be a table"))
            valid_env = False
        else:
            for key, value in env_raw.items():
                if not isinstance(key, str) or _ENV_KEY_RE.fullmatch(key) is None:
                    problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}env key is invalid: {key!r}"))
                    valid_env = False
                elif not isinstance(value, str):
                    problems.append(_msg(path, "ERR-CFG-0008", f"{prefix}env value for {key} must be a string"))
                    valid_env = False
                else:
                    env[key] = value

        if valid_id and valid_label and valid_argv and valid_cwd and valid_env:
            targets.append(
                Target(
                    id=target_id,
                    label=label,
                    argv=argv,
                    cwd=cwd,
                    env=MappingProxyType(env),
                )
            )

    return tuple(targets)
