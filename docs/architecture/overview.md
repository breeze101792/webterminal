# Architecture overview

One Python process. Six modules. One PTY per in-page tab, each owned by exactly
one thread that is allowed to touch it.

## 1. Modularization decision

**Six modules.** Each exists for a trigger, not for tidiness. A seventh
(`protocol.py` for the frame codec) was considered and rejected: the codec is
about 40 lines with one producer and one consumer, so it stays two private
functions in `views.py` and is pinned as a wire contract in
`contracts/protocols.md` instead.

| Module | Trigger |
|---|---|
| MOD-0001 `config.py` | Testability in isolation: the validation table is a pure function over a dict, with no Flask and no sockets |
| MOD-0002 `auth.py` | Isolation: security predicates in one file with no I/O, called from two places (HTTP gate and WS re-check) |
| MOD-0003 `registry.py` | State ownership: one lock and one dict answer "how many sessions" |
| MOD-0004 `terminal.py` | Isolation: the fd-ownership and teardown rules must not be spread across the view; it is the only file allowed to `fork()` |
| MOD-0005 `views.py` | Real duplication: the gate and the session glue run for more than one route; the slot reserved in the gate is handed to the view |
| MOD-0006 `app.py` | Composition root: the only file that knows gunicorn and signals exist |

## 2. Components

```
                    browser (xterm.js 6, vanilla JS)
                             │  HTTPS or HTTP  +  WebSocket
┌────────────────────────────▼─────────────────────────────────┐
│ gunicorn, 1 worker, gthread, threads = server.threads        │
│                                                              │
│  app.py  ── composition root, before_request, shutdown hook  │
│     │                                                        │
│  views.py ── routes; text control codec; 3-thread session glue│
│     │                                                        │
│     ├── auth.py      CIDR · Host/Origin · password · cookie   │
│     ├── config.py    TOML in, validated Config out            │
│     ├── registry.py  slots, capacity, sweep                  │
│     └── terminal.py  PTY: fork · read · write · resize · reap │
└──────────┬───────────────────────────┬───────────────────────┘
           │ fork + execvpe            │ fork + execvpe
     /bin/bash -l                ssh -t user@host
     (local shell)               (remote, via the service user's keys)
```

Dependency direction, acyclic:

```
app.py → views.py → {auth, config, registry, terminal}
                  ↘ registry
terminal.py → config (types only)
auth.py, config.py, registry.py → stdlib (+ werkzeug.security in auth)
```

A module reaches another only through the other's PROVIDES list. `terminal.py`
never imports Flask or `views.py`; `auth.py` never imports Flask, so the same
predicate serves the HTTP gate and the WS re-check.

## 3. Data flow

### Login

```
POST /login
  → before_request: auth.client_in_networks(remote_addr)        403 if false
  → before_request: Host check                                   400 if false
  → view: auth.password_matches(hash, form["password"])          401 if false
  → view: set cookie {exp, pw}                                   303 → /
```

### Settings page

```
GET /settings
  → before_request: allowlist → cookie → Host                    302/403/400
  → view: same context as /, initial_view="settings"            200, page visible
  → page: fill five selects from localStorage; Save applies them, writes localStorage
  → no server call, no session change; the console stays in the document and inert
```

### Terminal

```
GET /ws/<id>
  → before_request: allowlist → endpoint exemption → cookie → Host/Origin → (WS) upgrade check + reserve
  → view: re-check allowlist/cookie/Origin, attach the reserved slot         1011 if the re-check fails
  → view: TerminalSession.start()  ──fork──▶ child: login_tty, execvpe   RUNNING
        supervisor thread: select(master) → output queue ──▶ sender thread ──▶ ws.send(binary)
        view thread:       ws.receive(1.0) → input queue ──▶ supervisor: write(master)
                           ws.receive → {"type":"resize"}   ──▶ supervisor: tcsetwinsize
  → child exits → EIO → waitpid → drain → SIGHUP fg pgrp + child pgrp → close master once
  → final frame flushed → close(<code>) → registry.release()
```

### Where the state lives

| State | Owner | Lifetime |
|---|---|---|
| Parsed config | `app.extensions["webterminal"].config` | process |
| Cookie signing key | Flask `SECRET_KEY` | process |
| Session table + lock | one `Registry` instance | process |
| `stopping` event | created in `create_app` | process |
| master fd, pid, queues | one `TerminalSession` | `start()` → `REAPED` |
| Cookie, per-tab terminal + buffer + socket | the browser page | one page load |
| Tab order, active tab, labels | the browser page | one page load |

The page fans out to N sockets; each socket then follows the single-session path
above. The server keeps no tab list, and no socket knows its tab index.

## 4. Cross-cutting mechanisms

| Mechanism | Where | Contract |
|---|---|---|
| Request gate | `before_request` in `app.py`, predicates in `auth.py` | `contracts/api.md` §1; runs once per socket, i.e. once per tab; the WS view re-runs it before forking |
| Capacity | `registry.reserve()` in the gate, before the upgrade and before any fork | process-wide, not per page. `contracts/api.md` §4 |
| Backpressure | bounded input queue (1 MiB), output queue watermarks (256/64 KiB), per session | `contracts/protocols.md` §5 |
| Idle detection | the view thread's 1 s `ws.receive` tick compares last client input and last PTY output | `contracts/protocols.md` §5 |
| Dead-peer detection | library ping at 25 s, plus a 20 s no-progress abort on `ws.send` | `architecture/modules/terminal.md` §Concurrency |
| Shutdown | chained SIGTERM handler sets `stopping`; every supervisor tears down in parallel; child `PDEATHSIG` as backstop | `architecture/modules/app.md` §Shutdown |
| Logging | one line per session start and end; never keystrokes, output, or the password | REQ-OPS-005 |

## 5. Deployment shape

One gunicorn worker process, `--worker-class gthread`, `--threads
server.threads`, `--graceful-timeout 15`, `--max-requests 0`, no `--preload`
(the modules create no threads or fds at import, so preload would work, but the
benefit is nil for one worker). Serves plain HTTP by default and TLS when
`certfile`/`keyfile` are set. Runs as the user who owns the SSH keys and wants
the local shell.

Thread budget: `1 main + threads pool + 3 × max_sessions`. Defaults
`threads = 16`, `max_sessions = 8` give 41 OS threads, with 8 pool threads free
for `/login`, `/static`, and `/api/capacity` while eight terminals run. The
relation `max_sessions + 8 <= threads` (V12) is what keeps those 8 free: with
`threads == max_sessions` the gate for the next socket never runs, gunicorn
queues the request in a full pool, and the page hangs in `Connecting…` with no
`503` to explain it — the worst failure mode in the project.

Shutdown worst case with N tabs is about 9 s, independent of N: every supervisor
tears down in parallel within its own 5 s budget, every view waits 6 s, every
sender joins in 2 s. That is why `--graceful-timeout 15` and
`TimeoutStopSec=20` bound it at any N the config allows.

## 6. What this design deliberately does not do

| Not done | Why |
|---|---|
| Async I/O (asyncio, uvicorn) | One user, eight shells. Threads make the PTY ownership rules explicit and avoid an event-loop reentrancy class of bug in the same process as `fork()` |
| One multiplexed socket for all tabs | It would move capacity after the upgrade, add a writer lock, and make one stalled tab block every other. `ADR-0005` |
| A second process for terminals | Adds IPC, a supervisor, and a failure domain, for no requirement |
| Session persistence, tab restore | `tmux -A` in the target argv is the answer, and it costs no code |
| `X-Forwarded-For` support | Without a proxy it is spoofable; with one it silently breaks the allowlist (`security/threat-model.md` RISK-0005) |
| Bundler for xterm.js | Two UMD files and a CSS file are vendored verbatim, with licences |
