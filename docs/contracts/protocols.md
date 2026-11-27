# Contract — WebSocket protocol

Contract ID: **IF-0003**. Implemented by MOD-0005 `views.py` (codec) and
MOD-0004 `terminal.py` (sizing and teardown). Consumed by `static/app.js`.

The browser cannot read the HTTP status of a refused upgrade, so every
in-session condition the page must explain arrives as a **close code**, and
capacity is learned over HTTP first (`api.md` §4).

## 1. Connection

| Property | Value |
|---|---|
| URL | `ws://<host>:<port>/ws/<target_id>` or `wss://…`; same origin as the page; no query string |
| Subprotocol | none requested, none negotiated |
| Extensions | none; permessage-deflate must not be negotiated. If a client offers it, the server ignores it |
| `binaryType` (client) | `"arraybuffer"` — set before any frame is handled |
| Authentication | the session cookie, sent on the handshake. No token in the URL, so it cannot leak through `Referer` or history |
| Reconnect | a new connection. No resume, no sequence numbers, no replay |

A failed handshake returns an HTTP status (`api.md` §1) and never a `101`
followed by a close. Capacity is decided before the upgrade, so there is no
post-upgrade capacity path.

A page may hold several of these sockets at once, one per in-page tab. Nothing on
the wire distinguishes them: there is no tab id, no multiplexing, and no frame
shared between sessions. Closing one socket affects only its own PTY
(ADR-0005).

## 2. Frames

Two kinds share the socket, distinguished by WebSocket frame type. Never guess
from the payload.

### Client → server

| Frame | Payload | Meaning |
|---|---|---|
| binary | raw bytes | Terminal input: keystrokes, pastes, xterm's generated sequences. UTF-8 encoded by `TextEncoder` in the page; the server never decodes |
| text | JSON object | Control. Currently one type: `{"type":"resize","cols":C,"rows":R}` |

Control rules:

- The client sends exactly one resize message immediately after `open`, before
  the user can type, and one after every fit that changes `term.cols` or
  `term.rows`.
- Unknown `type`, unknown keys, a non-integer, a boolean, or a value outside
  `1..65535` is ignored and logged at WARNING with the session id. It is not a
  reason to close: a buggy resize must not kill a working shell.
- A text frame that is not valid JSON is ignored the same way.
- There is no ping, echo, or keepalive message at the application layer; the
  library's protocol-level ping covers dead peers.

### Server → client

| Frame | Payload | Meaning |
|---|---|---|
| binary | raw bytes | PTY output, at most 4096 bytes per frame. Ordered. The page passes a `Uint8Array` straight to `term.write` |
| text | — | None. The server sends no text frames: every refusal is an HTTP status before the upgrade, and every in-session ending is a close code (§4) |

There is no application-level framing inside a binary frame: it is the byte
stream the PTY produced. Order is guaranteed because exactly one thread sends
data frames per session (ADR-0003).

## 3. Sizing

| Event | Action |
|---|---|
| Session start, before the first client message | The PTY is created at `80×24` |
| First valid `resize` | `termios.tcsetwinsize(master, (rows, cols))`; the kernel sends `SIGWINCH` to the foreground process group |
| Later valid `resize` | Same call; coalesced server-side to at most one ioctl per 50 ms, last value wins |
| Child started by a shell afterwards | The shell passes the current size to its jobs on `SIGWINCH`; the server does nothing extra |

The `80×24` start is a fallback, not a contract. The server forks as soon as the
upgrade completes, so the shell's first prompt is always laid out at `80×24`;
the page fits before it opens the socket and sends its real size on `open`, so
the shell receives `SIGWINCH` milliseconds later and redraws. The page must not
assume the first output respects its size, and the server must not delay the
fork waiting for a message that may never come.

## 4. Close codes

| Code | Name | Set by | Condition | Page shows |
|---|---|---|---|---|
| `1000` | normal | server | Child exited with status 0 and the drain finished — the user typed `exit` or `Ctrl+D` | `Target exited.` |
| `1001` | going away | server | Server shutdown (`stopping` event), after teardown | `Connection lost.` |
| `1011` | internal error | server | An unexpected exception after the upgrade, or the defensive re-check in the view failed | `Connection lost.` |
| `4000` | idle timeout | server | `idle_timeout_s` elapsed with no traffic in either direction (REQ-TERM-007) | `Session closed after the idle timeout.` |
| `4001` | target exited | server | The child exited non-zero, or `exec` failed, or the spawn failed after the upgrade. The child's own message, if any, is already in the buffer | `Target exited.` |
| `4002` | peer stalled | server | No completed `ws.send` for `send_stall_timeout_s` (REQ-TERM-008) | `Connection lost.` |
| `4003` | input overflow | server | More than 1 MiB of unread input queued | `Connection lost.` |
| `1006` | abnormal | browser, no code received | Network loss, server crash, `SIGKILL`. The server cannot send this | `Connection lost.` |

Rules:

- `4000`–`4003` are in the application range (4000–4999).
- `1000`, `4000`, `4001` are the only codes the page maps to specific copy.
  Everything else falls back to `Connection lost.`
- A refused upgrade is an HTTP status, never a close code: `401`, `403`, `404`,
  `503`. The browser cannot read that status, which is why the capacity probe
  exists (`api.md` §4).
- The user-initiated close is identified by a page-side flag, not by a code:
  the browser cannot set a close code with the `WebSocket` API, so a user close
  carries no code and the page already knows it acted.
- The server sends the close frame **after** the final output is flushed, so
  `ssh`'s error text is not truncated. The drain budget is 1 s.

## 5. Timing

| Item | Value | Where it comes from |
|---|---|---|
| Server receive tick | 1.0 s | `ws.receive(timeout=1.0)` returns `None`, giving the view thread a clock |
| Supervisor select tick | 200 ms | Child-exit poll and queue drain |
| Output high-water mark | 256 KiB queued | Above it the server stops reading the PTY, so the kernel blocks the child. No bytes are dropped |
| Output low-water mark | 64 KiB | Reading resumes below it |
| Input cap | 1 MiB | Overflow closes with `4003` rather than truncating |
| Frame size | ≤ 4096 bytes | Keeps one frame small enough that a stalled peer cannot pin a large buffer |
| Ping interval | 25 s | Library setting; a peer that misses a pong is closed by the library |
| Stall abort | 20 s | `server.send_stall_timeout_s` |

## 6. What the server must not do

- Must not decode terminal bytes to `str`. A multi-byte character split across
  two reads must reach xterm intact; xterm's streaming decoder handles the
  split, a server-side `decode` would not.
- Must not coalesce or re-frame PTY output by line, escape sequence, or
  `\r\n`. The stream is opaque.
- Must not send page-authored text through the socket. Errors the page shows
  are the page's own, per `ui/guidelines.md` §1.
- Must not accept a target id outside the config map, or resolve a target from
  any frame content (REQ-TERM-001).
