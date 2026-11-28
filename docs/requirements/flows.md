# Flows

Each flow: trigger, happy path, branches, failure and recovery. The states named
here match `ui/console.md` §5 and the server state machine in
`architecture/modules/terminal.md`.

## F1 — First login

| Step | Actor | Result |
|---|---|---|
| 1 | User opens `http://<host>:8080/` from an allowed address | `302` to `/login` (no valid cookie) |
| 2 | Server renders login | Cleartext note shown because the scheme is `http` |
| 3 | User submits the password | `POST /login` |
| 4 | Server checks allowlist → Host → password hash | Match |
| 5 | Server sets the cookie and redirects | `303` to `/` |
| 6 | Console page loads and opens one tab on the first target in config order | `Connecting…`, then a shell prompt |

Branches:

- **Wrong password.** `401`, error state, field keeps focus, no cookie. The
  response is delayed to at least 300 ms.
- **Address outside the allowlist.** `403` on every route including `/login`.
  No hint about the password.
- **`Host` not in `allowed_hosts`.** `400`. This is the DNS-rebinding case.
- **`max_sessions` already reached.** Login still succeeds; `New tab` is
  unavailable and says why. A lost race still shows the limit panel in the
  refused tab (see F3).

## F2 — Normal session, several at once

| Step | Actor | Result |
|---|---|---|
| 1 | Socket opens on `/ws/<id>` | Server forks, sizes the PTY, sends the prompt as binary frames |
| 2 | User types | Binary frames to the PTY; the shell echoes |
| 3 | User resizes or the header wraps | `{type:"resize"}`; the job gets `SIGWINCH` |
| 4 | User runs `vim` | Alternate screen, colours, mouse, `Shift+PageUp` scrollback all work |
| 5 | User adds a tab on another target | A second socket, a second PTY, a second xterm; the first tab keeps running |
| 6 | User switches back to the first tab | Its buffer is intact; it is fitted, and a resize is sent only if its size changed |
| 7 | User closes one in-page tab | TCP close for that socket only; that child and its foreground job die |
| 8 | User closes the browser tab, or reloads | Every socket closes; every child dies; no tab is restored |

Branches:

- **User runs `ssh other` inside the local shell.** A second PTY-less `ssh` runs
  as a job of the shell; it is killed by the foreground-pgrp signal. Remote
  hosts reachable this way are not limited by `targets` — the whitelist is on
  the *client*, not on destinations, and the local shell is a full shell. This
  is recorded in the threat model as RISK-0003.
- **Two tabs on the same target.** Allowed. Two PTYs, two pids, two buffers, no
  deduplication and no warning.
- **Large paste.** Bracketed paste if the shell enabled it; up to 1 MiB
  buffered; beyond that the session aborts with an ERROR log rather than
  silently truncating.

## F3 — Capacity: opening a tab at the cap

1. Eight (the default) sessions are live, in this page or in another window.
2. `New tab` is unavailable; its description reads
   `Tab limit reached. Close a tab to open another.` The number is never shown.
3. Activation re-probes once and then shows the same sentence as a polite
   status message. No dialog opens, no socket is opened, nothing is forked.
4. Closing any tab elsewhere releases its slot within the teardown budget
   (tens of milliseconds for an idle shell). The next activation succeeds.

Race branch: two pages open a tab at the same moment. The gate reserves before
the upgrade and the reservation is atomic, so exactly one upgrades; the other
receives `503` with no `101`, and that new tab shows the limit panel. Nothing was
forked. `Try again` in the panel re-probes once and reopens the socket; it never
trusts a cached `full`.

## F4 — Lost connection and reconnect

1. Laptop sleeps, Wi-Fi drops, or the server restarts. That socket closes.
2. That tab keeps its buffer and shows its end bar; focus moves to `Reconnect`
   only if it was the active tab. Nothing reconnects on its own.
3. Server side: the session is already `DRAINING` — the socket close is the
   only signal needed; the ping interval catches a half-open peer within
   about 50 s.
4. `Reconnect` re-reserves a slot, clears that tab's buffer, opens a new socket,
   and starts a new shell. The old process is gone; a refusal shows the limit
   panel in that tab.

## F5 — Target fails to start

1. `ssh devbox` cannot resolve the name, or the key is rejected.
2. Fork and exec succeed: the failure is `ssh`'s own message.
3. `ssh` writes the error into the PTY, so it appears in the terminal; the child
   exits non-zero.
4. That tab's socket closes with `4001`; its end bar says `Target exited.` and
   does not repeat the error.

Exec failure (binary missing, `cwd` gone) is different: the child exits `127`
after `_exit`, the socket closes with `4001`, and the server logs the reason at
ERROR. Startup validation is supposed to make this unreachable.

## F6 — Idle timeout

Configured `idle_timeout_s > 0`, no client input and no PTY output for that
period in one tab. That session tears down and closes `4000`; that tab shows
`Session closed after the idle timeout.` with its buffer intact, and every other
tab is unaffected. A `tail -f` or a build printing progress keeps its session
alive; a long silent build with no typing does not.

## F7 — Service restart

1. `systemctl restart webterminal` sends `SIGTERM` to the gunicorn worker.
2. The chained handler sets the process-wide `stopping` event, then defers to
   gunicorn's own handler.
3. Every supervisor thread sees the event within 200 ms and tears its own
   session down, in parallel with all the others; every view thread returns.
4. gunicorn drains the pool and exits. Any survivor is `SIGKILL`ed, and the
   child's parent-death signal finishes the job.

The worst case is about 9 s regardless of how many tabs are open, because each
session's 5 s teardown budget runs concurrently. Every tab shows `Closed`;
`Reconnect` works once the service is back, one tab at a time.

## F8 — Allowlist change

The operator edits `[allow].clients` and restarts. Existing connections are
dropped by the restart; new ones are checked against the new list. No dynamic
reload — a config change requires a restart by design, so a typo cannot lock
the operator out of a live session mid-edit.

## F9 — Settings page

1. The user clicks `Settings` in the status bar. The page opens in place: the URL
   becomes `/settings` through `history.pushState`, the document does not reload,
   and every open tab and its socket keep running.
2. The five controls are filled from the page's current settings on every open;
   `localStorage` is read once at start-up, and a failed write keeps this page's
   values.
3. `Save` reads the controls, applies font size, line height, cursor style and
   blink to every open tab, refits the active tab, persists the five values, closes
   the page, returns focus to the `Settings` link, and toasts `Settings saved.`
4. `Back` or Escape closes the page and changes nothing. Browser Back closes it
   too; Forward reopens it. A direct `GET /settings` renders the page already
   visible, with no tab opened behind it, and closing it opens the default target.

Branches:

- **Storage blocked or full.** The values apply for this page; the toast reads
  `Settings applied for this page only.` Nothing else changes.
- **Expired cookie.** A direct `GET /settings` is `302 → /login`. After signing
  in the user lands on `/`, not on `/settings`; no `next` parameter exists.
- **Session ends while the page is open.** The end bar and the closed state are
  there when the page closes; the polite live region announces it immediately.
  Nothing reconnects on its own.
