# MOD-0006 — `app.py`

| | |
|---|---|
| Module ID | MOD-0006 |
| Purpose | Composition root: build the app, register the gate and routes, install the shutdown hook, expose the CLI entry point. |
| Must not | Contain business logic, fork, parse TOML by hand, or create a thread or fd at import time. |
| Depends on | All other modules, Flask, flask-sock, `signal`, `logging`. |
| State owned | `app.extensions["webterminal"]` (config, registry, stopping) and the Flask `SECRET_KEY`. |
| Visibility | Public entry point: `webterminal` console script and `python -m webterminal`. |

## PROVIDES

### `create_app`

```python
def create_app(cfg: Config) -> Flask
```

| Field | Content |
|---|---|
| Purpose | Return a fully wired Flask app for a validated config. |
| Parameters | `cfg`; in; owned by the app after the call. |
| Returns | The app. |
| Raises | Nothing: config errors happen in `config.load`, before this is called. |
| Postconditions | `before_request` registered; `/ws/<target_id>`, `/settings` and the other page routes registered; `stopping` created; signal handlers chained; cookie settings applied; static route available; logging configured. |
| Side effects | Installs signal handlers in the main thread only (a no-op with a warning under a non-main thread, which is how the test harness runs it). |
| Context | Once per process, by gunicorn, before any request. |
| Timing | Milliseconds. |

### Flask settings applied

| Setting | Value |
|---|---|
| `SECRET_KEY` | `cfg.secret_key` |
| `SESSION_COOKIE_NAME` | `wt_session` |
| `SESSION_COOKIE_HTTPONLY` | `True` |
| `SESSION_COOKIE_SAMESITE` | `"Strict"` |
| `SESSION_COOKIE_SECURE` | `cfg.cookie_secure` |
| `PERMANENT_SESSION_LIFETIME` | `timedelta(seconds=cfg.session_ttl_s)` |
| `SESSION_REFRESH_EACH_REQUEST` | `False` (absolute expiry) |
| `MAX_CONTENT_LENGTH` | `4096` (the login form is the only POST) |
| `SOCK_SERVER_OPTIONS` | `{"ping_interval": 25, "max_message_size": 2 * 1024 * 1024}` |
| `TEMPLATES_AUTO_RELOAD` | `False` |
| Jinja `autoescape` | default `True`; no `|safe` anywhere |

### `before_request`

```python
def _gate() -> Response | None
```

Order, and the order is the requirement:

| # | Check | Applies to | On failure |
|---|---|---|---|
| 1 | `auth.client_in_networks(request.remote_addr, cfg.allowed_networks)` | all routes | `403` |
| 2 | endpoint in `{"login", "static"}` → exempt from the cookie check | — | — |
| 3 | cookie present and `auth.cookie_valid(...)` | all but exempt | `302 → /login` for `GET`, `401` for `POST`, no redirect for WS |
| 4 | `auth.host_ok(request.headers.get("Host"), cfg.allowed_hosts)` | all | `400` |
| 5 | `auth.origin_ok(request.headers.get("Origin"), cfg.allowed_hosts, cfg.cookie_secure, required=is_ws)` | login POST (`required=False`), WS (`required=True`) | `400` |
| 6 | WS endpoint only: require `request.headers.get("Upgrade", "").lower() == "websocket"`, then `slot = registry.reserve()`, resolve the target, store both on `flask.g` | WS | `400` not an upgrade; `404` unknown target; `503` + `Retry-After` full |

`is_ws` is exactly `request.url_rule is not None and request.url_rule.websocket`.
That attribute is set by flask-sock when it registers the route with
`websocket=True`. Do not substitute a check on `wsgi.url_scheme`: gunicorn sets
that from the request line and from `X-Forwarded-Proto`, never from the
`Upgrade` header, so it would be false for a real upgrade, the gate would answer
`302 → /login`, and the WS `Origin` check would never run.

Notes:

- `request.endpoint` is compared as a set of names. `static` is Flask's own
  endpoint for `/static/<path:filename>`; no prefix matching exists, so a new
  route is authenticated by default.
- `X-Forwarded-For` is never read and `ProxyFix` is never installed
  (REQ-AUTH-001). If a proxy is ever placed in front, the allowlist becomes
  wrong *silently*; this is RISK-0005, and the answer is "do not put one in
  front", not a trust list.
- Step 6 runs **before** the handshake, which is why a full server answers
  `503` and never `101`. The slot it reserves is handed to the view through
  `flask.g`; the view attaches the session to it. A slot reserved for a request
  whose handshake then fails is removed by the registry sweep after 30 s
  (`registry.md`).
- The WS view re-runs 1, 3, and 5 before forking and closes `1011` if they fail
  (REQ-AUTH-005). That duplication is deliberate.

### `build`

```python
def build() -> Flask
```

The gunicorn factory. Reads `WEBTERMINAL_CONFIG`, calls `config.load`, logs one
line naming the transport, the bind address, the port and `max_sessions`, and
returns the app. A config problem propagates as `ConfigError`, so gunicorn exits
non-zero instead of serving a half-valid configuration.

The CLI entry point (`python -m webterminal check`) is the operator-facing path
for the same validation; `start.sh run` is the only thing that starts a server,
and gunicorn owns the process.

## REQUIRES

| From | What |
|---|---|
| MOD-0001 | `load`, `Config` |
| MOD-0002 | the gate predicates |
| MOD-0003 | `Registry(cfg.max_sessions)` |
| MOD-0004 | nothing directly |
| MOD-0005 | the route functions |

## OWNS

| State | Scope |
|---|---|
| `app` | process |
| `stopping: threading.Event` | process; passed to every session |
| `Registry` | process |
| signal handler chaining | process |

## Shutdown

| Step | Who | Effect |
|---|---|---|
| 1 | gunicorn sends `SIGTERM` to the worker pid | gunicorn's own handler starts a graceful stop |
| 2 | our handler runs first: `stopping.set()`, then calls the previous handler | Every supervisor and view sees the event within 200 ms / 1 s, for every tab |
| 3 | supervisors tear down their sessions in parallel; views return | `SIGKILL` is never needed in the normal case |
| 4 | after `--graceful-timeout 15` gunicorn `SIGKILL`s anything left | The kernel closes masters; `PR_SET_PDEATHSIG` kills each direct child |

Worst case with N tabs is about 9 s and does not grow with N: each session's 5 s
teardown budget runs in its own supervisor thread, and the paths share only the
logging lock and the GIL (ADR-0005).

Our children are in their own sessions (`setsid` via `login_tty`), so gunicorn
signalling the worker *pid* does not reach them, and gunicorn never reaps them.
That is why the event plus the parent-death signal are the whole mechanism, and
why `SOCKET`/`KillMode` is not relied on.

## INVARIANTS

| # | Invariant |
|---|---|
| I1 | No thread, socket, or fd is created at import time, so `--preload` would be safe and tests can import freely. |
| I2 | `stopping` is created before any route can run. |
| I3 | The gate runs before dispatch for every route, including the WS route. |
| I4 | The app never reads the environment for a secret; the secret comes from the validated `Config`. |
| I5 | One worker process. A second worker would double `max_sessions` and split the registry; `start.sh` passes `--workers 1` and a test asserts it. |

## ERRORS

| Code | Meaning | Behaviour |
|---|---|---|
| `ERR-APP-0001` | Config invalid | `build` raises `ConfigError`; gunicorn exits non-zero with the problems on stderr |
| `ERR-APP-0002` | Signal handler not installed (not the main thread) | WARNING; the process relies on gunicorn's handler and PDEATHSIG |
| `ERR-APP-0003` | `SECRET_KEY` unset at first session use | Impossible after V3, but the app fails closed with a 500 and an ERROR log rather than starting an unsigned session |

## CONCURRENCY

`create_app` runs before threads exist. The gate is reentrant and reads only
immutable config plus the registry's atomic `full()`. The signal handler sets one
event and delegates; it logs nothing (a logging call in a signal handler can
deadlock).

## RESOURCES

One app object, one registry, one event. Static assets are read from disk per
request and may be cached by the browser (they are version-pinned); HTML and
JSON carry `Cache-Control: no-store`, as `contracts/api.md` §1 requires.

## VERIFICATION

| Clause | Method | Test | Where |
|---|---|---|---|
| Gate order 1→5, each failing alone | integration, one request per check | T-0060 | host |
| Gate applies to `/login`, `/static`, `/api/capacity`, `/settings`, `/ws/*` | integration, endpoint × check matrix | T-0061 | host |
| A new route is authenticated by default | integration: register a dummy route, request without a cookie, expect `302`/`401` | T-0062 | host |
| Cookie attributes in both transports | integration: inspect `Set-Cookie` over HTTP and over TLS | T-0063 | host |
| Absolute expiry, no refresh | integration: two requests 1 s apart, assert `exp` unchanged | T-0064 | host |
| `stopping` set by SIGTERM closes sessions and returns within 15 s | integration with a real child | T-0065 | host |
| One worker only | shell assertion in `start.sh` test | T-0066 | host |
| No import-time thread or fd | host test: import the package, assert `threading.active_count() == 1` | T-0067 | host |
