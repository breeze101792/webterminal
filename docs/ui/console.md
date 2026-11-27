# Console screen

Route: `/`. File served after login.
Traceability: tokens and components follow [guidelines.md](guidelines.md) §2–§8.
Demo: [mockup/index.html](mockup/index.html) — sections 02–08 and 10.

## 1. Purpose

Run several shells at once: one session per tab, each either local `/bin/bash`
or `ssh -t user@host`, usually with `tmux new -A -s main`, vim, and serial tools.
The page shows which sessions exist, which is on screen, whether each socket is
alive, and whether the page is served cleartext. It never hides the terminal to
tell the user something.

A tab, a PTY, and a WebSocket are one thing. Opening a tab opens a socket.
Closing a tab ends that PTY. Closing the browser tab ends all of them.

## 2. Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ [vim uart.c] [shaun@devbox: ~] [ssh bench-01] [ssh bench-02] [+ New tab]  Cleartext │ 40
├────────────────────────────────────────────────────────────────────────────┤
│ ● Connected   Target  ssh bench-01                    [Paste] [Copy] │ 40
├────────────────────────────────────────────────────────────────────────────┤
│ shaun@bench-01:~$                                                          │
│ …                                                                          │ 1fr
│ shaun@bench-01:~$ ▌                                                        │
├────────────────────────────────────────────────────────────────────────────┤
│ Target exited. Reconnect starts a new shell and clears this screen. [Reconnect] │ auto, ≥56 ¹
└────────────────────────────────────────────────────────────────────────────┘
```

¹ Row 4 is a schematic: it exists only while the active tab's session has ended,
and then the state in row 2 reads `Closed`, not `Connected`. In the live states
the terminal takes the bar's height too.

- Shell: `height: 100dvh; display: grid; grid-template-rows: auto auto 1fr auto;
  overflow: hidden; background: var(--bg);`
- Row 1: tab strip (§3.1), 40 px, `--surface`, 1 px `--border` bottom.
- Row 2: session header (§3.2), 40 px, `--surface`, 1 px `--border` bottom. It is
  absent when no tab is open, and the shell then has two rows: strip, terminal.
- Row 3: the terminal, `position: relative`, padding 12 px 16 px 16 px. xterm
  mounts in a child that fills the padded area and is the `role="tabpanel"`.
- Row 4: the end bar, present only after the active tab's session ends. It is
  not an overlay; it never covers the buffer.
- No page scroll. `html, body { height: 100%; overflow: hidden; }`. The tablist
  is the only element that scrolls sideways.

## 3. Header

Two rows, 40 px each. Both `--surface`, both with a 1 px `--border` bottom, 20 px
horizontal padding (16 px below 1100 px). Row 1 is page-level; row 2 belongs to
the active tab.

### 3.1 Tab strip

Anatomy, metrics, states, overflow, and keys: guidelines §8.11. Order inside the
strip:

| Order | Element | Content / behaviour |
|---|---|---|
| 1 | Tablist | `role="tablist"`, accessible name `Open tabs`. One tab per session, in creation order. Horizontal scroller and the only sideways scroller in the page. |
| 2 | `New tab` | Secondary 32 px, 12 px plus glyph + visible label `New tab`, `aria-haspopup="dialog"`. Opens the New tab dialog (§8). `aria-disabled` at the cap. |
| 3 | Spacer | `margin-left: auto` |
| 4 | Cleartext badge | Page-level transport indicator, §8.4. Shown only when `location.protocol === "http:"`. |

- The tab label is the program title from `term.onTitleChange` (OSC 0/2) when
  the program sets one, else the target label. It is truncated to a 140 px box
  and inserted with `textContent`, never HTML.
- Opening a tab appends it at the right end and activates it.
- Closing a tab ends that socket only, removes the tab, and activates the
  neighbour: the next tab to the right, or the previous one when it was last.
  Closing the last tab shows the empty state and hides the session header.
- An ended session keeps its tab: ring marker, buffer intact, until the close
  button is pressed. Activating that tab shows its end bar (§6.5).
- Hidden tabs keep their socket and scrollback, keep receiving output, and are
  not fitted. On activation the tab is fitted and the new size is sent before
  the user can type (§10).
- The cap is `max_sessions`; the probe that reports it is advisory only (§16). At
  the cap `New tab` is unavailable and says why (guidelines §8.11) — on focus
  through `aria-describedby`, on activation as a toast. The count is never
  printed.
- The strip carries no connection state. Transport — cleartext or TLS — is the
  only page-level badge. Each socket's state is the tab's own.
- At 900 px `New tab` and the badge keep their width and the tablist shrinks and
  scrolls; the active tab is scrolled into view with `inline: "nearest"`.

### 3.2 Session header

One 40 px row for the active tab. Order: state → target name → spacer → actions.

| Order | Element | Content / behaviour |
|---|---|---|
| 1 | State | Dot + word from guidelines §2.2. `role="status"`, polite, atomic. |
| 2 | Target name | `Target` 13/500 `--text-muted`, then the active tab's target label 13/400 `--text`. Text only: the header has no select. |
| 3 | Spacer | `margin-left: auto` |
| 4 | Paste | Secondary 32 px. Opens the Paste dialog. Disabled unless the active tab is Connected. |
| 5 | Copy | Secondary 32 px. Copies the active terminal's selection. Disabled unless Connected **and** `term.hasSelection()`. The `title` is `Copy the terminal selection`, or the reason while disabled. |

- Every control acts on the active tab. Both are re-evaluated when the active
  tab changes; their positions never change.
- There is no Disconnect control. The tab is the session: closing the tab ends
  it, and a shell that should outlive the page belongs in `tmux -A`.
- The row is absent when no tab is open.
- The state is neutral text with one coloured dot. The word is the signal.
- The state text is written with `textContent`, never HTML.

### 3.3 Page title and transport

- `document.title` is `{active tab label} — Web terminal`, updated on activation
  and on a title change. With no tab open it is `Web terminal`. While the first
  tab's socket opens and no title is known it is `Connecting — Web terminal`.
- The cleartext badge is the page's only transport indicator and is not
  focusable. There is no TLS badge; HTTPS shows nothing.

## 4. Terminal

xterm.js 6.0.0 UMD, fit addon 0.11.0, loaded from the vendored paths
`lib/xterm.js`, `lib/addon-fit.js`, `css/xterm.css`. No CDN, no bundler.

### 4.1 Options

| Option | Value |
|---|---|
| `fontFamily` | `"Cascadia Mono", "SFMono-Regular", Menlo, Consolas, "DejaVu Sans Mono", "Liberation Mono", monospace` |
| `fontSize` | `14` |
| `lineHeight` | `1.3` |
| `fontWeight` / `fontWeightBold` | `400` / `700` |
| `letterSpacing` | `0` |
| `cursorStyle` | `block` |
| `cursorInactiveStyle` | `outline` |
| `cursorBlink` | `true`; `false` under `prefers-reduced-motion: reduce` |
| `scrollback` | `5000` |
| `allowProposedApi` | `false` |
| `convertEol` | `false` |
| `macOptionIsMeta` | `true` |
| `drawBoldTextInBrightColors` | `true` |
| `minimumContrastRatio` | omit (xterm default 1) |
| `screenReaderMode` | `false` |
| `theme` | below |

### 4.2 Theme object

The theme is built by reading the CSS custom properties, so the terminal and the
UI share one source of truth. Required resolved values:

| Key | Token | Value |
|---|---|---|
| `background` | `--term-bg` | `#0B0F14` |
| `foreground` | `--term-fg` | `#E6EDF3` |
| `cursor` | `--term-cursor` | `#6FD8E8` |
| `cursorAccent` | `--term-bg` | `#0B0F14` |
| `selectionBackground` | `--term-selection` | `#3E6879` |
| `selectionForeground` | `--term-selection-fg` | `#F0F6FC` |
| `selectionInactiveBackground` | `--term-selection-inactive` | `#2C4652` |
| `black` | `--ansi-black` | `#708090` |
| `red` | `--ansi-red` | `#FF7B72` |
| `green` | `--ansi-green` | `#7EE787` |
| `yellow` | `--ansi-yellow` | `#E3B341` |
| `blue` | `--ansi-blue` | `#79C0FF` |
| `magenta` | `--ansi-magenta` | `#D2A8FF` |
| `cyan` | `--ansi-cyan` | `#76E3EA` |
| `white` | `--ansi-white` | `#D5DEE8` |
| `brightBlack` | `--ansi-bright-black` | `#8A97A5` |
| `brightRed` | `--ansi-bright-red` | `#FFA198` |
| `brightGreen` | `--ansi-bright-green` | `#B3F5BC` |
| `brightYellow` | `--ansi-bright-yellow` | `#F2CC60` |
| `brightBlue` | `--ansi-bright-blue` | `#A5D6FF` |
| `brightMagenta` | `--ansi-bright-magenta` | `#E2C5FF` |
| `brightCyan` | `--ansi-bright-cyan` | `#A5F3FC` |
| `brightWhite` | `--ansi-bright-white` | `#F0F6FC` |

```js
const css = getComputedStyle(document.documentElement);
const v = (name) => css.getPropertyValue(name).trim();
const theme = {
  background: v("--term-bg"), foreground: v("--term-fg"),
  cursor: v("--term-cursor"), cursorAccent: v("--term-bg"),
  selectionBackground: v("--term-selection"),
  selectionForeground: v("--term-selection-fg"),
  selectionInactiveBackground: v("--term-selection-inactive"),
  black: v("--ansi-black"), red: v("--ansi-red"), /* …all 16 keys… */
};
```

Contrast of every key against `#0B0F14` is in guidelines §2.3. The selection
foreground is forced white so selected text stays AA (5.57:1); without it ANSI
blue is 3.92:1 on the selection. `minimumContrastRatio` is not set because it
would rewrite the audited palette at render time. Colours 16–255 use xterm's
built-in cube and are not themed.

### 4.3 Terminal frame

- Background `--term-bg`, no border, no radius. It is the page.
- Focus: 2 px inset `--accent` ring on the host while focus is inside; solid
  block cursor. Blurred: outline cursor. Draw the ring as a pointer-events-none
  overlay above the canvas (a host `box-shadow` is hidden by xterm's background).
  Both cues are visible without colour alone.
- `overscroll-behavior: contain`; `scrollbar-width: thin`; `scrollbar-color:
  var(--border-control) var(--term-bg)` as the fallback.
- The terminal buffer is the only thing the page does not author. Page text is
  never written into it.
- One `Terminal` and one `FitAddon` per tab, each with its own buffer and socket.
  Only the active tab's host is rendered; switching tabs moves a `hidden` flag
  and never recreates a terminal. The visible host is the `role="tabpanel"`.

## 5. State machine

The machine is per tab. A tab is `connecting` → `connected` → `closed | failed`;
`reconnecting` is the in-flight state of a user-initiated reconnect. The page
adds two states that belong to no tab: `no tabs` and `at cap`.

| State | Trigger | Tab marker | Session header | Terminal body | Panel / end bar | Focus |
|---|---|---|---|---|---|---|
| Connecting | tab opened | busy dot | `Connecting…` (amber) | blank, xterm mounted | compact Connecting panel after 150 ms; `Cancel` | panel text, then terminal on open |
| Connected | socket `open` | none | `Connected` (green) | live | none | terminal, if focus was on the panel or body |
| Reconnecting | `Reconnect` pressed for that tab | busy dot | `Reconnecting…` (amber) | cleared, xterm mounted | Reconnecting panel; `Cancel` | panel text, then terminal on open |
| Closed — lost | socket closed unexpectedly | ring | `Closed` (faint) | buffer kept | end bar `Connection lost.` | `Reconnect` |
| Closed — idle | close code 4000 | ring | `Closed` (faint) | buffer kept | end bar idle copy | `Reconnect` |
| Closed — target exit | close code 1000 or 4001 | ring | `Closed` (faint) | buffer kept; ssh's error is in it | end bar target copy | `Reconnect` |
| Failed — limit | capacity says full / 503 | failed dot | `Failed` (red) | empty, xterm mounted | panel `Session limit reached` | panel heading |
| Failed — unreachable | initial socket cannot open and not a limit | failed dot | `Failed` (red) | empty, xterm mounted | panel `Cannot connect` | panel heading |

- The tab marker column applies to the tab in the strip; the session-header
  column applies only while that tab is active. Guidelines §8.11 has the fills
  and contrast.
- Ended states keep the tab and its buffer. Nothing is removed until the close
  button is pressed; the end bar belongs to the tab, not the page, so only the
  active tab's bar is on screen.
- A transition in a hidden tab updates that tab's marker and accessible name
  only. It moves no focus. One polite live region announces it in words
  (`{label} closed.`, `{label} lost its connection.`, `{label} closed after the
  idle timeout.`), because a colour change in a hidden tab is otherwise silent.
- Page-level states: `no tabs` shows the empty panel (§6.6) with no session
  header; `at cap` leaves `New tab` unavailable (§3.1) and changes nothing else.
- `Failed` is a refusal before a shell can start (limit, unreachable). `Closed`
  is a session that is over: peer loss, idle timeout, or target exit.
- No automatic reconnect exists in any state. See §7.

The 150 ms delay applies only to the page's first tab. Any tab opened by the user
shows its panel immediately; the delay prevents a flash when the LAN socket opens
in under 150 ms.

`Cancel` in the connecting panel closes the socket and removes the tab: no PTY
ever existed, so there is nothing to keep.

## 6. Panels and end bar

### 6.1 Connecting

Compact panel, 400 px max, no title:

- 18 px spinner (hidden under reduced motion) and 14/500 `--text`:
  `Connecting to {target}…`
- Secondary button `Cancel`, 16 px below, right-aligned.

`role="status"`, polite. `Cancel` closes the socket and removes the tab.

### 6.2 Reconnecting

- Title 22/600: `Starting a new shell…`
- Body 14/400 `--text-muted`: `The previous session is not restored.`
- Secondary button `Cancel`.

The terminal was cleared with `term.reset()` before the socket opened. This is
the visible boundary of the new session. `Cancel` closes the socket and removes
the tab.

### 6.3 Session limit

Shown before any WebSocket upgrade when the server reports the limit. The
terminal is empty and the panel covers it, so there is no broken terminal and no
partial shell output. This is the server refusing; the page's own tab cap is a
different, earlier check that never opens a socket at all (§3.1).

- Title 22/600: `Session limit reached`
- Body 14/400 `--text-muted`: `The server is already running the maximum number
  of shells. Close a tab, then try again.`
- Primary button: `Try again`

`role="alert"`. Focus the title. `Failed` in the session header. The tab stays, with a
failed dot, so the retry has a home. `Try again` re-probes the capacity once
before it opens the socket, so a server that is still full shows this panel
again rather than `Cannot connect`.

### 6.4 Unreachable

- Title 22/600: `Cannot connect`
- Body: `The server did not answer. Check that it is running and reachable, then
  try again.`
- Primary button: `Try again`

`role="alert"`. Used when the socket cannot open and the capacity signal did not
say "limit". `Failed` in the session header.

### 6.5 End bar

One bar, for the active tab, and only after that tab's session ends. Fill
`--surface`, top border `--border`, top shadow `--shadow-bar`, min-height 56 px,
padding 12 px 20 px. Text column + primary `Reconnect` at the right. The detail
is capped at 70 ch. The text column is `role="status"`, polite; the button sits
outside the live region and its `aria-describedby` points at the detail. Focus
moves to `Reconnect` when the bar appears for the active tab.

| Variant | Title (13/600 `--text`) | Detail (13/400 `--text-muted`) |
|---|---|---|
| Lost | `Connection lost.` | `Reconnect starts a new shell and clears this screen.` |
| Idle | `Session closed after the idle timeout.` | `Reconnect starts a new shell and clears this screen.` |
| Target | `Target exited.` | `The error above came from the target. Reconnect starts a new shell and clears this screen.` |

- The button is always `Reconnect`, never "Resume" or "Continue".
- The buffer is not covered or cleared by the end bar. The user can scroll and
  read it before choosing Reconnect.
- The target variant deliberately does not repeat ssh's error. The child wrote
  it into the terminal; the bar only names the outcome.
- A bar for a tab that is not active is not rendered: the tab's ring marker is
  the only cue until that tab is activated. `Reconnect` always acts on the tab
  it is shown for.

### 6.6 Empty state (no tabs)

- No scrim. Centred panel per guidelines §8.6.
- Title 22/600: `No open tabs`
- Body 14/400 `--text-muted`: `Open a tab to start a shell on a target.`
- Primary button `New tab`, focused on appearance. It is the same action as the
  strip's `New tab`; a second entry point is deliberate, because the empty panel
  is what the eye lands on.
- The session header is absent and `document.title` is `Web terminal`.
- Not a live region: it is the page's starting state, not an event. A user who
  closes the last tab reaches it with focus on that tab, which is then removed;
  focus moves to the panel's `New tab`.

## 7. Reconnect semantics

- Reconnect is manual only. There is no timer and no automatic retry.
- Reconnect starts a new shell process for the active tab. The old PTY is gone;
  sessions do not resume or replay. The copy says so in the end bar and the
  Reconnecting panel.
- Sequence: `Reconnect` → busy dot on that tab → `Reconnecting…` → `term.reset()`
  (clears screen and scrollback) → fit → open a new socket for the same target.
  On open: send the initial size, focus the terminal. On failure: `Failed` with
  the matching panel.
- Reconnect never reuses the old buffer, socket, or PTY, and it never changes the
  tab's target or its position in the strip. The label keeps the old title until
  the new program sets one, so a stale `vim uart.c` can stand for one exchange.
- The end bar focuses `Reconnect`, so Enter reconnects with no extra shortcut.

## 8. New tab, closing a tab, dialogs

All dialogs are native `<dialog>` elements with `showModal()`. `Cancel` is the
default focus for the New tab dialog and the Paste textarea is focused for the
Paste dialog. Escape cancels; focus returns to the trigger, except that sending
a paste focuses the terminal and a session end focuses `Reconnect`.

A tab's target is fixed when it opens. There is no Switch target dialog and no
target control in either header row; a different target means a new tab, which
is one more session, not a replacement.

**New tab** — from the strip's `New tab`:

- Title: `New tab`
- Label `Target` and the native select (§8.3). The preselected value is the
  target of the tab that was last opened, else the first in the list.
- Buttons: `Cancel` (secondary, default focus), `Open tab` (primary).
- On confirm: append a tab at the right end, activate it, connect it, and move
  focus to its terminal when the socket opens.
- On cancel: nothing changes and no socket is opened.
- The select is never disabled, even when the list has one entry.
- At the cap the dialog cannot be opened; `New tab` is unavailable and says why
  (guidelines §8.11).

**Closing a tab** — the tab's close button or `Delete` on a focused tab:

- Ends that socket only, removes the tab, and activates the neighbour. The other
  tabs are untouched and keep their sockets.
- No confirmation. The scope is one tab and the accessible name states it
  (`Close ssh bench-01`). A reload or a browser-tab close already destroys every
  shell without asking; a dialog on `×` alone would be theatre.
- Closing the last tab leaves the empty state (§6.6) with focus on `New tab`.
- Closing the browser tab ends every session. A reload loses every tab; nothing
  is stored.

## 9. Clipboard

`navigator.clipboard` cannot be relied on over plain HTTP. Both directions have
a path that works there.

### Copy

- Enabled when Connected and `term.hasSelection()`; `onSelectionChange` updates
  it. Otherwise real `disabled`; the `title` is `Select text in the terminal to
  copy.` while disabled and `Copy the terminal selection` while enabled.
- On click: if `window.isSecureContext` and `navigator.clipboard?.writeText`
  exist, use it. Otherwise create a temporary `<textarea>` with the selection,
  `select()`, run `document.execCommand("copy")`, remove it. Both run inside the
  click gesture.
- Success toast: `Copied.` Failure toast: `Copy failed. Select the text and copy
  it manually.` `role="status"`, 2.5 s, bottom centre.
- No page shortcut is bound to copy. Ctrl+C while the terminal has focus is sent
  to the shell as SIGINT.

### Paste

- `Paste` opens a dialog. It is the discoverable fallback; it never reads the
  clipboard itself.
- Dialog title `Paste`; label `Text to paste`; textarea 120 px, mono 14, fill
  `--surface-2`, border `--border-control`, autofocus; hint `The terminal
  receives this text as if you typed it.`; buttons `Cancel` (secondary) and
  `Send to terminal` (primary).
- `Send to terminal` calls `term.paste(text)`. xterm applies bracketed paste when
  the shell has enabled it and the data enters the normal `onData` path to the
  socket. The page does not write to the socket directly.
- After sending: close the dialog and focus the terminal.
- If the socket closes while the dialog is open, disable `Send to terminal` and
  change the hint to `The session is closed. Paste is unavailable.` On close,
  focus `Reconnect` in the end bar rather than the disabled Paste trigger.
- `Ctrl+Enter` inside the textarea sends. Enter alone inserts a newline.
- The terminal's native Ctrl+V / Cmd+V paste (xterm's textarea paste event) still
  works and is the fast path. On plain HTTP the browser delivers the paste
  event; proactively reading the clipboard (`navigator.clipboard.readText`) does
  not.

## 10. Resize

- Mount and fit xterm before opening the socket, so the first size is real.
- Fit on: initial layout, activation of a tab, `window.resize`, a
  `ResizeObserver` on the visible terminal host (session header or end bar
  appearing, dialog does not change layout), and a device-pixel-ratio change.
- Only the active tab is fitted. A hidden host is `hidden`, reports a 0 × 0 box,
  and is skipped. Its socket keeps the size it was last sent.
- Coalesce with `requestAnimationFrame` and a 100 ms trailing debounce during a
  drag. Call `fitAddon.fit()` only when the host has a non-zero size.
- After every fit, compare `term.cols` / `term.rows` with the last sent values.
  If changed and the socket is open, send `{type: "resize", cols, rows}` as JSON.
- Send the current size immediately after `open`, before the user can type. The
  server starts the PTY at `80×24` and forks as soon as the upgrade completes,
  so the first prompt is laid out at the fallback size and redraws when this
  message arrives. Do not assume the first output matches the page size. Settled
  in `../contracts/protocols.md` §3.
- On reconnect, fit and send again; the new PTY starts at the current size.
- On activation, fit the tab and send its size immediately: while it was hidden
  the window may have changed, and the shell's idea of the screen is stale.
- When the end bar appears, the host shrinks and the buffer reflows. No resize is
  sent because the socket is closed.
- The terminal never causes a page scrollbar. xterm wraps at its column count;
  long output scrolls vertically only.

## 11. Focus and scroll

- Initial load: one tab opens for the last-used target. The connecting panel gets
  focus (its text has `tabindex="-1"`) so the state is announced; when the socket
  opens, focus moves to the terminal only if focus is still on that panel or the
  body.
- Activating a tab with the pointer focuses that tab. Only a newly opened tab
  moves focus into its terminal by itself.
- On session end in the active tab: focus moves to `Reconnect`; its accessible
  description is the end-bar detail. The buffer stays scrollable with the mouse.
- On session end in a hidden tab: focus does not move and nothing is announced.
- Closing the active tab moves focus to the neighbour tab; closing the last tab
  moves it to `New tab`.
- `Ctrl+Shift+Space` returns focus to the terminal (for keyboard scrollback);
  pressing it again from the terminal focuses the active tab in the strip.
- On 503 / unreachable: focus the panel title (`tabindex="-1"`). Tab reaches
  `Try again`; Shift+Tab returns to the active tab in the strip.
- Dialogs: native trap; `Cancel` focused for the New tab dialog, the textarea
  for Paste; focus restored to the opener.
- Scrollback: 5000 lines per tab; wheel and `Shift+PageUp` / `Shift+PageDown`;
  new output does not force-scroll when the user is scrolled up; no page scroll.
- Clicking the terminal focuses it; the 2 px inset accent ring and the solid
  cursor are the focus cues.

## 12. Keyboard

Every key reaches the shell while xterm has focus, except the one non-typable
global chord:

| Chord | Action | When | Implementation |
|---|---|---|---|
| `Ctrl+Shift+Space` | Toggle focus: terminal ⇄ active tab | Console, no dialog open, at least one tab | Document capture listener; `e.code === "Space"`, Ctrl+Shift, no Alt/Meta; `preventDefault`, focus |
| `ArrowLeft` / `ArrowRight` | Previous / next tab, wrapping at both ends | Tab focused in the strip | Tablist keydown; the tab is activated on the move |
| `Home` / `End` | First / last tab | Tab focused in the strip | Tablist keydown |
| `Delete` | Close the focused tab | Tab focused in the strip | Tablist keydown |
| `Enter` / `Space` | Activate the focused tab | Tab focused in the strip | Tablist keydown; already active in practice |
| `Escape` | Cancel the open dialog | Dialog open only | Native `<dialog>` `cancel` event |
| `Shift+PageUp` / `Shift+PageDown` | Scroll the buffer | Terminal focused | xterm.js default |
| `Ctrl+V` / `Cmd+V` | Paste into the terminal | Terminal focused | xterm.js textarea paste event |
| `Ctrl+Enter` | Send the Paste dialog text | Paste dialog open | Dialog-local keydown listener |
| `Tab` | Sends a tab to the shell | Terminal focused | xterm.js; it is **not** a focus move |

- The strip's keys are component keys: they are dead whenever focus is outside
  the tablist. With the terminal focused, `ArrowLeft` and `ArrowRight` belong to
  the shell (readline, vim), not to the page.
- The tablist is one tab stop. Tabbing out of the strip goes to `New tab`; the
  close buttons are not tab stops (guidelines §8.11).
- `Delete` on the last tab leaves the empty state; focus lands on `New tab`.

- The global listener is attached once on the console screen, in the capture
  phase, and does nothing while `dialog[open]` exists. It never runs on login.
- Use `event.code`, not `event.key`, so non-US layouts work. Call
  `preventDefault()` only when an action runs; otherwise return and let xterm
  process the key.
- No `attachCustomKeyEventHandler` and no xterm key API are used. xterm never
  sees the chord because the capture listener cancels it.
- Browser-reserved chords (Ctrl+W, Ctrl+T, Ctrl+N, F11, …) cannot be intercepted
  by any page and are not product shortcuts.
- There are no single-letter shortcuts. `Escape` is never stolen when no dialog
  is open; vim needs it.

## 13. Idle timeout and close mapping

The server closes the socket. The UI maps close information to copy. These codes
are proposed backend contracts (see §16):

| Condition | Session header | UI |
|---|---|---|
| Close code 4000 (idle timeout) | Closed | `Session closed after the idle timeout.` bar; buffer kept |
| Close code 1000 (clean exit) or 4001 (non-zero exit, exec failure) | Closed | `Target exited.` bar; buffer kept; no error duplication |
| 1001, 1006, or any other close after open | Closed | `Connection lost.` bar; buffer kept |
| Initial upgrade refused for capacity (503) | Failed | `Session limit reached` panel over an empty terminal |
| 4002 (peer stalled), 4003 (input overflow) | Closed | `Connection lost.` bar; buffer kept |
| Initial socket cannot open, not capacity | Failed | `Cannot connect` panel over an empty terminal |

If the close reason cannot be read, always fall back to `Connection lost.` Never
infer a resume or an idle timeout from timing.

Every row above keeps the tab and its buffer. The tab takes the ring marker; the
end bar is drawn only while that tab is active. A tab is removed only by its own
close button or by `Delete`, and closing the browser tab ends every session at
once.

## 14. Accessibility and motion

| Pair | Ratio |
|---|---|
| Session label `Target` `--text-muted` / target name `--text` on `--surface` | 8.46 / 15.11 |
| State word `--text` on `--surface` | 15.11 |
| Tab label inactive `--text-muted` on `--surface` | 8.46 |
| Tab label hover `--text` on `--surface-2` | 13.75 |
| Tab label active `--text` on `--surface-3` | 12.32 |
| Tab label ended `--text-faint` on `--surface` / on `--surface-3` | 5.69 / 4.64 |
| Active-tab bar `--accent` on `--surface` | 10.76 |
| Tab marker ring and close glyph `--text-faint` on `--surface` | 5.69 |
| Busy dot `--warning` / failed dot `--danger` on `--surface` | 10.68 / 7.82 |
| Cleartext `--warning` on `--warning-bg` | 9.48 |
| Badge border `--warning-border` on `--warning-bg` | 3.15 |
| Status dots `--success` / `--warning` / `--text-faint` / `--danger` on `--surface` | 11.43 / 10.68 / 5.69 / 7.82 |
| Error and failure text `--danger` on `--surface` | 7.82 |
| Focus ring `--focus` on `--surface` / `--surface-2` / `--surface-3` | 13.88 / 12.63 / 11.32 |
| Terminal focus ring `--accent` on `--term-bg` | 11.59 |
| Primary `--accent-ink` on `--accent` | 10.10 |
| Panel title `--text` / body `--text-muted` on `--surface` | 15.11 / 8.46 |
| End-bar title / detail on `--surface` | 15.11 / 8.46 |

- Connection state is `role="status"` and polite, and it reports the active tab
  only. Switching tabs changes that text; the tab's own accessible name carries
  the state of every other tab.
- The tablist is a roving-tabindex widget: one tab stop, `aria-selected` on one
  tab, selection follows focus. The terminal is the `role="tabpanel"` labelled
  by the active tab.
- Panels that report a failure are `role="alert"`; the connecting panel is a
  status, not an alert.
- The end-bar text is a status and focus moves to its action; the action's
  description carries the reason.
- No state is signalled by colour alone: every dot has the words in guidelines
  §2.2, cleartext has text and icon, errors have text and icon.
- Reduced motion: no spinner, no dot pulse, no panel/footer rise, no toast fade,
  no cursor blink. All state text remains.
- Terminal output itself cannot be guaranteed AA; programs choose their colours.
  The 16-colour palette is audited (guidelines §2.3).
- Known limit: xterm.js selection is pointer-driven; the Copy button cannot be
  used with a keyboard-only selection. The page does not enable xterm's screen
  reader mode.

## 15. Responsive

- Target 900–1280 px wide, 800 px tall. No horizontal page scroll at 900 px.
- Both header rows stay 40 px and one line each at every supported width. The
  type does not shrink; nothing wraps.
- At 900 px the tab strip's fixed items hold their width — `New tab` 96 px,
  cleartext badge 88 px, gaps 24 px, padding 32 px — and the tablist takes the
  remaining ~660 px and scrolls sideways. Four tabs of 145–185 px fit; a fifth
  puts the strip into its scroll mode with an edge fade, and the active tab is
  scrolled into view on activation.
- At 900 px the session header budget is padding 32 + state ~96 + target name
  ~120 + actions ~132 (Paste, Copy) + gaps 24 ≈ 404 px, so nothing has to give.
- The end bar wraps its detail above the button if needed; no fixed width.
- Panels are `calc(100% - 48px)` wide, max 400 px; the dialog max 420 px.
- No mobile layout. At 900 × 800 the terminal shows roughly 38 rows and 103
  columns at 14 px / 1.3 without the end bar, and about 35 rows with it.
- Below 900 px nothing is claimed. The strip keeps its 104 px minimum tab width
  and the page must not scroll horizontally, so the tablist absorbs the loss.

## 16. Assumptions

- Route `/`, socket `/ws/<target_id>` with no query string; resize as
  `{type:"resize", cols, rows}` JSON. All three are settled contracts: see
  `../contracts/api.md` §1 and `../contracts/protocols.md` §2.
- The WebSocket API cannot read the HTTP status of a refused upgrade. The
  capacity signal is therefore a same-origin `GET /api/capacity` probe, fetched
  on load, after a session ends, and when `New tab` is activated
  (`../contracts/api.md` §4). The probe is a hint, never a gate: activation always
  re-probes once, the socket is the authority, and a stale `full` must never stop
  the user for good.
- Request it with `redirect: "manual"`. A `302 /login` means the sign-in expired:
  do not navigate — that would kill every open shell — instead disable `New tab`
  and set its description to `Your sign-in expired. Reload the page to sign in.`
  Any other non-JSON or failed probe means "capacity unknown", and `New tab`
  stays available.
- Close codes are settled in `../contracts/protocols.md` §4: 1000 and 4001
  target exited, 4000 idle, 4002 stalled peer, 4003 input overflow. Any other
  code after open is `Connection lost.`
- The tab cap is the `max` field of `GET /api/capacity`, re-read after each open
  and close. `New tab` is unavailable at the cap and never prints the number. The
  server remains the authority: a socket refused for capacity still lands in the
  `Session limit reached` panel.
- The page opens one tab on load, for the last-used target, else the first in
  config order. Zero tabs is reached by closing the last one. Both are
  inventions; the brief fixed only that a tab is a session and that adding one
  picks a target.
- The `New tab` dialog (native select + `Open tab`) is an invention. So is the
  decision not to confirm closing a single tab, the removal of the header
  Disconnect control, and the rule that a tab's target cannot be changed.
- Nothing is persisted: no tab list, no targets, no scrollback. A reload loses
  every tab and closing the browser tab ends every session.
- One `Terminal` per tab, each with its own host element. A hidden host is
  `hidden`, keeps its buffer, and is skipped by the fit addon until activated.
- Idle timeout duration and the maximum number of terminals are server settings;
  the UI does not display the duration or the number.
- Reconnect is manual only and always starts a new shell. This is a product
  decision recorded here; the brief requires the copy, not the absence of
  retries.
- Target labels are server-supplied short names ("Local shell", "ssh devbox").
  They are inserted as text, not HTML.
- Product name "Web terminal" and the page title pattern are placeholders.
- The app targets current Chrome and Firefox on the user's laptop. `<dialog>`,
  `ResizeObserver`, `color-scheme`, and `100dvh` are assumed.
- Browser paste into the terminal uses xterm's own paste path; the Paste dialog
  is the explicit fallback and always available over plain HTTP.
