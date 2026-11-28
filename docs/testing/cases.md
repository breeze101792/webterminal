# Test cases

Method follows `TEST_PLAN.md` §1. "Where" is `host` (pytest) or `deploy`
(the checklist run once per release). Expected results are quoted strings where
the contract fixes the text.

## Config — `unit/test_config.py`

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0001 | REQ-OPS-002 | Parameterised: one mutated config per rule V1–V16 | Each raises `ConfigError` naming that rule's code; the unmutated file loads | host |
| T-0002 | REQ-AUTH-006 | Two broken keys at once | Both appear in one message, not the first only | host |
| T-0003 | REQ-AUTH-006 | Break `password_hash` and `secret_key`; inspect `str(exc)` | Neither the hash nor the key appears in the message | host |
| T-0004 | REQ-OPS-002 | `threads=12, max_sessions=5` then `=4` | First raises `ERR-CFG-0009`; second loads (V12 is `max_sessions + 8 <= threads`) | host |
| T-0005 | REQ-OPS-001 | Load with and without `certfile`/`keyfile` | `cookie_secure` is `True` then `False`; a lone `certfile` raises `ERR-CFG-0010` | host |
| T-0006 | REQ-AUTH-006 | A 1.1 MiB config file | `ERR-CFG-0001`, not a memory spike | host |

## Auth predicates — `unit/test_auth.py`

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0010 | REQ-AUTH-001 | `192.168.1.5` in `192.168.1.0/24`; outside; `2001:db8::1` in `2001:db8::/32`; `::ffff:192.168.1.5`; `None`; `""`; `"example.com"`; empty tuple | `True, False, True, True, False, False, False, False` | host |
| T-0011 | REQ-AUTH-004 | `192.168.1.20:8080` in set; `192.168.1.21:8080`; uppercase input; absent | `True, False, True, False` | host |
| T-0012 | REQ-AUTH-004 | Origin `http://h:8080` with `secure=False`; same with `secure=True`; `https://h:8080` with `secure=True`; foreign host; absent with `required=True` and `False` | `True, False, True, False, False, True` | host |
| T-0013 | REQ-AUTH-002 | Correct password; wrong; empty; hash from a different password; malformed hash string | `True, False, False, False, False` and no exception | host |
| T-0014 | REQ-AUTH-003 | Valid payload; `exp` in the past; `exp` as a string; `pw` altered; `pw` missing | `True` then four `False` | host |
| T-0015 | REQ-AUTH-003 | Payload built with hash A, validated with hash B | `False` | host |
| T-0016 | REQ-AUTH-007 | 5 failures, then a 6th within the window; advance the clock past 60 s; a success in the middle | `retry_after == 0` five times, then `> 0` and `<= 60`; `0` after the window; a success clears the counter | host |
| T-0018 | REQ-OPS-006 | `bootstrap --password-stdin` from the example, then load the result | The file is mode 600 and loads; the hash verifies and rejects a wrong password; every `allowed_hosts` entry ends in the port; the template's `10.31.0.0/16` survives in `allowed_networks`; every target `argv[0]` is absolute and executable with `cwd` at home; a second run without `--force` changes nothing; no terminal exits 1 and writes nothing | host |
| T-0017 | REQ-AUTH-007 | 5000 distinct client keys in one window | Table stays at `max_entries`; no exception; time bounded | host |

## Registry — `unit/test_registry.py`

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0020 | REQ-TERM-006 | N threads call `reserve()` with `max=4`, then with `max=8` | Exactly `max` succeed per round, the rest raise `CapacityReached`; `len(snapshot()) == max` | host |
| T-0021 | REQ-TERM-006 | `release` twice from two threads | No exception; the slot is gone once | host |
| T-0022 | REQ-TERM-006 | Reserve, do not attach, advance the fake clock 31 s, `reserve()` again | The stale slot is swept with a WARNING; the new reserve succeeds | host |
| T-0023 | REQ-TERM-006 | `reserve()` returns while a fake `start` blocks forever | `reserve` returns immediately (no lock held across the fork path) | host |
| T-0024 | REQ-TERM-006 | `full()` before and after `release` | `True` then `False` | host |

## Terminal — `module/test_terminal.py`

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0030 | REQ-TERM-005 | Wrap `os.close`/`ioctl`/`fork` and record caller thread | All fd calls come from one thread; `close` on the master happens once | host |
| T-0031 | REQ-TERM-005 | Child `sh -c 'exit 0'`; read until EOF | Read raises `EIO`, is treated as EOF, `waitpid` reaps, `exit_status == 0`, `done` | host |
| T-0032 | REQ-TERM-005, REQ-TERM-002 | `/bin/bash -i`, feed `sleep 120\n`, record the `sleep` pid, `request_stop("peer")`; separately start a child that prints `$TERM` and exits | The `sleep` process is gone within 2 s; no zombie bash; `TERM` is `xterm-256color`, and the target's own `env.TERM` wins when set | host |
| T-0033 | REQ-TERM-005 | `ssh -t localhost`, then `request_stop` | No `ssh` process remains; the remote session is gone. Falls back to T-0081 if the host has no sshd (`no_local_sshd` marker, not a silent pass) | host |
| T-0034 | REQ-TERM-005 | `tmux new -A -s t`, detach, `request_stop` | The client is gone; the tmux server and its jobs survive | deploy |
| T-0035 | REQ-TERM-003 | Child traps `SIGWINCH` and prints `tcgetwinsize`; `resize(40, 120)` | The child reports `40×120` within one supervisor tick; measured 202–224 ms, asserted ≤ 500 ms | host |
| T-0036 | REQ-TERM-004 | Child writes a 4-byte emoji as two writes with a pause; collect output | Concatenated bytes are identical to the input; no replacement characters | host |
| T-0037 | REQ-TERM-004 | `cat` child, feed 1 MiB, read back | Exactly 1 048 576 bytes returned, in order | host |
| T-0038 | REQ-TERM-004 | Feed 1 MiB + 1 byte without the child reading | `request_stop("overflow")`; `close_reason == "overflow"` | host |
| T-0039 | REQ-TERM-008 | Child floods output; consumer reads slowly | `output_pending` settles at the high-water mark; no bytes missing from the stream | host |
| T-0040 | REQ-TERM-005 | Count `waitpid` calls through teardown | `waitpid` is called for the session's pid only; after `ECHILD`, no repeat call | host |

## Gate and sessions — `integration/`

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0050 | REQ-AUTH-002, REQ-AUTH-005 | Raw WS upgrade with no cookie, under gunicorn gthread | HTTP `401`; no `Upgrade` header; no `101`; no child forked | host |
| T-0051 | REQ-AUTH-001, REQ-AUTH-004 | Four requests, each failing exactly one of allowlist, cookie, Host, Origin | `403, 401, 400, 400` in that order; each later check is not reached | host |
| T-0052 | REQ-AUTH-001 | Off-list `GET /login`, `GET /static/app.css`, `GET /api/capacity`, `GET /settings`, `GET /ws/x` | `403` for all five | host |
| T-0053 | REQ-TERM-001 | WS to `/ws/nope` with a valid cookie | `404`; no child; `used == 0` | host |
| T-0054 | REQ-TERM-006 | `max_sessions=1`, one open socket, request a second | `503`, `Retry-After: 5`, body `max sessions reached` | host |
| T-0055 | REQ-TERM-006 | A valid WS request at `max=1` with one session open: count forks; then close the session and retry | `503`, fork count unchanged; after the close, the same request upgrades and forks once; `used` returns to 0 | host |
| T-0056 | REQ-UI-002, REQ-TERM-007 | Scripted children: exit 0, exit 3, exec failure, idle, overflow | Close codes `1000`, `4001`, `4001`, `4000`, `4003`; the page maps `1000` and `4001` to the target-exit copy, `4000` to idle, the rest to lost | host |
| T-0057 | REQ-TERM-008 | A client that completes the upgrade and never reads; server floods output; fake clock advances 20 s | The view returns, the session tears down, the pool thread is free, `used == 0` | host |
| T-0058 | REQ-TERM-007 | `idle_timeout_s=2`: (a) silence, (b) `tail -f` output, (c) keystroke each second | (a) closes `4000` after ~2 s, (b) and (c) stay open | host |
| T-0059 | REQ-TERM-006 | After every test above, query `/api/capacity` | `used == 0` | host |

## App wiring — `integration/test_app.py`

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0060 | REQ-AUTH-001, REQ-AUTH-004 | Four **WebSocket upgrade** requests, each failing only one gate step | `403, 401, 400, 400`; a valid upgrade is `101` | host |
| T-0061 | REQ-AUTH-001, REQ-AUTH-004, REQ-TERM-006 | Endpoint × check matrix: 5 routes (`/`, `/login`, `/api/capacity`, `/settings`, `/ws/<id>`) × 5 checks (allowlist, cookie, Host, Origin, capacity) | Every cell returns its refusal; the cookie exemption covers only `login` and `static`; capacity applies only to the WS route; `/settings` behaves exactly like `/` on every check | host |
| T-0062 | REQ-AUTH-001 | Register a dummy route at `/tmp-test`; request it with no cookie | `302` to `/login` (authenticated by default), `403` off-list | host |
| T-0063 | REQ-OPS-001 | Inspect `Set-Cookie` after a login over HTTP and over TLS | `HttpOnly; SameSite=Strict; Path=/` in both; `Secure` only under TLS; name `wt_session` | host |
| T-0064 | REQ-AUTH-003 | Two authenticated requests 1 s apart; decode the cookie | `exp` unchanged (no sliding refresh) | host |
| T-0065 | REQ-OPS-004 | Open a terminal, `SIGTERM` gunicorn, time the exit | Exit within 15 s; the child is gone; the socket closed `1001` or `1006` | host |
| T-0066 | REQ-OPS-002 | Inspect the gunicorn command `start.sh` builds | `--workers 1`, `--worker-class gthread`, `--threads` equal to `server.threads` | host |
| T-0067 | REQ-OPS-002 | `import webterminal` in a fresh interpreter, check threads and fds | `threading.active_count() == 1`; fd count unchanged | host |
| T-0068 | REQ-AUTH-007, REQ-AUTH-002 | Six `POST /login` with a wrong password from the same peer, timing each; then inspect `Retry-After`; then one from another allowlisted peer | Each of the first five takes **at least** 300 ms; the sixth is `429` with `Retry-After` ≤ 60; the other peer still gets `401`, not `429` | host |
| T-0069 | REQ-UI-004 | `GET /` and `GET /settings` with a valid cookie; inspect the HTML | Both `200`; `/settings` has `#wt-settings-page` without `hidden` and `#wt-app` with `inert`; `/` has the page `hidden` and `#wt-app` without `inert`; neither contains `wt-settings-dialog` | host |

## Interface — `deploy/check_browser.md`

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0070 | REQ-UI-001 | Open `/login` over HTTP; submit empty, wrong, then correct | Cleartext note present; error copy per `ui/login.md`; Show toggles; success lands on `/` | deploy |
| T-0071 | REQ-UI-002 | Walk the console states with two tabs open: connect, background one, end one, fail one, add a tab, close a tab | Header and end-bar copy match `ui/console.md` §3, §5, §6.5 and §13; state and buffer are per tab; the other tab never changes; no state is colour-only | deploy |
| T-0072 | REQ-UI-003 | Over plain HTTP: select text, Copy; paste via the dialog; paste via Ctrl+V | Copy succeeds or shows the manual fallback toast; both paste paths deliver text to the shell | deploy |
| T-0073 | REQ-UI-002, REQ-TAB-006 | At 1280×800 and 900×800, `prefers-reduced-motion: reduce`, keyboard only, four tabs | No horizontal page scroll; the strip scrolls, the page does not; focus ring visible; arrows/Home/End move between tabs; `Ctrl+Shift+Space` goes terminal ⇄ active tab; no cursor blink or spinner | deploy |
| T-0074 | REQ-TERM-006 | A second browser window holds the only free slot; a tab is opened in the first window | `Session limit reached` panel in the new tab over an empty terminal; `Try again` after the other window closes its tab connects | deploy |
| T-0075 | REQ-UI-002 | Press Reconnect after a lost connection | Panel says a new shell starts; buffer clears; a new pid appears in the log | deploy |
| T-0100 | REQ-UI-004 | From a live console with a running `sleep`, open Settings, change font size, Save; reopen and press Back; then browser Back/Forward; then reload `/settings` | No reload and no resize frame on open or close; the shell keeps running; Save applies to open tabs, refits the active tab, persists across reload, and shows the toast; Back changes nothing and focus returns to `Settings`; the console takes no focus while the page is open; no-JS `/settings` still shows the form and its Back link | deploy |

## Service — `deploy/check_service.sh`

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0080 | REQ-OPS-001 | Run both configs; log in; inspect the transport line and the cookie | `transport=plain` / `transport=tls`; `Secure` only on TLS; badge only on HTTP | deploy |
| T-0081 | REQ-OPS-004 | Open two terminals, `systemctl restart`, then check for orphans | Both sockets close; `pgrep -u <user> ssh` shows no leftover; the service answers again | deploy |
| T-0082 | REQ-OPS-003 | Open DevTools Network with the cache disabled; reload the console | All requests are same-origin `/static/...`; zero third-party requests | deploy |
| T-0083 | REQ-OPS-002 | Open 4 terminals, then load `/login` in a 5th tab | Login page served within 1 s; `/api/capacity` answers `full: true` | deploy |
| T-0084 | REQ-TERM-002 | Connect the `ssh` target to a host requiring a passphrase or password prompt | The prompt appears in the browser; typing answers it; the MOTD appears | deploy |
| T-0085 | REQ-TERM-003 | Open `vim`, `:e` a wide file, resize the window through the 900 px breakpoint | `vim` redraws to the new size; no stray characters; `tmux` status bar reflows | deploy |
| T-0086 | REQ-OPS-005 | Type a distinctive string, run a command, inspect `journalctl -u webterminal` | Start and end lines with sid/target/pid/peer/reason; the typed string does not appear | deploy |

## Multi-tab — host (`integration/`)

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0090 | REQ-TAB-001, REQ-TAB-002, REQ-TERM-006 | Open 8 sockets from one client with 8 target ids; then a 9th | 8 upgrades `101`, 8 distinct pids, `used == 8`; the 9th gets `503` and no fork | host |
| T-0091 | REQ-TAB-002, REQ-TERM-006 | Close one of the 8; immediately open another | The slot is released within 5 s (tens of ms for an idle shell); the next upgrade is `101`; `used` never exceeds 8 | host |
| T-0092 | REQ-TAB-001 | Two sessions; kill one child directly; keep streaming to the other | One close `1000`/`4001`, the other keeps sending output and stays open; `used == 1` | host |
| T-0093 | REQ-TAB-001, REQ-TERM-008 | Two sessions; one client stops reading; flood its target | Only that session aborts at 20 s; the other keeps receiving; `used == 1`; the thread count returns to baseline | host |
| T-0094 | REQ-TAB-003 | Open 4 sockets, then close all 4 within 50 ms | All four tear down within 6 s; no child, zombie, or leaked fd remains; `used == 0` | host |

## Multi-tab — deployment (`deploy/check_browser.md`)

| # | Requirement | Method | Expected | Where |
|---|---|---|---|---|
| T-0095 | REQ-TAB-004 | Leave a `yes` or `tail -f` tab hidden for 10 min while working in another | Its buffer contains every line, in order; no resize is sent while hidden; activating it shows the output | deploy |
| T-0096 | REQ-TAB-004 | Resize the window while a tab is hidden, then activate it | One `resize` frame on activation, only because the size changed; `vim` in that tab redraws once at the new size; no double resize | deploy |
| T-0097 | REQ-TAB-003, REQ-TAB-006 | Close the active tab of five; close the browser tab with four open; reload with four open | The neighbour activates, the other tabs keep running; browser close and reload leave no `ssh` and no child; `used == 0` | deploy |
| T-0098 | REQ-TAB-005 | Run `printf '\e]2;vim README.md\a'`; then a title with `\u202e`, tabs, and 300 characters | The label becomes `vim README.md`; the hostile title loses its control characters, does not widen the tab, and its full cleaned text is the tooltip and accessible name | deploy |
| T-0099 | REQ-TAB-002, REQ-UI-002 | Fill the cap in one page; hover and activate `New tab`; close a tab; try again | The control stays focusable, states the reason on focus and activation, opens nothing; after the close it opens a tab | deploy |
