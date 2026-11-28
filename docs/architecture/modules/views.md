# MOD-0005 — `views.py`

| | |
|---|---|
| Module ID | MOD-0005 |
| Purpose | The Flask routes and the glue that joins one socket to one session. |
| Must not | `fork()`, call `waitpid`, touch the master fd, or keep owning a session after it releases its slot. |
| Depends on | MOD-0001 `config`, MOD-0002 `auth`, MOD-0003 `registry`, MOD-0004 `terminal`, Flask, flask-sock. |
| State owned | None beyond the request. Every long-lived object belongs to `app` (config, registry, stopping) or to a session. |
| Visibility | Internal; registered by `app.py`. |

## PROVIDES

### `index` and `settings`

```python
def index() -> str
def settings() -> str
```

Both render `console.html` through one private helper. `index` passes
`initial_view="console"`; `settings` passes `initial_view="settings"`, which the
template uses to reveal the Settings page server-side and mark `#wt-app` inert.
Same context in both cases: the target list (`id`, `label` only), the cleartext
flag, `max_sessions`, and `session_hours`. `Cache-Control: no-store`.
Everything inserted with `textContent` or Jinja autoescape; no user- or
config-derived value reaches an attribute without escaping.

`settings` is registered like any other view. It is **not** added to the
cookie-exempt set in `app.py`, so the default gate authenticates it.

### `login`

```python
def login() -> Response
```

| Method | Behaviour |
|---|---|
| `GET` | Renders the form; `302 → /` when the cookie is already valid |
| `POST` | Throttle check → `429` if refused; `auth.password_matches` → `session.permanent = True`, set the cookie, `303 → /`; on failure record the attempt, `401` with the error state, after padding the response to at least 300 ms |

`session.permanent = True` is what makes Flask emit `Max-Age` and honour
`PERMANENT_SESSION_LIFETIME`; without it the cookie dies with the browser and
`session_hours` does nothing.

The throttle key is the peer address, mapped to IPv4 first and reduced to a /64
prefix only when it is native IPv6, so a mapped IPv4 address is not collapsed
into one shared bucket (REQ-AUTH-007). The check runs before the hash, so a
throttled request costs no CPU.

On success the slot is **not** reserved; capacity is a console concern
(`contracts/api.md` §4).

### `capacity`

```python
def capacity() -> Response
```

Returns `{"max", "used", "full"}` from `registry.snapshot()`. Read-only; never
reserves.

### `ws`

```python
def ws(ws, target_id: str) -> None
```

flask-sock calls the view as `f(ws, *view_args)`, so the socket comes first and
the URL variable second. The reverse binds the id to the socket and fails on
the first request.

`before_request` has already run the gate for this endpoint — including the
capacity **reservation** — and stored the slot and the resolved target on
`flask.g`. The view owns the session and re-checks defensively.

```
1  target = g.wt_target, slot = g.wt_slot          both placed by the gate
2  re-check allowlist, cookie, Origin              else close 1011, release, return
3  session = TerminalSession(target, limits, stopping)
4  registry.attach(slot, session)
5  session.start()                                 on SpawnError: release, close 4001
6  start the sender thread
7  loop: msg = ws.receive(timeout=1.0)
      None            -> tick: idle, stall, stopping
      str             -> control frame (resize) or ignore
      bytes           -> session.feed(msg); last_client_input = now
      ConnectionClosed-> break
8  finally (nested):
      try:
          request_stop("peer") if not already stopping
          session.wait(6.0)
          join the sender (<= 2 s)
      finally:
          try: ws.close(reason_code)          # frame first: shutdown would drop it
          except (ConnectionClosed, OSError): pass
          try: ws.sock.shutdown(SHUT_RDWR)     # stops the library's reader thread
          except OSError: pass
          registry.release(slot)
```

Why each part:

- **Every client-interpretable refusal is an HTTP status from the gate**, never
  a close code. The gate reserves before the upgrade, so capacity cannot fail
  after it. A failure in step 2 is a bug in the gate, not a verdict, and closes
  `1011`.
- **`wait(6.0)` exceeds the supervisor's whole 5 s teardown budget**
  (`terminal.md` §Teardown). The view waits and never intervenes: if the wait
  times out it logs ERROR and releases the slot, without signalling and without
  `waitpid`, because only the supervisor owns the pid and the fd
  (`terminal.md` I5). A child left behind by a wedged supervisor dies with the
  process, when `PDEATHSIG` fires.
- **The socket calls are wrapped.** Both raise on the most common path: the
  peer is already gone, the library's reader thread has closed the fd, and
  `close()` raises `ConnectionClosed` when `connected` is already false.
  `release` therefore sits in the innermost `finally`; a socket exception must
  never leak a slot.
- Step 2 exists because suppressing the `101` from `before_request` is inferred
  from Flask's dispatch order, not documented by flask-sock
  (`docs/research/pty-web-terminal-facts.md` §1).

### The tick (step 8, `msg is None`)

Runs at most once per second, in the view thread, and only makes decisions:

| Check | Condition | Action |
|---|---|---|
| stopping | the process-wide `stopping` event is set | `request_stop("shutdown")`, break |
| idle | `idle_timeout_s > 0` and `now - max(last_client_input, last_pty_output) > idle_timeout_s` | `request_stop("idle")`, break |
| stall | `output_pending()` and `now - last_progress() > send_stall_timeout_s` | `request_stop("stalled")`; `ws.sock.shutdown(SHUT_RDWR)`; break |
| child | `session.done` | break |

The stall check is the only enforcement of REQ-TERM-008: `ws.send` cannot take
a socket timeout (ADR-0003, consequence 1), so a blocked sender is unblocked by
`shutdown()`, which makes its `send` raise `EPIPE`.

### `sender` (private thread body)

```
while True:
    chunk = session.next_output(0.5)
    if chunk is None:
        if session.done: break
        continue
    ws.send(chunk)              # binary
    session.mark_progress()
```

One `ws.send` caller per session. A chunk is never split or merged; the
supervisor already produced ≤ 4096-byte chunks.

### `_encode_control` / `_decode_control` (private)

The 40-line codec pinned by `contracts/protocols.md` §2. `_decode_control`
returns `("resize", rows, cols)` or `None`; it never raises and never closes the
socket on bad input.

### Close-code mapping (private constant)

| Reason | Code | Sent by |
|---|---|---|
| `child` with status 0 | `1000` | view, in `finally`, after the sender is joined |
| `child` with status ≠ 0, or `exec` failed | `4001` | view |
| spawn failed (`SpawnError`) | `4001` | view |
| `idle` | `4000` | view |
| `peer` | none (the peer is gone) | — |
| `stalled` | `4002` | view after `shutdown()`; usually unreachable, the fd is already gone |
| `overflow` | `4003` | view |
| `shutdown` | `1001` | view |
| `error`, or a failed defensive re-check | `1011` | view |

The final output is flushed before the close frame: the sender is joined first,
then `ws.close(code)` (REQ-TERM-005 and `contracts/protocols.md` §4).

## REQUIRES

| From | What |
|---|---|
| MOD-0001 | `Config`, `Target` |
| MOD-0002 | `client_in_networks`, `host_ok`, `origin_ok`, `password_matches`, `cookie_payload`, `cookie_valid`, `Throttle` |
| MOD-0003 | `Registry.reserve/attach/release/snapshot/full` |
| MOD-0004 | `TerminalSession` and its queue API |
| Flask | `request`, `session`, `render_template`, `redirect`, `jsonify` |
| flask-sock | `Sock.route` on `/ws/<target_id>` |

## OWNS

Nothing after the request returns. Within a request: the slot reference and the
session reference, both released in `finally`.

## INVARIANTS

| # | Invariant |
|---|---|
| I1 | Every exit path from `ws` runs `registry.release(slot)`, including when a socket call raises. |
| I2 | No fork happens unless the gate reserved a slot and the view's re-check passed. |
| I3 | Exactly one sender thread per session, started only after `start()` returned a pid. |
| I4 | The view thread never reads or writes the master fd. |
| I5 | A refusal before the upgrade is an HTTP status; a refusal after it is a close frame. Never both. |
| I6 | No target id, header, or config string is interpolated into HTML without escaping; `textContent` on the client. |
| I7 | The view never signals the child and never calls `waitpid`; a stuck supervisor is logged, not killed from here. |

## ERRORS

| Code | Meaning | Response |
|---|---|---|
| `ERR-VIEW-0001` | Unknown target | `404` from the gate, before upgrade |
| `ERR-VIEW-0002` | Gate left no slot or target on `flask.g` | close `1011`; a bug, logged at ERROR |
| `ERR-VIEW-0003` | Spawn failed | close `4001`, ERROR log with the target id |
| `ERR-VIEW-0004` | Supervisor stuck past `wait(6.0)` | ERROR log, slot released; the child dies with the process |
| `ERR-VIEW-0005` | Unexpected exception after upgrade | close `1011`, exception logged with the sid |
| `ERR-VIEW-0006` | Login throttled | `429` with `Retry-After`; no hash computed |

## CONCURRENCY

| Context | May call |
|---|---|
| view thread | everything in this module; `session.feed/resize/request_stop/wait`; `ws.receive/send(no)/close`; `sock.shutdown` |
| sender thread | `session.next_output`, `session.mark_progress`, `ws.send` |
| supervisor thread | MOD-0004 internals only |

`ws.send` is never called from the view thread, and `ws.close` is never called
from the sender.

N sessions run concurrently, one per open tab, each with its own view, sender,
and supervisor. They share no lock, no queue, and no fd; the only shared objects
are the config (immutable), the registry (one lock, held for dict operations
only), the `stopping` event, and the logging lock. Nothing in this module may
serialise one tab's teardown behind another's.

## RESOURCES

Per request: the Flask request objects. Per session: one sender thread
(accounted in MOD-0004). The rendered console page is under 8 KiB plus three
vendored assets.

## VERIFICATION

| Clause | Method | Test | Where |
|---|---|---|---|
| No `101` without a cookie, under gunicorn gthread | integration: raw WS client asserts the HTTP status line is `401` and no `Upgrade` header | T-0050 | host |
| Refusal order: allowlist → cookie → Host/Origin → capacity | integration: four requests each failing exactly one check | T-0051 | host |
| `403` off-list on `/login` and `/static` too | integration | T-0052 | host |
| `/settings` is authenticated by the default gate and renders the page view | integration: matrix row plus template assertion | T-0069 | host |
| Unknown target → `404` before upgrade | integration | T-0053 | host |
| Capacity: pre-upgrade `503` with `Retry-After` | integration: `max=1`, one open socket, second request | T-0054 | host |
| Capacity decided before the upgrade: no fork on refusal, and the next attempt after a release succeeds | integration: fork count unchanged on `503`, then close one session and retry | T-0055 | host |
| Close codes: `1000`, `4000`, `4001`, `4003`, `1001` | integration with scripted children and configs | T-0056 | host |
| Stall: a client that stops reading is aborted at 20 s, thread freed | integration with a socket that never reads; assert the view returns | T-0057 | host |
| Idle: 4000 after the configured silence, output resets it | integration with two configs | T-0058 | host |
| Every exit path releases the slot | integration: after each of the above, `used == 0` | T-0059 | host |
