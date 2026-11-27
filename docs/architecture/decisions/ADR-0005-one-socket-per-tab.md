# ADR-0005 — One WebSocket per tab; the page multiplexes nothing

Status: accepted. Date: 2026-11-27.

## Decision

The console page may hold several shells at once, as an in-page tab strip. Each
tab owns exactly one `/ws/<target_id>` socket, one reserved registry slot, one
PTY, one xterm instance, and one buffer. Nothing is multiplexed at the protocol
layer. Hidden tabs keep their socket and buffer and are fitted only when
activated. `max_sessions` is the **process-wide** cap on concurrent live
sessions; the page's `New tab` control reflects it but never enforces it.

## Why one socket per tab, and not one socket for the page

Every guarantee in the session design is anchored to one socket, not to a page:

| Guarantee | Anchored to | What multiplexing would need instead |
|---|---|---|
| A per-session clock for idle, stall, and shutdown | the view thread's `ws.receive(1.0)` (`modules/views.md` §The tick) | one demultiplexing thread plus per-tab timers and a per-tab state machine |
| Data-frame ordering | one sender thread per session (`ADR-0003`) | a writer lock on the shared socket, and head-of-line blocking between tabs |
| Sole owner of the master fd and the pid | one supervisor per session (`modules/terminal.md`) | the same, but no longer 1:1 with a socket |
| Capacity decided before the upgrade | `registry.reserve()` in the gate (`contracts/api.md` §1) | tabs 2..N reserved *after* the upgrade, reintroducing the post-upgrade capacity path the design removed |
| A close code that means "this PTY ended" | one socket (`contracts/protocols.md` §4) | a second control layer, and `sock.shutdown()` on a stall abort would kill every tab |
| Failure isolation | one socket per failure | one stalled tab blocks output for all |

Multiplexing buys exactly one thing: fewer threads. At eight tabs that is 32
threads instead of 41 on a 64-bit host, which is not a constraint. It costs the
gate, the writer rule, and the close-code contract. Rejected.

## Consequences

- The wire protocol does not change at all: no tab id, no new frame type, no new
  close code, no new route. A page simply holds N independent sockets.
- Opening a tab is the same code path as today's single session: the gate
  reserves, the view attaches, the supervisor forks. The `N`th tab is not a
  special case, and no tab is ever displaced by a newer one.
- The capacity probe changes meaning, not shape: it is a hint for the `New tab`
  control and a classifier for a refused open. It is stale in both directions, so
  the socket is the authority and activation always re-probes once.
- An ended tab holds no slot: the slot is released when its socket closes, so a
  dead tab can never block a new shell.
- A browser tab that closes sends N closes at once; N teardowns run in parallel,
  each with its own 5 s budget, and they compose because no teardown path is
  shared except the log lock and the GIL (`architecture/overview.md` §6).
- Hidden tabs: timer throttling does not touch WebSocket delivery, and xterm
  pauses rendering for a non-interactive terminal while still parsing into its
  buffer. `fit()` is a no-op on a zero-size element, so hiding a tab with
  `display: none` and fitting on activation is forced, not preferred. The PTY
  keeps its old size while hidden, so a hidden tab's output is wrapped at the
  old width until activation sends one resize.
- Defaults move to `max_sessions = 8`, `threads = 16` (41 OS threads), and the
  systemd unit's `TasksMax` to 128, because a target shell may spawn a build
  inside one of those eight. `max_sessions = 4`, `threads = 12` remains the
  small-box configuration; `contracts/schemas.md` V12 still requires
  `max_sessions + 8 <= threads`.
- The server data model is unchanged: no tab entity exists on the server. A tab
  is a browser object holding one socket number, one terminal, one buffer, and
  one label. Nothing is persisted, and a reload loses every tab.
