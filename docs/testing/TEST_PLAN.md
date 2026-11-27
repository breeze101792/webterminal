# Test plan

Owner after implementation: `tester`. This file is the design-time strategy;
it fixes what must be proven on the host and what can only be proven on the
deployed service.

## 1. Strategy

The risky parts are the ones a browser test cannot isolate: the gate ordering,
the PTY fd and thread lifecycle, and the frame contract. Those get host tests
with a real PTY and a raw WebSocket client. The deployed service gets only the
checks that need a real browser, a real `sshd`, or systemd.

| Layer | Tool | Proves | Cannot prove |
|---|---|---|---|
| Unit | `pytest`, no Flask | Validation rules, CIDR/Origin/cookie predicates, registry races, the control codec | Anything about a socket or a child |
| Module | `pytest` + real `fork` | PTY ownership, teardown, reaping, resize, byte integrity | HTTP behaviour, gunicorn interaction |
| Integration | `pytest` + gunicorn in a subprocess + a raw WS client (`websockets` or `simple-websocket`) | The gate under the real server, `101` suppression, capacity, close codes, stall and idle behaviour | Rendering, real browsers, ssh to a foreign host |
| Deployment | manual script + browser + systemd | Visual states, clipboard over HTTP, `vim` resize, ssh prompts and MOTD, restart without orphans | Rare races |

## 2. Harness

| Piece | Detail |
|---|---|
| Fake sender | `TerminalSession` is constructed directly, no Flask. The test thread plays the sender: `next_output` / `mark_progress` |
| Scripted child | `sh -c 'printf …; sleep …'` for deterministic output; `/bin/bash -i` for job-control cases; a child that traps `SIGWINCH` for resize |
| Gunicorn fixture | Starts `gunicorn -k gthread --workers 1 --threads 16 webterminal.app:build() --bind 127.0.0.1:<free port>` with a generated config (`max_sessions = 8`), waits for `/login` to answer, yields the base URL, `SIGTERM`s it on teardown |
| Raw WS client | Uses `websockets` in the test environment only (never a runtime dependency). It must be able to see the HTTP status of a refused upgrade, which a browser cannot |
| TLS fixture | `openssl req -x509` into `tmp_path`, then the same fixture with `certfile`/`keyfile`; the client uses `ssl=` with verification disabled |
| Fake clock | Injected into registry and session timers for the **unit** and **module** layers, so registry sweep and throttle tests do not sleep. There is no clock seam into the gunicorn subprocess, so the integration idle and stall tests (T-0057, T-0058) run in real time, using the 5 s floor of `send_stall_timeout_s` and a 2 s `idle_timeout_s` |
| Local ssh | For T-0033, `ssh -o BatchMode=no -t localhost` against the test host's own `sshd`; skipped with a registered `no_local_sshd` marker when absent. A skip is not coverage: REQ-TERM-005's ssh shape is then proven by T-0081 on the deployed service, and the trace records it |

Every integration test asserts `used == 0` after teardown (T-0059), so a leaked
slot surfaces as a cascade of failures rather than a mystery elsewhere.

## 3. Layout

```
tests/
├── conftest.py            fixtures: config factory, gunicorn server, free port, TLS pair
├── unit/
│   ├── test_bootstrap.py  T-0018
│   ├── test_config.py     T-0001 … T-0006
│   ├── test_auth.py       T-0010 … T-0017
│   ├── test_registry.py   T-0020 … T-0024
│   └── test_codec.py      the control frame parser
├── module/
│   └── test_terminal.py   T-0030 … T-0040, fake sender in the test
├── integration/
│   ├── test_gate.py       T-0050 … T-0055
│   ├── test_session.py    T-0056 … T-0059
│   ├── test_app.py        T-0060 … T-0068
│   └── test_tabs.py       T-0090 … T-0094
└── deploy/                scripts run by hand, not by pytest
    ├── check_browser.md   T-0070 … T-0075, T-0095 … T-0099, T-0034
    └── check_service.sh   T-0080 … T-0086
```

`./start.sh test` runs `unit`, `module`, and `integration`. The deployment
checks need a real host and are run once per release.

## 4. Entry criteria

| Layer | Needs |
|---|---|
| Unit | Nothing beyond the venv |
| Module | Linux, `/dev/pts`, Python 3.11+ |
| Integration | A free TCP port; gunicorn; no sshd requirement except T-0033 |
| Deployment | The service installed, one target configured, one remote host reachable |

## 5. Exit criteria

| # | Criterion |
|---|---|
| 1 | Every REQ in `testing/trace.md` has at least one passing test, or is marked `unverified` with a reason |
| 2 | Every T traces to a REQ |
| 3 | No test depends on a wall-clock sleep longer than 1 s, except the three named cases: T-0033 (local `ssh`, bounded at 5 s), T-0057 (stall abort, about 7 s at the 5 s floor), T-0058 (idle close, about 4 s) |
| 4 | The integration suite passes with both transports |
| 5 | The deployment checklist passes on the real host, including the restart-orphan check |
| 6 | The suite leaves no child process and no open fd: the harness asserts `pgrep -P $$` is empty after the run |

## 6. What is deliberately `unverified` at design time

| Item | Why | Will be settled by |
|---|---|---|
| `before_request` suppresses the `101` under gunicorn gthread | Inferred from Flask's dispatch order, not documented by flask-sock | T-0050, the first thing to run once the app exists |
| Firefox behaviour on a WS after a page-level auth challenge | Not applicable: this design uses a cookie, not Basic auth | — |
| tmux client killed, server survives | Needs a real tmux | T-0034 |
| Terminal rendering fidelity in the user's browser | Cannot be asserted from pytest | T-0085 |
