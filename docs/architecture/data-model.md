# Data model

Everything lives in one process. There is no database and no file written at
runtime.

## 1. Config (process lifetime, immutable)

| Field | Type | Unit / range | Source | Validation |
|---|---|---|---|---|
| `bind` | `str` | IPv4/IPv6 literal | `server.bind` | V13 |
| `port` | `int` | 1–65535 | `server.port` | V13 |
| `threads` | `int` | 2–256 | `server.threads` | V12 |
| `allowed_hosts` | `frozenset[str]` | lowercase `host[:port]` | `server.allowed_hosts` | V7 |
| `max_sessions` | `int` | 1 … `threads - 8` | `server.max_sessions` | V12 |
| `idle_timeout_s` | `float` | 0 = disabled | `server.idle_timeout_s` | V15 |
| `send_stall_timeout_s` | `float` | ≥ 5 | `server.send_stall_timeout_s` | V15 |
| `certfile`, `keyfile` | `Path \| None` | both or neither | `server.*` | V14 |
| `cookie_secure` | `bool` | derived | `certfile is not None` | — |
| `allowed_networks` | `tuple[IPv4Network \| IPv6Network, ...]` | non-empty | `allow.clients` | V6 |
| `password_hash` | `str` | Werkzeug hash | `auth.password_hash` | V5 |
| `secret_key` | `bytes` | ≥ 32 bytes | inline or file | V2–V4 |
| `session_ttl_s` | `int` | 3600–2 592 000 | `auth.session_hours` | V15 |
| `targets` | `tuple[Target, ...]` | non-empty | `[[target]]` | V8–V11 |
| `target_by_id` | `dict[str, Target]` | derived, exact keys | — | unique ids |

`Config` is frozen after load. A change requires a restart (`flows.md` F8).

## 2. Target (inside Config)

| Field | Type | Range | Note |
|---|---|---|---|
| `id` | `str` | `^[a-z0-9][a-z0-9_-]{0,31}$` | URL segment, dict key, log field. Never contains `/`, `.`, `%` |
| `label` | `str` | 1–64 characters | Display only, inserted with `textContent` |
| `argv` | `tuple[str, ...]` | non-empty; `argv[0]` absolute and executable | Passed to `execvpe`; no shell |
| `cwd` | `str \| None` | empty or absolute directory, `R_OK \| X_OK` | `None` inherits the service's cwd |
| `env` | `dict[str, str]` | pattern-checked keys, string values | Overlaid on `os.environ`; `TERM` defaulted to `xterm-256color` |

The PTY starts at `80×24` (`contracts/protocols.md` §3). There is no per-target
size: a configurable start size would be a key that the first client message
overrides a millisecond later.

## 2a. Limits (inside Config, passed to every session)

| Field | Type | Value |
|---|---|---|
| `input_cap_bytes` | `int` | 1 048 576 |
| `output_high_water` | `int` | 262 144 |
| `output_low_water` | `int` | 65 536 |
| `frame_bytes` | `int` | 4096 |
| `send_stall_timeout_s` | `float` | from `server.send_stall_timeout_s` |
| `idle_timeout_s` | `float` | from `server.idle_timeout_s` |
| `teardown_budget_s` | `float` | 5.0 (supervisor); the view waits 6.0 |

`Limits` is a frozen dataclass built by `config.load`. The first four are
constants of the wire contract, not configuration keys, because the page and
the protocol depend on them.

## 3. Slot (registry lifetime)

| Field | Type | Range | Note |
|---|---|---|---|
| `id` | `str` | 128-bit `token_urlsafe(16)` | Server-only. Never in a URL, never client-visible |
| `created` | `float` | monotonic seconds | Used by the sweep and the log line |
| `session` | `TerminalSession \| None` | `None` until `attach` | A slot with `session is None` for more than 30 s is a leak |

Capacity invariant: `len(registry._slots) <= max_sessions` at every instant,
including between reserve and attach.

## 4. TerminalSession (one PTY, one in-page tab)

N sessions coexist. They share nothing: no socket, no fd, no queue, no thread.
The word "tab" appears in this document only as a browser object; the server
data model has no tab entity (`data-model.md` §5).

| Field | Type | Lifetime | Owner |
|---|---|---|---|
| `target` | `Target` | session | immutable |
| `pid` | `int` | `FORKING` → `REAPED` | supervisor thread |
| `master` | `int` | `FORKING` → `DRAINING`; then `-1` | supervisor thread only |
| `input` | `SimpleQueue[bytes]` | session | `feed()` writes, supervisor reads |
| `input_pending` | `int` (bytes queued but unwritten) | session | incremented by `feed`, decremented by the supervisor as it writes; guarded by the same counter lock as `output_pending` |
| `output` | `SimpleQueue[bytes]` | session | supervisor writes, sender reads |
| `output_pending` | `int` (bytes queued) | session | guarded by a `threading.Lock` or an atomic counter |
| `last_client_input` | `float` | session | view thread writes, view thread reads |
| `last_pty_output` | `float` | session | sender/supervisor writes, view reads |
| `last_send_progress` | `float` | session | sender writes, view reads |
| `stop_event` | `threading.Event` | session | any thread sets; teardown is idempotent |
| `close_reason` | `str` | first writer wins | `peer`, `user`, `idle`, `child`, `stalled`, `overflow`, `shutdown`, `error` |
| `exit_status` | `int \| None` | `REAPED` | set once from `waitpid` |
| `done` | `bool` | `REAPED` | polled by the sweep |
| `owner_tid` | `int` | session | asserted in fd operations |

Numeric fields are plain Python floats and ints. There is no persistence, so
there is no migration, no schema version, and no unit ambiguity beyond the table
above.

All three timestamps are set to `time.monotonic()` in `start()`, before any
thread can read them. They are never left at their zero value: an unset
`last_pty_output` of `0.0` would make the idle check fire on the first tick for
any silent target with `idle_timeout_s > 0`.

## 5. Derived and transient

| Value | Type | Where |
|---|---|---|
| `{"max","used","full"}` | JSON | `/api/capacity`, computed from the registry at request time |
| Target list for the select | JSON embedded in the console HTML | `label` and `id` only; never `argv`, `cwd`, or `env` |

**The server has no tab model.** There is no tab id, no tab table, no tab count,
and no per-page state. A tab exists only in the browser, as an object holding a
socket, an xterm instance, a buffer, a label, and a state. The only server-side
consequence of multi-tab is that the same request path runs N times, and the
registry holds N slots. This is what makes a reload lose every tab and a browser
close end every session: nothing on the server could restore them.

| Cookie payload | `{"exp": int, "pw": str}` | Signed by Flask with `SECRET_KEY`; `pw` is SHA-256 of `password_hash`, first 16 hex characters |
| Log record | one line at start, one at end | `sid`, target id, pid, peer, reason, status. No payload |

## 6. Sizes and limits

| Limit | Value | Consequence when hit |
|---|---|---|
| Frame size | 4096 bytes | Never exceeded: the supervisor reads at most 4096 per iteration |
| Input queue | 1 MiB | `request_stop("overflow")`, close `4003` |
| Output high water | 256 KiB | Stop reading the PTY (child blocks in `write`), no drop |
| Output low water | 64 KiB | Resume reading |
| Scrollback | 5000 lines | Browser memory only; the server never keeps output |
| Cookie lifetime | `session_hours`, default 12 h | Re-login |
| Slot leak grace | 30 s | Sweep removes the slot with a WARNING |
| Drain budget | 1 s | Remaining output is dropped after the close, by design |
