# Traceability

Two questions: does every REQ have a proving test, and does every test trace to
a REQ? Both tables are generated from `requirements/requirements.md` and
`testing/cases.md`; keep them in sync when either changes.

## REQ → module → tests

| REQ | Module(s) | Tests | Status |
|---|---|---|---|
| REQ-AUTH-001 client allowlist | MOD-0002, MOD-0006 | T-0010, T-0051, T-0052, T-0061, T-0062 | covered |
| REQ-AUTH-002 password login | MOD-0002, MOD-0005, MOD-0006 | T-0013, T-0050, T-0063, T-0070 | covered |
| REQ-AUTH-003 session validity | MOD-0002, MOD-0006 | T-0014, T-0015, T-0064 | covered |
| REQ-AUTH-004 Host and Origin | MOD-0002, MOD-0006 | T-0011, T-0012, T-0051, T-0060, T-0061 | covered |
| REQ-AUTH-005 WS re-check before fork | MOD-0005 | T-0050, T-0051 | pre-upgrade path covered; the `1011` close path is **unverified** — defensive duplicate, by inspection |
| REQ-AUTH-006 fail-closed startup | MOD-0001 | T-0001, T-0002, T-0003, T-0006 | covered |
| REQ-AUTH-007 login throttle | MOD-0002, MOD-0005 | T-0016, T-0017, T-0068, T-0070 | covered |
| REQ-TERM-001 target id indirection | MOD-0001, MOD-0002, MOD-0005 | T-0053 | covered |
| REQ-TERM-002 bash and ssh targets | MOD-0004 | T-0032, T-0033, T-0084 | covered (`TERM` by T-0032; ssh prompts by T-0084, deploy-only) |
| REQ-TERM-003 resize | MOD-0004 | T-0035, T-0085 | covered (T-0085 deploy-only) |
| REQ-TERM-004 byte integrity | MOD-0004, MOD-0005 | T-0036, T-0037, T-0038 | covered |
| REQ-TERM-005 teardown | MOD-0003, MOD-0004, MOD-0005 | T-0030, T-0031, T-0032, T-0033, T-0034, T-0040, T-0059, T-0081 | covered |
| REQ-TERM-006 concurrency cap | MOD-0003, MOD-0005 | T-0020, T-0021, T-0022, T-0023, T-0024, T-0054, T-0055, T-0059, T-0074 | covered |
| REQ-TERM-007 idle timeout | MOD-0004, MOD-0005 | T-0056, T-0058 | covered |
| REQ-TERM-008 backpressure | MOD-0004, MOD-0005 | T-0039, T-0057 | covered |
| REQ-UI-001 login screen | static page | T-0070, T-0073 | covered (deploy-only) |
| REQ-UI-002 console screen | static page | T-0056, T-0071, T-0073, T-0075 | covered (deploy-only) |
| REQ-UI-003 clipboard over HTTP | static page | T-0072 | covered (deploy-only) |
| REQ-UI-004 settings page | MOD-0005, MOD-0006, static page | T-0069, T-0100 | covered (render on host; interaction deploy-only) |
| REQ-OPS-001 transport selection | MOD-0001, MOD-0006, start.sh | T-0005, T-0063, T-0080 | covered |
| REQ-OPS-002 one process, sized pool | MOD-0001, start.sh | T-0004, T-0066, T-0067, T-0083 | covered |
| REQ-OPS-003 offline assets | static page, repo | T-0082 | covered (deploy-only) |
| REQ-OPS-004 survives restart | MOD-0006, systemd unit | T-0065, T-0081 | covered |
| REQ-OPS-005 log accounting | MOD-0005, MOD-0006 | T-0086 | covered (deploy-only) |
| REQ-OPS-006 first run | MOD-0001, `__main__`, `start.sh` | T-0018 | covered |
| REQ-TAB-001 several shells in one page | static page, MOD-0005 | T-0090, T-0092, T-0093 | covered |
| REQ-TAB-002 the tab cap | static page, MOD-0003 | T-0090, T-0091, T-0099 | covered |
| REQ-TAB-003 close scope | static page | T-0094, T-0097 | covered (T-0097 deploy-only) |
| REQ-TAB-004 hidden tabs | static page | T-0095, T-0096 | covered (deploy-only) |
| REQ-TAB-005 tab label | static page | T-0098 | covered (deploy-only) |
| REQ-TAB-006 focus and order | static page | T-0073, T-0097 | covered (deploy-only) |

## T → REQ

| Test | REQ |
|---|---|
| T-0001 … T-0003, T-0006 | REQ-AUTH-006 |
| T-0004 | REQ-OPS-002 |
| T-0005 | REQ-OPS-001 |
| T-0010 | REQ-AUTH-001 |
| T-0011, T-0012 | REQ-AUTH-004 |
| T-0013 | REQ-AUTH-002 |
| T-0014, T-0015 | REQ-AUTH-003 |
| T-0016, T-0017 | REQ-AUTH-007 |
| T-0020 … T-0024 | REQ-TERM-006 |
| T-0030 … T-0034, T-0040 | REQ-TERM-005 |
| T-0035 | REQ-TERM-003 |
| T-0036, T-0037, T-0038 | REQ-TERM-004 |
| T-0039 | REQ-TERM-008 |
| T-0050 | REQ-AUTH-002, REQ-AUTH-005 |
| T-0051 | REQ-AUTH-001, REQ-AUTH-004, REQ-AUTH-005 |
| T-0052 | REQ-AUTH-001 |
| T-0053 | REQ-TERM-001 |
| T-0054, T-0055 | REQ-TERM-006 |
| T-0056 | REQ-TERM-007, REQ-UI-002 |
| T-0057 | REQ-TERM-008 |
| T-0058 | REQ-TERM-007 |
| T-0059 | REQ-TERM-005, REQ-TERM-006 |
| T-0060, T-0061 | REQ-AUTH-001, REQ-AUTH-004 |
| T-0062 | REQ-AUTH-001 |
| T-0063 | REQ-OPS-001, REQ-AUTH-002 |
| T-0064 | REQ-AUTH-003 |
| T-0065 | REQ-OPS-004 |
| T-0066, T-0067 | REQ-OPS-002 |
| T-0068 | REQ-AUTH-007 |
| T-0069 | REQ-UI-004 |
| T-0070 | REQ-UI-001 |
| T-0071, T-0073, T-0075 | REQ-UI-002 |
| T-0073 | REQ-TAB-006 |
| T-0072 | REQ-UI-003 |
| T-0074 | REQ-TERM-006 |
| T-0080 | REQ-OPS-001 |
| T-0081 | REQ-OPS-004, REQ-TERM-005 |
| T-0082 | REQ-OPS-003 |
| T-0083 | REQ-OPS-002 |
| T-0084 | REQ-TERM-002 |
| T-0085 | REQ-TERM-003 |
| T-0086 | REQ-OPS-005 |
| T-0018 | REQ-OPS-006 |
| T-0090 | REQ-TAB-001, REQ-TAB-002, REQ-TERM-006 |
| T-0091 | REQ-TAB-002, REQ-TERM-006 |
| T-0092 | REQ-TAB-001 |
| T-0093 | REQ-TAB-001, REQ-TERM-008 |
| T-0094 | REQ-TAB-003 |
| T-0095 | REQ-TAB-004 |
| T-0096 | REQ-TAB-004, REQ-TERM-003 |
| T-0097 | REQ-TAB-003, REQ-TAB-006 |
| T-0098 | REQ-TAB-005 |
| T-0099 | REQ-TAB-002, REQ-UI-002 |
| T-0100 | REQ-UI-004 |

## Coverage summary

| Measure | Value |
|---|---|
| Requirements | 31 |
| Covered by at least one host test | 23 requirements, 127 tests |
| Covered only by a deployment check | 8 (REQ-UI-001, REQ-UI-002, REQ-UI-003, REQ-OPS-003, REQ-OPS-005, REQ-TAB-004, REQ-TAB-005, REQ-TAB-006) |
| Unverified | 1 clause: REQ-AUTH-005's `1011` close on a failed re-check (defensive duplicate of the gate, by inspection) |
| Host tests | 127 implemented, all green (1 skipped: T-0033, no local sshd) |
| Deployment checks | 19 checklist ids in `tests/deploy/`, run per release |
| Conditional | T-0033 skips when the host has no local `sshd`; REQ-TERM-005's ssh shape then rests on T-0081 (deploy). T-0034 (tmux detach) is a checklist line, not a test |

The five UI requirements cannot be fully asserted from pytest without a browser
automation dependency the project does not want. REQ-UI-004's rendered page is
asserted on the host (T-0069); the interactive behaviour of all five is proven by
the checklist in `cases.md` §Interface, run once per release.

## Module → clause verification index

| Module | Verification table |
|---|---|
| MOD-0001 `config.md` | §VERIFICATION |
| MOD-0002 `auth.md` | §VERIFICATION |
| MOD-0003 `registry.md` | §VERIFICATION |
| MOD-0004 `terminal.md` | §VERIFICATION |
| MOD-0005 `views.md` | §VERIFICATION |
| MOD-0006 `app.md` | §VERIFICATION |
