# Web terminal — UI documentation

Design handoff for the single-user web terminal. Two screens, dark only,
vanilla HTML/CSS/JS with vendored xterm.js. The console runs several shells at
once, one per tab.

Start here: [guidelines.md](guidelines.md) defines every token and component.
Screen specs only use values from that file.

## Screens

| Screen | Route | Spec | States covered | Board frames |
|---|---|---|---|---|
| Login | `/login` | [login.md](login.md) | idle, submitting, empty, wrong password, rate limited, rate cleared, network error, server error, success | S1–S3 |
| Console | `/` | [console.md](console.md) | no tabs, connecting, connected, reconnecting, closed (lost / idle / target exit), failed (session limit / unreachable), at cap, new tab, paste, sign-in expired | S4–S10 |

## The demo

`mockup/index.html` is one self-contained file: inline CSS, no JavaScript, no
network request, no webfont, no image. Open it from the filesystem. It is a
demonstration of the product, not a specification of it — this folder's markdown
is the contract, the file shows what the contract produces.

Eleven frames in ten sections:

| Section | Frame |
|---|---|
| 01 | Sign in, at rest |
| 02 | Connected, one shell: a real `west build`, `git log`, `pytest` session |
| 03 | Several shells at once: four tabs, one ended, `nvim` active |
| 04 | At the tab cap: eight tabs, `New tab` unavailable, the toast |
| 05 | Connection lost mid-build: the buffer keeps the break, end bar |
| 06 | Reconnecting: terminal cleared, `Starting a new shell…` |
| 07 | The server is full: failed tab, `Session limit reached` panel |
| 08 | No shells open: the page-level empty state |
| 09 | New tab and Paste dialogs over a live console |
| 10 | Laptop width, 900 × 800: five tabs, tablist scrolled |

Frames are 1280 × 800, or 900 × 800 for the last. The page scales them to 85 %
below 1400 px and to 50 % below 900 px; below that the demo is still visible but
is no longer a design reference.

The demo duplicates the token block from `guidelines.md` §2 into its `<style>`,
because it must stand alone. If the two ever disagree, `guidelines.md` wins.

## Files

```
docs/ui/
├── README.md
├── guidelines.md       tokens, components, keyboard, accessibility, do/don't
├── login.md            screen 1: layout, copy, states
├── console.md          screen 2: tab strip, session header, states, panels
└── mockup/
    └── index.html      one self-contained demonstration of every screen
```

## Design in one paragraph

Near-black page, one graphite surface for chrome, one cyan accent, and a
16-colour ANSI palette tuned for the same background. The terminal is not a
card: it is the page below an 80 px two-row header. Row one is a tab strip, one
tab per shell, with the page's only badge: cleartext. Row two is a slim session
header for the active tab: state, target, clipboard. State is a dot plus a word
on the header, and a shape plus an accessible name on a tab. A session that ends
keeps its tab, its output, and its position, and shows a 56 px
end bar with a single `Reconnect` action. Reconnect is manual and always says it
starts a new shell. The cleartext warning is carried by text, not by a colour or
an icon alone.

## Fixed product constraints reflected here

- xterm.js 6.0.0 UMD and addon-fit 0.11.0, vendored at `lib/` and `css/`; no
  framework, bundler, CDN, or webfont.
- Tokens in a single `:root`; terminal colours via the xterm theme object.
- 1280 × 800 down to 900 px wide, no horizontal page scroll.
- One tab is one PTY and one WebSocket; the number of tabs is capped by
  `max_sessions`.
- The terminal owns the keyboard. Only non-typable chords are global.
- Clipboard works over plain HTTP: copy with an `execCommand` fallback, paste
  through a dialog and `term.paste`.
- WCAG AA for UI text, visible focus everywhere, no colour-only status,
  reduced motion respected.
- Dark is the only theme: dim-room terminal use and a single audited ANSI
  palette.

## Assumptions

Details the brief did not fix. Treat each as a decision to confirm, not a fact.

| # | Assumption | Where |
|---|---|---|
| 1 | Product name "Web terminal" is a placeholder. | both |
| 2 | Routes are `/login` and `/`; the socket is `/ws/<target_id>`. Settled in `contracts/api.md`. | both |
| 3 | Login posts `password` to `/login` and maps 401 / 429 / 5xx / network to inline copy. `Retry-After` is in seconds; 30 s fallback. | login.md §10 |
| 4 | A 403 from the IP allowlist shows `Something went wrong. Try again.`, settled in login.md §6 and `contracts/api.md` §2. It is never reported as a wrong password. | login.md §6 |
| 5 | Targets arrive as short server-supplied labels; the socket URL is `/ws/<target_id>` with no query string. Only `id` and `label` reach the page. Settled in `contracts/api.md` §5. | console.md §16 |
| 6 | Resize is sent as JSON `{type:"resize", cols, rows}`, first immediately after open. Settled in `contracts/protocols.md` §2–§3. | console.md §10 |
| 7 | Close codes: 1000 and 4001 target exit, 4000 idle, 4002 stalled peer, 4003 input overflow. Everything else is "Connection lost." Settled in `contracts/protocols.md` §4. | console.md §13 |
| 8 | The capacity signal is `GET /api/capacity` → `{"max","used","full"}`, fetched on load, after a session ends, and when `New tab` is activated, never polled, with `redirect:"manual"` so a `302` is detected. The probe is a hint, never a gate: activation always re-probes once, the socket is the authority, and a stale `full` must never stop the user for good. Settled in `contracts/api.md` §4. | console.md §16 |
| 9 | Reconnect is manual only and always starts a new shell; the buffer is cleared. | console.md §7 |
| 10 | The idle timeout and the tab cap are server settings; the UI disables `New tab` at the cap but never prints either number. | console.md §3.1 |
| 11 | Only the dark theme ships; there is no switch. | guidelines §1 |
| 12 | Supported browsers are current Chrome and Firefox on one laptop; `<dialog>`, `ResizeObserver`, `color-scheme`, `100dvh` are available. | both |
| 13 | No mobile layout below 900 px. | guidelines §7 |
| 14 | Copy uses `navigator.clipboard` when secure, otherwise a temporary textarea + `execCommand`. Paste has the dialog as its explicit fallback and uses `term.paste`; the native Ctrl+V path remains. | console.md §9 |
| 15 | The cleartext state is `location.protocol === "http:"`, not `isSecureContext`. | both |
| 16 | The page opens one tab on load; zero tabs is reached by closing the last one. | console.md §16 |
| 17 | The `New tab` dialog (native `Target` select + `Open tab`) is an invention; a tab's target cannot be changed. | console.md §8 |
| 18 | Closing a single tab is not confirmed. It is the only way to end a session, and the rule has no other exception because the header `Disconnect` control no longer exists. | guidelines §8.11, §11 |
| 19 | Nothing persists: no tab list, no targets, no scrollback. Reload loses every tab; closing the browser tab ends every session. | console.md §8 |
| 20 | A hidden tab keeps its socket, buffer, and last size; it is fitted only when activated. | console.md §10 |
| 21 | The tab label is the OSC 0/2 title when the program sets one, else the target label, truncated to 140 px and inserted as text. | guidelines §8.11 |
| 22 | A `302` from the capacity probe means the sign-in expired. The page keeps every tab and every running shell, disables `New tab`, and sets its description to `Your sign-in expired. Reload the page to sign in.` It never navigates to `/login`; that would kill every open session. | console.md §16 |

## Open items for the implementer

- Assumptions 5–8 are settled by `contracts/api.md` and `contracts/protocols.md`
  and no longer need confirming. Build against those, not against this file.
- The PTY starts at `80×24` and the first resize message overrides it; the page
  must fit and send its size on `open`, before the user can type. Settled in
  `contracts/protocols.md` §3.
- Verify the 900 px tab strip and session header fit on the target browser with
  the system stacks. Both rows are fixed at 40 px; if anything overflows, the
  tablist scrolls and nothing else moves.
- Verify copy and paste on plain HTTP in the target browser. The fallback is
  specified but must be tested in the actual build.
- Verify that a program title never injects markup: the label is assigned with
  `textContent`, and an OSC title may contain anything.
- Verify that a hidden tab does not receive a fit or a resize between activation
  and its first keystroke.
- Verify the expired-sign-in path in the actual build: a `302` from the probe
  disables `New tab` with the description, navigates nowhere, and leaves every
  running shell alive.
