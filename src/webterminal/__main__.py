"""Command-line entry point: ``python -m webterminal``."""

from __future__ import annotations

import argparse
import base64
import getpass
import ipaddress
import json
import os
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, Mapping

from werkzeug.security import generate_password_hash

from . import config
from .app import create_app

CERT_DAYS = 825
SECRET_BYTES = 32
KEY_FILE = "key.pem"
CERT_FILE = "cert.pem"
DEFAULT_OUT_DIR = "."


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "bootstrap":
        return _cmd_bootstrap(args)
    if args.command == "check":
        return _cmd_check(args.config)
    if args.command == "passwd":
        return _cmd_passwd()
    if args.command == "secret":
        return _cmd_secret()
    if args.command == "cert":
        return _cmd_cert(args.host, args.out)
    if args.command == "serve":
        return _cmd_serve(args.config)
    parser.error("unknown command")
    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="webterminal",
        description="Web terminal server and operator helpers.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    boot = sub.add_parser(
        "bootstrap",
        help="create webterminal.toml from the example, with a password, a key and resolved paths",
    )
    boot.add_argument("--config", required=True, type=Path, help="path to create")
    boot.add_argument(
        "--from",
        dest="template",
        default=Path("webterminal.example.toml"),
        type=Path,
        help="template to read (default: webterminal.example.toml)",
    )
    boot.add_argument(
        "--password-stdin",
        action="store_true",
        help="read one password line from stdin instead of prompting (automation)",
    )
    boot.add_argument("--force", action="store_true", help="overwrite an existing config")

    check = sub.add_parser("check", help="validate the config and print derived values")
    check.add_argument("--config", required=True, type=Path, help="path to webterminal.toml")

    sub.add_parser("passwd", help="prompt twice without echo and print a password_hash line")
    sub.add_parser("secret", help="print a 32-byte base64 signing key and chmod advice")

    cert = sub.add_parser("cert", help="write a self-signed certificate with an IP SAN")
    cert.add_argument("--host", required=True, help="IP address for the subjectAltName")
    cert.add_argument("--out", default=DEFAULT_OUT_DIR, type=Path, help="output directory")

    serve = sub.add_parser("serve", help="run the single-threaded development server")
    serve.add_argument("--config", required=True, type=Path, help="path to webterminal.toml")
    return parser


def _cmd_check(config_path: Path) -> int:
    try:
        cfg = config.load(config_path)
    except config.ConfigError as exc:
        _print_problems(exc)
        return 2

    print(f"config             {config_path}")
    print(f"transport          {'tls' if cfg.cookie_secure else 'plain'}")
    print(f"bind               {cfg.bind}")
    print(f"port               {cfg.port}")
    print(f"threads            {cfg.threads}")
    print(f"max_sessions       {cfg.max_sessions}")
    print(f"idle_timeout_s     {cfg.idle_timeout_s:g}")
    print(f"send_stall_timeout {cfg.send_stall_timeout_s:g}")
    print(f"cookie_name        {cfg.cookie_name}")
    print(f"cookie_secure      {cfg.cookie_secure}")
    print(f"session_hours      {cfg.session_ttl_s // 3600}")
    print(f"certfile           {cfg.certfile if cfg.certfile is not None else '(none)'}")
    print(f"keyfile            {cfg.keyfile if cfg.keyfile is not None else '(none)'}")
    print("allowed_hosts      " + ", ".join(sorted(cfg.allowed_hosts)))
    print("allowed_networks   " + ", ".join(str(network) for network in cfg.allowed_networks))
    for target in cfg.targets:
        print(f"target             {target.id}: {target.label}")
    return 0


def _cmd_bootstrap(args: argparse.Namespace) -> int:
    """Write a working config from the example: the first-run path.

    Fills the values the example cannot know: the password hash, the signing
    key, the host names, the client networks, and the absolute paths of the
    target programs on this machine. Everything else comes from the template.
    """

    target: Path = args.config
    template: Path = args.template
    if target.exists() and not args.force:
        print(f"config already exists: {target}")
        return 0
    if not template.exists():
        print(f"template not found: {template}", file=sys.stderr)
        return 2

    try:
        document = tomllib.loads(template.read_text())
    except tomllib.TOMLDecodeError as exc:
        print(f"{template}: {exc}", file=sys.stderr)
        return 2

    password = _read_password(args.password_stdin)
    if password is None:
        return 1

    server = document.setdefault("server", {})
    auth = document.setdefault("auth", {})
    allow = document.setdefault("allow", {})

    port = int(server.get("port", 8080))
    hosts = _allowed_hosts(port)
    networks = _allowed_networks(allow.get("clients"))

    auth["password_hash"] = generate_password_hash(password, method="scrypt")
    auth["secret_key"] = base64.b64encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii")
    auth["secret_key_file"] = ""
    server["allowed_hosts"] = hosts
    allow["clients"] = networks

    targets = document.get("target")
    if not isinstance(targets, list) or not targets:
        print("the template defines no [[target]]", file=sys.stderr)
        return 2
    kept: list[dict[str, Any]] = []
    for entry in targets:
        if not isinstance(entry, dict):
            continue
        argv = entry.get("argv")
        if not isinstance(argv, list) or not argv:
            continue
        resolved = _resolve_program(str(argv[0]))
        if resolved is None:
            print(f"skipping target {entry.get('id')!r}: {argv[0]} is not on this host")
            continue
        argv[0] = resolved
        entry["argv"] = argv
        entry["cwd"] = str(Path(entry.get("cwd") or Path.home()))
        kept.append(entry)
    if not kept:
        print("no target program exists on this host; edit the template", file=sys.stderr)
        return 2
    document["target"] = kept

    text = _dump_toml(document, template)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    target.chmod(stat.S_IRUSR | stat.S_IWUSR)

    try:
        cfg = config.load(target)
    except config.ConfigError as exc:
        _print_problems(exc)
        print(f"wrote {target}, but it does not validate; edit it", file=sys.stderr)
        return 2

    print(f"config             {target}")
    print(f"transport          {'tls' if cfg.cookie_secure else 'plain'}")
    print(f"bind               {cfg.bind}:{cfg.port}")
    print("allowed_hosts      " + ", ".join(sorted(cfg.allowed_hosts)))
    print("allowed_networks   " + ", ".join(str(n) for n in cfg.allowed_networks))
    for entry in cfg.targets:
        print(f"target             {entry.id}: {entry.label}")
    print("Review allowed_hosts and allowed_networks before exposing the port.")
    return 0


def _read_password(from_stdin: bool) -> str | None:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\n")
        if not password:
            print("stdin was empty", file=sys.stderr)
            return None
        return password
    if not sys.stdin.isatty():
        print(
            "no terminal to ask for a password; pass --password-stdin or run "
            "./start.sh passwd",
            file=sys.stderr,
        )
        return None
    password = getpass.getpass("New password: ")
    confirm = getpass.getpass("Repeat: ")
    if not password:
        print("password must not be empty", file=sys.stderr)
        return None
    if password != confirm:
        print("passwords do not match", file=sys.stderr)
        return None
    if len(password) < 12:
        print("note: fewer than 12 characters; this is the only credential", file=sys.stderr)
    return password


def _allowed_hosts(port: int) -> list[str]:
    names: list[str] = ["localhost", "127.0.0.1"]
    hostname = socket.gethostname()
    if hostname:
        names.append(hostname)
    address = _primary_address()
    if address:
        names.append(address)
    seen: list[str] = []
    for name in names:
        entry = f"{name.lower()}:{port}"
        if entry not in seen:
            seen.append(entry)
    return seen


def _primary_address() -> str | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 9))  # no packet is sent for UDP connect
        address = sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()
    return address if address and not address.startswith("127.") else None


def _allowed_networks(base: Any) -> list[str]:
    networks: list[str] = []
    if isinstance(base, list):
        for entry in base:
            if not isinstance(entry, str):
                continue
            try:
                text = str(ipaddress.ip_network(entry, strict=False))
            except ValueError:
                print(f"skipping invalid [allow].clients entry: {entry!r}", file=sys.stderr)
                continue
            if text not in networks:
                networks.append(text)
    for entry in ("127.0.0.0/8", "::1/128"):
        if entry not in networks:
            networks.append(entry)
    address = _primary_address()
    if address:
        try:
            network = ipaddress.ip_network(f"{address}/24", strict=False)
        except ValueError:
            return networks
        text = str(network)
        if text not in networks:
            networks.append(text)
    return networks


def _resolve_program(program: str) -> str | None:
    if os.access(program, os.X_OK) and os.path.isabs(program):
        return program
    found = shutil.which(Path(program).name)
    return found


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, Mapping):
        inner = ", ".join(f"{key} = {_toml_value(item)}" for key, item in value.items())
        return "{ " + inner + " }"
    raise TypeError(f"cannot write {type(value).__name__} to TOML")


def _dump_toml(document: Mapping[str, Any], template: Path) -> str:
    lines = [
        "# Generated by `./start.sh` from " + template.name + ".",
        "# The full key reference is docs/contracts/schemas.md.",
        "# Edit a target's cwd to change where its shell starts.",
        "",
    ]
    for name in ("server", "auth", "allow"):
        table = document.get(name)
        if not isinstance(table, Mapping):
            continue
        lines.append(f"[{name}]")
        for key, value in table.items():
            lines.append(f"{key} = {_toml_value(value)}")
        lines.append("")
    for entry in document.get("target", []):
        lines.append("[[target]]")
        for key, value in entry.items():
            lines.append(f"{key} = {_toml_value(value)}")
        lines.append("")
    return "\n".join(lines)


def _cmd_passwd() -> int:
    password = getpass.getpass("Password: ")
    confirm = getpass.getpass("Repeat: ")
    if not password:
        print("password must not be empty", file=sys.stderr)
        return 1
    if password != confirm:
        print("passwords do not match", file=sys.stderr)
        return 1
    print(f'password_hash = "{generate_password_hash(password, method="scrypt")}"')
    return 0


def _cmd_secret() -> int:
    encoded = base64.b64encode(os.urandom(SECRET_BYTES)).decode("ascii")
    print(f'secret_key = "{encoded}"')
    print()
    print("# Or keep it in a separate file:")
    print(f"#   printf '%s\\n' '{encoded}' > webterminal.secret")
    print("#   chmod 600 webterminal.secret")
    return 0


def _cmd_cert(host: str, out_dir: Path) -> int:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        print("--host must be an IP address", file=sys.stderr)
        return 2

    openssl = shutil.which("openssl")
    if openssl is None:
        print("openssl was not found on PATH", file=sys.stderr)
        return 1

    out_dir.mkdir(parents=True, exist_ok=True)
    cert_path = out_dir / CERT_FILE
    key_path = out_dir / KEY_FILE
    command = [
        openssl,
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-days",
        str(CERT_DAYS),
        "-keyout",
        str(key_path),
        "-out",
        str(cert_path),
        "-subj",
        f"/CN={address}",
        "-addext",
        f"subjectAltName=IP:{address}",
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        message = result.stderr.strip() or "openssl failed"
        print(message, file=sys.stderr)
        return 1

    try:
        key_path.chmod(0o600)
    except OSError as exc:
        print(f"could not restrict {key_path}: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {cert_path}")
    print(f"wrote {key_path}")
    return 0


def _cmd_serve(config_path: Path) -> int:
    try:
        cfg = config.load(config_path)
    except config.ConfigError as exc:
        _print_problems(exc)
        return 2

    print(
        "WARNING: development server, single-threaded and not for production",
        file=sys.stderr,
    )
    app = create_app(cfg)
    ssl_context = None
    if cfg.certfile is not None and cfg.keyfile is not None:
        ssl_context = (str(cfg.certfile), str(cfg.keyfile))
    try:
        app.run(
            host=cfg.bind,
            port=cfg.port,
            threaded=False,
            debug=False,
            use_reloader=False,
            ssl_context=ssl_context,
        )
    except KeyboardInterrupt:
        return 0
    return 0


def _print_problems(exc: config.ConfigError) -> None:
    for problem in exc.problems:
        print(problem, file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
