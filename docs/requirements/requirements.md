# Requirements

Every requirement is individually testable. A requirement that cannot be
falsified by a test does not belong here. Test IDs are in
[../testing/cases.md](../testing/cases.md); the mapping is in
[../testing/trace.md](../testing/trace.md).

## Access control
### REQ-AUTH-001 — Client-IP allowlist

Every HTTP request and every WebSocket upgrade is allowed only when the
connection's peer address is inside one of the CIDRs in `[allow].clients`.
An address outside the list receives `403` and touches no secret, no session,
and no config beyond the allowlist itself.

- Empty or absent list: refuse to start (REQ-AUTH-006), never "allow all".
- IPv4-mapped IPv6 peers (`::ffff:a.b.c.d`) are compared as IPv4.
- `X-Forwarded-For` is never read.

### REQ-AUTH-002 — Password login

A correct password against `[auth].password_hash` creates a signed session
cookie and redirects to `/`. A wrong password returns `401` with the login
error state and takes at least 300 ms. The cookie carries `HttpOnly`,
`SameSite=Strict`, `Path=/`, a name other than `session`, and `Secure` if and
only if the **configured transport** is TLS (`server.certfile` set) — never
derived from a request header.

### REQ-AUTH-003 — Session validity

A cookie is accepted only while `now < issued + session_hours` and only while
the current `password_hash` matches the one the cookie was issued under.
Changing the password invalidates every outstanding cookie.

### REQ-AUTH-004 — Host and Origin

`POST /login`, `GET /`, `GET /settings`, `GET /api/capacity`, and `GET /ws/<id>`
require `Host` to be in `[server].allowed_hosts`. WebSocket upgrades additionally
require a present `Origin` whose scheme is `https` when the transport is TLS
and `http` when it is plain, and whose host:port is in `allowed_hosts`.

### REQ-AUTH-005 — Websocket gate re-check

The WebSocket view re-runs the allowlist, cookie, and Origin checks after route
dispatch and before any fork. A failure there closes the socket with `1011`
and spawns no target. This is a defensive duplicate of the `before_request`
checks, which is where every refusal the client can interpret is produced.

### REQ-AUTH-006 — Fail-closed startupStartup aborts with a message naming every problem when any of these holds:
`secret_key` missing, shorter than 32 bytes, or equal to the example value;
`[allow].clients` empty or unparsable; `allowed_hosts` empty; `password_hash`
not a well-formed Werkzeug hash; `certfile` set without `keyfile` or the
reverse; `max_sessions` less than 1 or greater than `threads - 8`; the config
file is writable by group or other.

### REQ-AUTH-007 — Login throttle

After 5 failed password attempts from one client within 60 s, further attempts
from that client are refused with `429` and `Retry-After` set to the remaining
seconds of the window, before the password is checked. A successful login
clears the client's counter. The window is fixed at 60 s, so the longest
self-inflicted lockout is 60 s. The client key is the peer address mapped to
IPv4 first, and reduced to its /64 prefix only when it is a native IPv6
address, so rotating the address does not reset the count. The table is bounded
and self-pruning.

## Terminal

### REQ-TERM-001 — Target id indirection

The client supplies only a target id that exists in config. `argv`, `cwd`, and
`env` come from the file and are never derived from a request header, query,
path, or frame. An unknown id receives `404` and spawns nothing.

### REQ-TERM-002 — Local shell and ssh targets

For a target whose argv is `["/bin/bash"]` and for one whose argv is
`["/usr/bin/ssh", "-t", "user@host"]`, the child gets the PTY as its controlling
terminal. `ssh` password prompts, host-key prompts, and the remote MOTD
appear in the browser; `TERM` is `xterm-256color` unless the target overrides
it.

### REQ-TERM-003 — Resize

A resize control frame sets the PTY window size to the browser's cols and
rows. The foreground job receives `SIGWINCH` and redraws. Values are accepted
only as integers with `1 <= n <= 65535`; anything else is ignored and logged.

### REQ-TERM-004 — Byte integrity

Terminal data travels as binary frames in both directions. The server never
decodes terminal data. A 4-byte UTF-8 character split across two `os.read`
calls renders as one character. A 1 MiB paste arrives complete, and typed input
is never dropped because the shell is not producing output.

### REQ-TERM-005 — Teardown

When the socket closes, the user disconnects, the idle timeout fires, or the
server shuts down, the foreground process group and the child's session are
signalled, the child is reaped, and the master fd is closed exactly once.
After teardown no `ssh` process, zombie, or open fd belonging to that session
remains. Verified for both target shapes.

### REQ-TERM-006 — Concurrency cap

At most `max_sessions` terminals run at once, **process-wide** — across every
page and every browser window, not per page. Capacity is reserved in the
`before_request` gate for the WebSocket endpoint, **before** the upgrade, so a
full server refuses the next connection with `503` and `Retry-After: 5` and
never sends `101`. There is no after-upgrade capacity path, and therefore no
capacity race. A tab whose session has ended holds no slot. At `max_sessions`
open terminals, `/login`, `/static`, and `/api/capacity` still serve within 1 s,
and the probe reports `full: true`.

### REQ-TERM-007 — Idle timeout

When `idle_timeout_s > 0`, a session with no client input and no PTY output
for that many seconds is closed with code `4000` after teardown. Output alone
keeps it alive; a quiet build with keystrokes does too.

### REQ-TERM-008 — Backpressure without corruption

If the browser stops reading, the session is aborted after
`send_stall_timeout_s` (default 20 s) instead of blocking a server thread
indefinitely. Output the client has not read is never silently dropped while
the session is alive; the server stops reading the PTY instead.

## Tabs

### REQ-TAB-001 — Several shells in one page

The page runs zero or more sessions at once, one in-page tab per session, one
WebSocket and one PTY per tab. A tab's target is chosen when it is created and
does not change. `New tab` asks for a target and appends the new tab at the
right end.

### REQ-TAB-002 — The tab cap

`New tab` is unavailable while the live-session count equals `max_sessions`, and
states the reason on focus and on activation. The control stays focusable; the
number is never printed. The check is a hint: the socket remains the authority, a
refused open shows `Session limit reached` in that tab, and activation always
re-probes.

### REQ-TAB-003 — Close scope

Closing an in-page tab ends only that session and removes only that tab. Closing
the browser tab, or reloading the page, ends every session on the page. Closing
the last tab leaves an empty state with focus on `New tab`.

### REQ-TAB-004 — Hidden tabs

A hidden tab keeps its socket, its buffer, and its state. It is not fitted and
receives no resize while hidden. On activation it is fitted once and a resize is
sent only if its columns or rows changed. Output that arrives while hidden is
buffered, never dropped.

### REQ-TAB-005 — Tab label

A tab's label is its latest non-empty OSC 0/2 title, else the target's label.
Control characters and bidirectional overrides are stripped, the label is
truncated visually, and the untruncated text is the tooltip and the accessible
name. The label is inserted as text, never HTML, and is not user-editable.

### REQ-TAB-006 — Focus and order

Tabs are append-only; no reordering exists. Closing the active tab activates the
tab to its right, else the one to its left, else the empty state. A session that
ends in a background tab moves no focus and does not change the active tab.

## Interface

### REQ-UI-001 — Login screen

The login screen matches `docs/ui/login.md`: password field, Show toggle,
cleartext note when served over HTTP, and the two error states with the exact
copy given there.

### REQ-UI-002 — Console screen

The console matches `docs/ui/console.md`: a tab strip with a `New tab` control
and one tab per shell, the cleartext badge, Paste and Copy acting on the active
tab, the terminal filling the remaining viewport, and the specified per-tab
states for connecting, connected, reconnecting, closed, and failed. Each tab maps
its own close code: `1000` and `4001` produce the target-exit copy, `4000` the
idle copy, and anything else the lost-connection copy. Reconnect is manual and
its copy never claims to resume.

### REQ-UI-003 — Clipboard over plain HTTP

Copy and Paste work when the page is served over plain HTTP: copy falls back
to a temporary textarea and `execCommand`, paste offers the dialog that calls
`term.paste`. Neither path requires `navigator.clipboard`. Both act on the active
tab and are disabled unless it is connected.

### REQ-UI-004 — Settings page

`GET /settings` requires the same cookie as the console and returns the same
document with the Settings page visible, so the URL can be reloaded, bookmarked,
or opened in a new window. From the console, `Settings` opens the page in place:
the URL changes to `/settings`, the document does not reload, and every open tab
and shell keeps running. The page changes five terminal preferences, applies them
on `Save`, persists them in the browser, and reports when the write fails. `Back`
and Escape close it without applying anything. No preference change ever trims an
existing tab's buffer.

## Operations

### REQ-OPS-001 — Transport selection

With `certfile` and `keyfile` empty the server serves plain HTTP. With both
set it serves TLS and the session cookie gains `Secure`. Every other rule is
identical, and the cleartext UI surfaces disappear on HTTPS.

### REQ-OPS-002 — Single process, sized thread pool

The service runs as one gunicorn worker with the gthread worker class and
`threads >= max_sessions + 8`. `start.sh` builds that command line from the
config, so the validated relation and the running server cannot drift apart.

### REQ-OPS-003 — Offline assets

No runtime request leaves the server origin. xterm.js, the fit addon, and their
CSS are served from the package's own `static/vendor/`, with the upstream MIT
licence files next to them.

### REQ-OPS-004 — Survives restart

`systemctl restart` closes every open session through the teardown path within
`graceful_timeout`, and no child survives the service. A `SIGKILL` of the
worker leaves no child behind either (the child dies with its parent).

### REQ-OPS-006 — First run

With no config file at the resolved path, the default `./start.sh` invocation
creates one from `webterminal.example.toml` with mode 600 and fills what the
template cannot know: the password (asked twice without echo; `--password-stdin`
for automation), the signing key, `allowed_hosts` (hostname, primary address,
localhost and loopback, all at the configured port) and `[allow].clients`
(the template's entries, then loopback and the primary address's /24 when
missing), each target's `argv[0]` resolved on
this machine, dropping a target whose program is absent, and each target's `cwd`
set to the user's home. It validates the result, prints the derived values, and
then runs. Without a terminal it refuses and writes nothing.

### REQ-OPS-005 — Session accounting in the log

Each session writes one start line (`sid`, target id, child pid, peer address)
and one end line (`sid`, close reason, exit status if any). No keystrokes, no
output, and no password ever reach the log.
