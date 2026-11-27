# ADR-0001 — Flask 3 + flask-sock on gunicorn gthread

Status: accepted. Date: 2026-11-27.

## Decision

The server is Python 3.11 with Flask 3, flask-sock 0.7.0 (`simple-websocket`),
and gunicorn with the gthread worker class and `--threads N`. The browser gets
xterm.js 6.0.0 as two vendored UMD files.

## Why

- The surrounding projects are plain Python with `pyproject.toml`, `src/`, and
  `tests/`; a Flask app matches what the user already reads and debugs.
- `flask-sock` gives a blocking `ws.send`/`ws.receive` pair over the WSGI socket
  gunicorn already owns. That maps directly onto the PTY's blocking reads and
  makes the thread ownership rules expressible (ADR-0003).
- gthread is the documented deployment for flask-sock: one thread per open
  socket, and the worker heartbeat lives in the main loop, so a long-lived
  WebSocket does not get killed by the arbiter. The default `sync` worker
  stalls its heartbeat and is `SIGABRT`ed at `--timeout 30`
  (`docs/research/pty-web-terminal-facts.md` §2).
- No bundler or Node toolchain is needed. xterm.js ships a UMD bundle and a CSS
  file; both are copied verbatim with their licences.

## Alternatives rejected

| Alternative | Why not |
|---|---|
| FastAPI + uvicorn + asyncio | Asyncio adds an event-loop reentrancy class of bug to the same process that forks PTYs. The concurrency win is meaningless at eight tabs. It would also need `run_in_executor` for blocking PTY reads, which is the same thread-per-session model with more layers |
| `gevent` or `eventlet` | Monkey-patching the standard library under `fork()` and `termios` is a debugging hazard, and neither is needed for four sockets |
| ttyd / GoTTY / Wetty | Gives a terminal, but the client-IP allowlist, the single-password cookie session, the target switcher, and the cleartext UI are all still to build — the parts this project actually owns. A third-party daemon also adds a C or Node dependency to a Python project |
| Bare asyncio + `websockets` | Reimplements routing, cookies, and static files by hand, and has no gunicorn story |

## Consequences

- `simple_websocket` sends with `send()` and ignores the return count, and it
  has no per-send timeout. Mitigation is designed, not assumed: a no-progress
  watchdog plus `sock.shutdown()` (`architecture/modules/terminal.md`).
- `simple_websocket` has no reject-upgrade hook, so the gate is a Flask
  `before_request`. That ordering is inferred from Flask's dispatch, not
  documented by flask-sock, so the WS view re-checks before forking and a test
  asserts no `101` without a cookie (`testing/cases.md` T-0050).
- Thread count is a configuration value that must stay above
  `max_sessions + 8`. Validation enforces it (V12) because the failure mode — a
  server that accepts TCP and never answers — is a lockout.
- Pinned versions, not ranges, where behaviour is load-bearing: `flask-sock==0.7.0` and both xterm packages. Flask, Werkzeug, and gunicorn use ranges constrained by `uv.lock`, which is what actually ships.
