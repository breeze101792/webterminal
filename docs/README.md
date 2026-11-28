# Web terminal — design docs

A single-user web terminal: a Flask server on a Linux box opens a PTY per in-page
tab and attaches it to a local shell or to `ssh -t user@host`. One page holds
several shells at once. Access is limited to a client-IP allowlist plus one
password. LAN/VPN only.

Status: **design complete, not implemented.** Read in this order: scope →
requirements → contracts → architecture → tests. `ui/guidelines.md` is the
rulebook the implementer follows for anything visual.

## Index

| ID | Document | What it settles | Status |
|---|---|---|---|
| — | [requirements/scope.md](requirements/scope.md) | must / should / out of scope, the MVP line | final |
| — | [requirements/requirements.md](requirements/requirements.md) | REQ-* list, each testable | final |
| — | [requirements/flows.md](requirements/flows.md) | login, several shells, capacity, reconnect, target failure, idle, restart, settings page | final |
| — | [contracts/schemas.md](contracts/schemas.md) | `webterminal.toml`: every key, every validation rule | final |
| — | [contracts/api.md](contracts/api.md) | HTTP routes, cookie, capacity probe | final |
| — | [contracts/protocols.md](contracts/protocols.md) | WebSocket frames, sizing, close codes | final |
| — | [architecture/overview.md](architecture/overview.md) | components, dependency direction, data flow, modularization decision | final |
| MOD-0001 | [architecture/modules/config.md](architecture/modules/config.md) | parse + fail-closed validation | final |
| MOD-0002 | [architecture/modules/auth.md](architecture/modules/auth.md) | pure predicates: CIDR, Host/Origin, password, cookie | final |
| MOD-0003 | [architecture/modules/registry.md](architecture/modules/registry.md) | session table, capacity, leak sweep | final |
| MOD-0004 | [architecture/modules/terminal.md](architecture/modules/terminal.md) | PTY owner: fork, I/O, teardown, reap | final |
| MOD-0005 | [architecture/modules/views.md](architecture/modules/views.md) | routes and the three-thread glue | final |
| MOD-0006 | [architecture/modules/app.md](architecture/modules/app.md) | composition root, shutdown hook | final |
| — | [architecture/data-model.md](architecture/data-model.md) | Config, Target, Slot, session state, lifetimes | final |
| ADR-0001 | [decisions](architecture/decisions/ADR-0001-flask-sock-gthread.md) | Flask + flask-sock on gunicorn gthread, not asyncio or ttyd | final |
| ADR-0002 | [decisions](architecture/decisions/ADR-0002-target-id-indirection.md) | browser sends a target id, never argv | final |
| ADR-0003 | [decisions](architecture/decisions/ADR-0003-thread-per-session.md) | supervisor + sender + view threads per session | final |
| ADR-0004 | [decisions](architecture/decisions/ADR-0004-plain-http-default.md) | plain HTTP default, optional TLS, and what that costs | final |
| ADR-0005 | [decisions](architecture/decisions/ADR-0005-one-socket-per-tab.md) | one WebSocket per tab, no multiplexing; process-wide cap; hidden tabs | final |
| — | [security/threat-model.md](security/threat-model.md) | assets, attackers, RISK-* and what each control buys | final |
| — | [testing/TEST_PLAN.md](testing/TEST_PLAN.md) | host suite vs deployment checks, harness, layout | final |
| — | [testing/cases.md](testing/cases.md) | T-* cases | final |
| — | [testing/trace.md](testing/trace.md) | REQ → module → T matrix | final |
| — | [operations/build.md](operations/build.md) | venv, pins, `start.sh` targets | final |
| — | [operations/deploy.md](operations/deploy.md) | gunicorn flags, systemd unit, cert, first run | final |
| — | [operations/repos.md](operations/repos.md) | dependencies, licenses, vendored files | final |
| — | [ui/README.md](ui/README.md) | screens, states, and the page map of the specification site | final |
| — | [ui/guidelines.md](ui/guidelines.md) | tokens, contrast, components, a11y, do/don't | final |
| — | [ui/login.md](ui/login.md) | login screen spec | final |
| — | [ui/console.md](ui/console.md) | console screen spec | final |
| — | [ui/mockup/index.html](ui/mockup/index.html) | one self-contained demo file: twelve frames, every screen at 1280 × 800 and one at 900 × 800, no scripts, no network | final |
| — | [research/pty-web-terminal-facts.md](research/pty-web-terminal-facts.md) | cited facts: flask-sock, WS auth, xterm.js 6, PTY/ssh, resize | reference |

Not created: `requirements/features/` (three screens, one feature file would
duplicate `requirements.md`), `reference/` (no code yet), `hardware/` (no board).

## Decisions settled with the user

| Question | Answer |
|---|---|
| What the whitelist controls | Client source IPs |
| What the terminal attaches to | Local shell plus `ssh` targets |
| Where it is reachable from | LAN or VPN only |
| Transport | Plain HTTP by default; TLS when cert and key are configured |
| Shells per page | Several, one per in-page tab, capped by `max_sessions` |

## Reading order for the implementer

1. `ui/guidelines.md`, then `ui/login.md` and `ui/console.md` — the visual contract.
2. `contracts/schemas.md` — build `config.py` against its validation table first.
3. `contracts/protocols.md` — the browser/server byte contract.
4. `architecture/overview.md`, then MOD-0004 `terminal.md` — the hard part.
5. `testing/trace.md` — every REQ names its test.
