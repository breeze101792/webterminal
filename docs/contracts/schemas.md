# Contract — `webterminal.toml`

The only configuration surface. Parsed with the standard library `tomllib`
(read-only, no round-trip). Loaded once at startup; no reload. If any rule in
§3 fails, the process refuses to start and names every failure.

Contract ID: **IF-0001**. Module: MOD-0001 `config.py`.
A complete example ships as `webterminal.example.toml` at the project root
(written by `build`, not by this doc set).

## 1. Shape

```toml
[server]
bind = "0.0.0.0"
port = 8080
threads = 16                 # declared gunicorn --threads; start.sh reads it
allowed_hosts = ["192.168.1.20:8080", "devbox.lan:8080"]
max_sessions = 8
idle_timeout_s = 0
send_stall_timeout_s = 20
certfile = ""
keyfile = ""

[auth]
password_hash = "scrypt:32768:8:1$..."
secret_key = ""              # inline, >= 32 bytes, or use secret_key_file
secret_key_file = ""
session_hours = 12

[allow]
clients = ["192.168.1.0/24", "100.64.0.0/10"]

[[target]]
id = "local"
label = "Local shell"
argv = ["/bin/bash", "-l"]
cwd = "/home/shaun"

[[target]]
id = "devbox"
label = "ssh devbox"
argv = ["/usr/bin/ssh", "-t", "devbox"]
cwd = "/home/shaun"
env = { SSH_AUTH_SOCK = "/run/user/1000/ssh-agent.socket" }
```

## 2. Keys

| Key | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `server.bind` | string | `"0.0.0.0"` | IPv4/IPv6 literal | Listen address passed to gunicorn |
| `server.port` | int | `8080` | 1–65535 | Listen port; also the port used in `allowed_hosts` |
| `server.threads` | int | `16` | count | The gunicorn `--threads` value `start.sh` passes. The single source of truth for the pool size |
| `server.allowed_hosts` | list[str] | — | `host[:port]`, lowercase, no scheme | Accepted `Host` values and accepted WS `Origin` host:port values |
| `server.max_sessions` | int | `8` | count | Concurrent live terminals **across every page and browser window**; must satisfy `max_sessions + 8 <= threads`. A tab whose session has ended holds no slot |
| `server.idle_timeout_s` | int | `0` | seconds; `0` disables | No client input **and** no PTY output for this long closes the session with `4000` |
| `server.send_stall_timeout_s` | int | `20` | seconds | No completed `ws.send` progress for this long aborts the session as a dead peer |
| `server.certfile` | string | `""` | path | TLS certificate; empty means plain HTTP |
| `server.keyfile` | string | `""` | path | TLS private key; set if and only if `certfile` is set |
| `auth.password_hash` | string | — | Werkzeug hash | `scrypt:` or `pbkdf2:` prefixed. Produced by `./start.sh passwd` |
| `auth.secret_key` | string | `""` | ≥ 32 bytes | Cookie signing key. Exactly one of this and `secret_key_file` |
| `auth.secret_key_file` | string | `""` | path | File containing the key; its first line is used, whitespace stripped. Must not be group/other readable or writable |
| `auth.session_hours` | int | `12` | hours, 1–720 | Cookie lifetime from issue; absolute, not sliding |
| `allow.clients` | list[str] | — | CIDR | Client networks. Empty is invalid, never "allow all" |
| `target[].id` | string | — | `^[a-z0-9][a-z0-9_-]{0,31}$` | URL path segment, dict key, and log field |
| `target[].label` | string | — | 1–64 characters | Shown in the select and the page title; inserted as text, never HTML |
| `target[].argv` | list[str] | — | non-empty, `argv[0]` absolute | Executed with `os.execvpe`; **no shell** |
| `target[].cwd` | string | `""` | absolute path | Child working directory; empty inherits the service's |
| `target[].env` | table[str,str] | `{}` | keys match `^[A-Za-z_][A-Za-z0-9_]*$` | Overlaid on the server environment. `TERM` defaults to `xterm-256color` when absent |

An unknown top-level table or key is an error, not a warning: a typo such as
`mx_session` must not leave the operator believing a limit is set.

## 3. Validation (every rule fails startup)

| # | Rule | Failure it prevents |
|---|---|---|
| V1 | The set of top-level keys is exactly `server, auth, allow, target`; each table's key set is exactly the list in §2 | A silently ignored typo |
| V2 | Exactly one of `auth.secret_key`, `auth.secret_key_file` is set | Ambiguity, and a fallback to a literal |
| V3 | The resolved secret is ≥ 32 bytes and not `change-me` / `CHANGEME` / the example value | Forgeable session cookies |
| V4 | `secret_key_file` is not writable by group or other | A key any local user can replace |
| V5 | `auth.password_hash` starts `scrypt:` or `pbkdf2:`, parses, and `check_password_hash` returns `False` for `""` without raising | Auth bypass, or a 500 on every login |
| V6 | `allow.clients` is non-empty; each entry parses with `ipaddress.ip_network(entry, strict=True)`; no `/0` | Host bits set (`10.0.0.1/24`) means the operator meant something else; `/0` is "allow the internet" |
| V7 | `allowed_hosts` is non-empty; each entry is lowercase, has no scheme or path, and parses as `host` or `host:port` | The Host/Origin check silently becoming a no-op |
| V8 | Every `targets` entry: id matches the pattern, ids are unique, `label` is 1–64 characters | A duplicate id shadowing another; an id that breaks a URL or a log line |
| V9 | `argv[0]` is absolute and `os.access(argv[0], os.X_OK)` | A relative path resolving through the service's `PATH` at exec time — a different binary than the one validated. Every shipped example uses `/usr/bin/ssh`, never bare `ssh` |
| V10 | `cwd` is empty, or absolute, exists, is a directory, and is `R_OK \| X_OK` for the service user | A child that dies after fork with an opaque error |
| V11 | Every `env` value is a `str`; every key matches the pattern | `execvpe` raising after fork |
| V12 | `1 <= max_sessions` and `max_sessions + 8 <= threads` | A wedged server: every pool thread held by a socket, so `/login` and `/static` never run |
| V13 | `1 <= port <= 65535`; `bind` parses as an IP literal | Bind failure at the first request instead of at startup |
| V14 | `certfile` and `keyfile` are both set or both empty; both are readable; `os.path.exists` | Half-TLS: a `Secure` cookie the browser drops over plain HTTP |
| V15 | `idle_timeout_s >= 0`; `send_stall_timeout_s >= 5`; `1 <= session_hours <= 720` | A timeout that can never fire, or one that kills a keystroke |
| V16 | The config file is not readable or writable by group or other | It holds the password hash and may hold the secret; a local account that can read it can forge a session |

Errors carry the file path and the TOML line when `tomllib` reports one. The
message lists all failures, not the first: fixing one typo per restart is a
waste of the operator's time.

## 4. Derived values (never configured)

| Derived | Rule |
|---|---|
| `cookie_secure` | `bool(certfile)`. REQ-OPS-001 |
| `expected_origin_scheme` | `"https"` if `certfile` else `"http"` |
| `allowed_networks` | `tuple(ip_network(x) for x in clients)`, both families |
| `allowed_hosts` | A frozenset of lowercased strings; `host` entries also match `host:port` |
| `cookie_name` | `"wt_session"` — not `session`, because cookies are not port-scoped and a sibling Flask app must not collide |
| `target_by_id` | `dict[str, Target]`; lookups are exact keys, never formatted strings |

The server does not compute the gunicorn command line from these values at
runtime; `start.sh` reads `server.threads`, `server.bind`, `server.port`,
`server.certfile`, and `server.keyfile` and passes them to gunicorn. One number,
two consumers, no drift.

## 5. Example operator commands

| Task | Command | Output |
|---|---|---|
| Hash a password | `./start.sh passwd` | Prompts twice without echo; prints the `password_hash` line to paste |
| New signing key | `./start.sh secret` | Prints 32 random bytes as base64 and the `chmod 600` line |
| Self-signed certificate | `./start.sh cert --host 192.168.1.20` | Writes `cert.pem`/`key.pem` with a SAN for that address |
