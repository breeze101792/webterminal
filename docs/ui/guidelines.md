# Web terminal — UI guidelines

Standing rulebook for the two screens. Every value in `login.md` and `console.md`
comes from this file. [mockup/index.html](mockup/index.html) is a one-file
demonstration of the assembled screens at 1280 × 800 and 900 × 800; it is not a
second source of truth.

Product: a single-user web terminal served from a Linux box to the user's own
laptop over LAN/VPN. Vanilla HTML, CSS, and JS. xterm.js 6.0.0 UMD plus
addon-fit 0.11.0, both vendored under `lib/` and `css/`.

Related specs: [login](login.md) · [console](console.md) · [index](README.md)

---

## 1. Design stance

- **The terminal is the product.** Chrome is a thin frame: one header row, no
  card around the terminal, no gradients, no decorative illustrations.
- **Dark only.** A terminal in a dim room is the likely use, and the ANSI palette
  is authored for a dark background. A light theme would need a second ANSI
  palette and a second contrast audit; it is deliberately not shipped and there
  is no theme switch.
- **The UI never impersonates the shell.** Connection state, errors, and
  reconnects live in the page's own surfaces. Page text is never written into
  the terminal buffer.
- **One accent.** Cyan is the only accent. Green, amber, and red are reserved for
  connection state and errors. They always appear with a word, never alone.
- **Quiet surfaces, precise edges.** Contrast comes from type, 1 px lines, and
  spacing, not from glows or large filled areas.

---

## 2. Colour tokens

All tokens live in one `:root` block. No hex value may appear outside it. The
xterm theme object is built by reading these custom properties at startup, so it
duplicates no values.

`color-scheme: dark` is set on `:root` so native controls (select dropdown,
scrollbars) render dark.

### 2.1 Surfaces and lines

| Token | Hex | Use | Separation or contrast |
|---|---|---|---|
| `--bg` | `#0B0F14` | Page and terminal background | reference |
| `--surface` | `#111821` | Header, end bar, panels, login card | 1.08:1 vs `--bg` — region fill, not text |
| `--surface-2` | `#18212C` | Inputs, selects, secondary buttons | 1.18:1 vs `--bg` — control fill |
| `--surface-3` | `#1F2A36` | Hover fill for controls, toast | 1.32:1 vs `--bg` |
| `--overlay` | `rgba(5, 8, 12, 0.72)` | Scrim behind panels and dialogs | dims, not text; composite over `--bg` is ≈ `#070A0E` |
| `--border` | `#2A3542` | Hairline dividers, card edge, button border | 1.43:1 on `--surface` — decorative only |
| `--border-control` | `#617083` | Input and select boundary | **3.53:1** on `--surface`, **3.21:1** on `--surface-2`, **3.80:1** on `--bg` |
| `--warning-bg` | `#2A2113` | Cleartext note and badge fill | 1.13:1 vs `--surface` — tint, identified by border and text |
| `--warning-border` | `#8A6A28` | Cleartext badge edge | **3.55:1** on `--surface`, **3.15:1** on `--warning-bg` |
| `--danger-bg` | `#2E1A1B` | Destructive fill; unused since the Disconnect control was removed | 1.09:1 vs `--surface` — tint only |

`--border-control` exists because the control fill differs from the page by only
1.18:1. The boundary carries the 3:1 non-text contrast required to identify an
input, so it is deliberately brighter than the decorative border. `--overlay` is
the only non-hex colour token: it must be translucent to dim what is behind it,
and it is never used for text.

### 2.2 Text, accent, and state

Normal text needs 4.5:1; large text (≥18.66 px bold or ≥24 px) needs 3:1. Every
text token below passes AA at 12 px and above on every surface where it is used.

| Token | Hex | Use | on `--bg` | on `--surface` | on `--surface-2` | on `--surface-3` |
|---|---|---|---|---|---|---|
| `--text` | `#E6EDF3` | Body, headings, button labels on dark | 16.27 | 15.11 | 13.75 | 12.32 |
| `--text-muted` | `#A8B4C0` | Secondary text, panel body, labels | 9.11 | 8.46 | 7.70 | 6.90 |
| `--text-faint` | `#8593A2` | Origin line, metadata, Closed dot | 6.12 | 5.69 | 5.18 | 4.64 |
| `--text-disabled` | `#6F7C8A` | Disabled control text | 4.51 | 4.19 | 3.81 | 3.41 |
| `--accent` | `#6FD8E8` | Primary button fill, mark, progress | 11.59 | 10.76 | 9.80 | 8.78 |
| `--accent-hover` | `#8DE4F0` | Primary button hover | 13.26 | 12.32 | 11.21 | 10.04 |
| `--accent-active` | `#52C3D4` | Primary button active | 9.26 | 8.60 | 7.82 | 7.01 |
| `--accent-ink` | `#062126` | Text and icons on accent fill | — | — | — | — |
| `--success` | `#6EE787` | Connected dot, success icon | 12.30 | 11.43 | 10.40 | 9.32 |
| `--warning` | `#E9C46A` | Connecting dot, cleartext text | 11.50 | 10.68 | 9.72 | 8.71 |
| `--danger` | `#FF8A80` | Failed dot, error text | 8.42 | 7.82 | 7.12 | 6.38 |
| `--focus` | `#A5EFFA` | Focus ring | 14.94 | 13.88 | 12.63 | 11.32 |

Additional guaranteed pairs:

| Pair | Ratio |
|---|---|
| `--accent-ink` `#062126` on `--accent` `#6FD8E8` | **10.10** |
| `--accent-ink` on `--accent-hover` | 11.56 |
| `--accent-ink` on `--accent-active` | 8.07 |
| `--warning` `#E9C46A` on `--warning-bg` `#2A2113` | **9.48** |
| `--text-muted` on `--warning-bg` | 7.51 |
| `--danger` `#FF8A80` on `--danger-bg` `#2E1A1B` | **7.19** |
| `--text-disabled` on `--surface-2` | 3.81 (disabled text is exempt from 1.4.3; kept ≥3:1) |

Status is never colour-only. The dot is decoration; the word is the signal.

| State | Dot token | Text (verbatim) |
|---|---|---|
| Connecting | `--warning` | `Connecting…` |
| Connected | `--success` | `Connected` |
| Reconnecting | `--warning` | `Reconnecting…` |
| Closed | `--text-faint` | `Closed` |
| Failed | `--danger` | `Failed` |

### 2.3 Terminal palette

The terminal background is the page background, so the terminal is not a card.
The UI accent, success, warning, and danger hues are deliberately close to ANSI
cyan, green, yellow, and red. The two palettes agree in hue without sharing
tokens: ANSI tokens are never used for chrome, and UI tokens are never used for
shell output.

| Theme key | Hex | Contrast on `#0B0F14` |
|---|---|---|
| `background` (`--term-bg`) | `#0B0F14` | reference |
| `foreground` (`--term-fg`) | `#E6EDF3` | **16.27** |
| `cursor` (`--term-cursor`) | `#6FD8E8` | **11.59** |
| `cursorAccent` (`--term-bg`) | `#0B0F14` | 11.59 on the cursor block |
| `selectionBackground` (`--term-selection`) | `#3E6879` | **3.17** vs background |
| `selectionForeground` (`--term-selection-fg`) | `#F0F6FC` | **5.57** on selection |
| `selectionInactiveBackground` (`--term-selection-inactive`) | `#2C4652` | 1.93 vs background |
| `black` | `#708090` | 4.74 |
| `red` | `#FF7B72` | 7.62 |
| `green` | `#7EE787` | 12.51 |
| `yellow` | `#E3B341` | 9.88 |
| `blue` | `#79C0FF` | 9.88 |
| `magenta` | `#D2A8FF` | 9.87 |
| `cyan` | `#76E3EA` | 12.76 |
| `white` | `#D5DEE8` | 14.13 |
| `brightBlack` | `#8A97A5` | 6.45 |
| `brightRed` | `#FFA198` | 9.89 |
| `brightGreen` | `#B3F5BC` | 15.29 |
| `brightYellow` | `#F2CC60` | 12.43 |
| `brightBlue` | `#A5D6FF` | 12.50 |
| `brightMagenta` | `#E2C5FF` | 12.51 |
| `brightCyan` | `#A5F3FC` | 15.40 |
| `brightWhite` | `#F0F6FC` | 17.66 |

Notes:

- ANSI black is the darkest slot at 4.74:1. All 16 ANSI colours pass AA on the
  terminal background. Programs own the colours they emit, and the 256-colour
  cube is not audited; the page cannot promise AA for arbitrary shell output.
- `selectionForeground` is forced to `#F0F6FC` so selected text stays AA on the
  selection fill. Without it, ANSI blue on the selection is 3.92:1 and ANSI black
  is 1.50:1.
- `minimumContrastRatio` is left at the xterm default (1). Setting 4.5 makes
  xterm rewrite the palette at render time and breaks agreement with these
  tokens.
- Colours 16–255 use xterm.js's built-in cube. Apps that use the 256-colour cube
  look standard, not themed. The 16-colour theme is the contract.

### 2.4 Colour rules

- Do: use `--text` for anything that must be read, `--text-muted` for second
  level, `--text-faint` only for metadata.
- Do: pair every state colour with its word.
- Don't: use pure black (`#000`) or pure white (`#FFF`).
- Don't: tint the page background with the accent, add glows, or use gradients.
  One exception: the tab strip's scroll-edge fade, a 16 px
  `linear-gradient(to right, var(--surface), transparent)` drawn on a side whose
  tabs are scrolled out of view. It signals truncated content, and it appears
  nowhere else.
- Don't: use an ANSI token for UI text, or a UI token for terminal output.
- Don't: add a new hex. Add a token here first, with its ratio.

---

## 3. Typography

No webfont is downloaded. The UI uses the system sans stack; the terminal uses a
monospace stack that exists on Linux, macOS, and Windows.

```css
--font-ui: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto,
           "Helvetica Neue", Arial, sans-serif;
--font-mono: "Cascadia Mono", "SFMono-Regular", Menlo, Consolas,
             "DejaVu Sans Mono", "Liberation Mono", monospace;
```

| Role | Size | Line height | Weight | Tracking |
|---|---|---|---|---|
| Login title | 28 px / 1.75 rem | 1.2 | 600 | 0 |
| Panel title | 22 px / 1.375 rem | 1.25 | 600 | 0 |
| Dialog title | 18 px / 1.125 rem | 1.3 | 600 | 0 |
| UI body / panel body | 14 px / 0.875 rem | 1.5 | 400 | 0 |
| Password input | 16 px / 1 rem | 1.4 | 400 | 0 |
| Button, label, header control, tab label | 13 px / 0.8125 rem | 1.2 | 500 | 0.01em |
| Badge, metadata | 12 px / 0.75 rem | 1.2 | 600 | 0.04em |
| Mono metadata (origin) | 12 px / 0.75 rem | 1.4 | 400 | 0 |

- The base UI size is 14 px. Nothing user-facing is smaller than 12 px.
- Headings and labels are sentence case. No `text-transform` anywhere; "Target"
  and "Cleartext" are written exactly as specified.
- Numeric alignment: use `font-variant-numeric: tabular-nums` for any counting
  text (rate-limit countdown).

Terminal type (xterm options):

| Option | Value | Why |
|---|---|---|
| `fontFamily` | `"Cascadia Mono", "SFMono-Regular", Menlo, Consolas, "DejaVu Sans Mono", "Liberation Mono", monospace` | No download; all monospaced |
| `fontSize` | `14` | Readable at 900 px; ~103 columns at 900 px |
| `lineHeight` | `1.3` | 18.2 px rows; room for descenders |
| `fontWeight` | `400` | |
| `fontWeightBold` | `700` | |
| `letterSpacing` | `0` | Cell width stays predictable |
| `drawBoldTextInBrightColors` | `true` | Standard terminal behaviour |
| `cursorStyle` | `block` | |
| `cursorInactiveStyle` | `outline` | Focus is visible even without the ring |
| `cursorBlink` | `true` normally, `false` under reduced motion | |
| `scrollback` | `5000` | |
| `allowProposedApi` | `false` | |
| `macOptionIsMeta` | `true` | Option acts as Meta for shell keybindings |

The terminal font is measured by xterm.js at startup. If the chosen family is
missing, the stack falls back to another monospace face; never substitute a
proportional font.

---

## 4. Spacing

Base unit 4 px. Use only these steps.

| Token | Value | Typical use |
|---|---|---|
| `--space-1` | 4 px | Icon-to-label gap, tight inline |
| `--space-2` | 8 px | Control inner gaps, error offset |
| `--space-3` | 12 px | Header gaps, panel actions |
| `--space-4` | 16 px | Page gutter, terminal side padding |
| `--space-5` | 20 px | Header padding, card section gap |
| `--space-6` | 24 px | Panel padding, stack gap |
| `--space-8` | 32 px | Login card padding, section gap |
| `--space-10` | 40 px | Login card top/bottom breathing room |
| `--space-12` | 48 px | Large separation (rare) |
| `--space-16` | 64 px | Not used by either screen |

- Header: 20 px horizontal (16 px at 900–1099), 12 px between groups, 8 px
  between buttons.
- Tab strip: 20 px horizontal (16 px at 900–1099), 8 px between the tablist,
  `New tab`, and the badge. Between tabs 2 px; tab padding 0 3 px 0 12 px; 6 px
  between a tab's marker, its label, and its close button.
- Session header: 20 px horizontal (16 px at 900–1099), 12 px between the state,
  the target name, and the action group, 8 px between action buttons.
- Terminal: 12 px top, 16 px sides, 16 px bottom. Padding belongs to the host;
  xterm mounts in a child that fills it.
- Login card: 32 px padding, fields separated by 20 px, label 4 px above input,
  error 8 px below input.

---

## 5. Radii, borders, shadows

| Token | Value | Use |
|---|---|---|
| `--radius-sm` | 4 px | Badge |
| `--radius-md` | 6 px | Buttons, inputs, selects, toast |
| `--radius-lg` | 10 px | Login card, panels, dialogs |
| `--radius-pill` | 999 px | Not used (badges are rectangular) |
| `--border-w` | 1 px | All borders |
| `--shadow-card` | `0 1px 2px rgba(0,0,0,.4), 0 16px 40px rgba(0,0,0,.45)` | Login card, panels, dialogs |
| `--shadow-bar` | `0 -8px 24px rgba(0,0,0,.25)` | End bar |
| `--shadow-toast` | `0 8px 24px rgba(0,0,0,.5)` | Toast |

- The terminal has no radius, border, or shadow. It is the page.
- A tab's top corners are 4 px (`--radius-sm`). Its bottom corners are square, so
  the tab sits on the strip's hairline without a gap.
- Focus rings use `outline`, never a shadow, so they are not clipped by
  `overflow: hidden`. The terminal frame is the one exception: its 2 px inset
  ring is a pseudo-element overlay, not a shadow.

---

## 6. Motion

| Token | Value | Use |
|---|---|---|
| `--motion-fast` | 120 ms | Hover, active, footer appear, toast |
| `--motion-base` | 180 ms | Panel and scrim appear |
| `--ease-out` | `cubic-bezier(0.2, 0.8, 0.2, 1)` | All entrances and colour changes |
| `--pulse-duration` | 1600 ms | Connecting / reconnecting dot |

- Allowed: colour changes, focus ring, 4 px rise + fade for a panel or the end
  bar, a 1.6 s opacity pulse on the connecting dot, the submit spinner.
- Never: animate terminal rows, scroll, status text, or layout width.
- `prefers-reduced-motion: reduce`:
  - transitions and animations become `1 ms`;
  - the connecting dot is static;
  - the spinner is hidden (the text alone says the state);
  - the end bar and panels appear without a rise;
  - `cursorBlink` is set to `false` at startup and when the media query changes.
- The reduced-motion preference is read with `matchMedia` and listened to; it is
  not a page-level toggle.

---

## 7. Layout

### 7.1 Breakpoints

| Range | Behaviour |
|---|---|
| 1100 px and up | Reference layout. Page gutter 20 px. Tab strip and session header 40 px each. |
| 900–1099 px | Compact. Page gutter 16 px, group gap 8 px, tab strip gap 8 px. Both header rows stay 40 px and one row each. |
| below 900 px | Not a supported product layout. It must not break, but no mobile design is promised. |

At 900 px the two header rows are budgeted separately, because only the tab
strip can overflow into a scroller.

| Row | Budget at 900 px |
|---|---|
| Tab strip | padding 32 + `New tab` 96 + cleartext badge 88 + gaps 24 = 240 fixed; the tablist scroller takes the remaining ~660 px. |
| Session header | padding 32 + status ~96 + target name ~120 + actions ~132 (Paste 64, Copy 64) + gaps 24 ≈ 404 px. |

Nothing in the page may scroll horizontally at 900 px except the tablist, which
scrolls inside its own 660 px box. A tab is never narrowed below 104 px to make
more fit; the strip scrolls instead.

### 7.2 Console shell

```
┌──────────────────────────────────────────────────────────────┐
│ [vim uart.c] [bash ~] [ssh bench-01] [+ New tab]    Cleartext │ 40
├──────────────────────────────────────────────────────────────┤
│ ● Connected   Target  ssh bench-01      [Paste] [Copy]         │ 40
├──────────────────────────────────────────────────────────────┤
│  xterm.js — fills the remaining viewport, scrolls internally │ 1fr
├──────────────────────────────────────────────────────────────┤
│ Target exited. Reconnect starts a new shell…      [Reconnect] │ auto, ≥56
└──────────────────────────────────────────────────────────────┘
```

- `height: 100dvh; display: grid; grid-template-rows: auto auto 1fr auto;`
  `overflow: hidden` on `html, body`.
- Row 1 is the tab strip: `--surface`, `min-height: 40px`, 1 px `--border`
  bottom. Row 2 is the slim session header: `--surface`, `min-height: 40px`,
  1 px `--border` bottom. It is absent when no tab is open.
- One tab is one PTY and one socket. The strip is the only place a session's
  existence is shown; the session header is the only place the active session's
  state, target, and actions are shown.
- The terminal host is the only scrolling region. `overscroll-behavior: contain`.
- The end bar belongs to the active tab and is absent until that tab's session
  ends, so the terminal gets the full height. When it appears, the host resizes
  and xterm re-fits.
- Below the terminal there is no page footer. The end bar is the only footer.

### 7.3 Login

```
                    ┌──────────────────────────┐
                    │ >_                       │
                    │ Web terminal             │
                    │ Sign in to open a shell… │
                    │ ┌ cleartext note ──────┐ │
                    │ Password      [Show]     │
                    │ [                    ]   │
                    │ error                    │
                    │ [       Sign in      ]   │
                    └──────────────────────────┘
                         http://192.168.1.20:8080
```

- Full viewport, `display: grid; place-items: center; padding: 24px`.
- Card width 384 px, `max-width: calc(100vw - 48px)`, `--surface`,
  `--border`, `--radius-lg`, `--shadow-card`, 32 px padding.
- The origin line sits 16 px below the card, mono 12 px, `--text-faint`,
  centred. It is the page's own origin, not a server-provided string.

### 7.4 Stacking order

| Layer | z-index |
|---|---|
| Header, end bar | 10 |
| Scrim | 20 |
| Centred panel | 21 |
| Dialog / native top layer | browser top layer |
| Toast | 120 |

---

## 8. Components

### 8.1 Button

Anatomy: label only (no icon-only buttons), optional 14 px leading icon, 4 px
gap. Heights: 32 px in the header and end bar; 40 px for the login primary.
Padding: 0 12 px (0 16 px for the login primary). Radius 6 px. Font 13/500
(login primary 14/600). No uppercase.

| Variant | Default | Hover | Active | Disabled |
|---|---|---|---|---|
| Primary | fill `--accent`, text `--accent-ink` | `--accent-hover` | `--accent-active` | fill `--surface-2`, text `--text-disabled` |
| Secondary | fill `--surface-2`, text `--text`, border `--border` | fill `--surface-3`, border `--border-control` | fill `--surface` | fill `--surface`, text `--text-disabled`, border `--border` |
| Ghost | transparent, text `--text-muted` | fill `--surface-2`, text `--text` | fill `--surface-3` | text `--text-disabled` |
| Danger | transparent, text `--danger` | fill `--danger-bg`, text `--danger` | fill `--danger-bg`, text `--danger` | text `--text-disabled` |

- The Danger variant is currently unused: no product control is destructive, so
  the board does not draw it. It stays in the system because `--danger` and
  `--danger-bg` already exist for error text and failure states.
- Every button is `type="button"` unless it is the login submit, which is
  `type="submit"`.
- Focus-visible: `outline: 2px solid var(--focus); outline-offset: 2px`.
- Disabled: real `disabled` attribute, `cursor: not-allowed`, no opacity change.
  Disabled text is not a substitute for an explanation; see the screen specs.
- Busy: the label changes (`Signing in…`), `aria-disabled="true"` is set (not the
  `disabled` attribute, so focus stays on the button), the click handler ignores
  repeat submits, `aria-busy` is set on the form, and a 14 px spinner precedes
  the label (hidden under reduced motion). The button width does not change.
  Busy fill is `--surface-2` with `--text-muted` text (7.70:1), not the disabled
  colour, because the process is active.
- Pressing Space or Enter activates the focused button; never bind a global
  letter key.
- Unavailable with a reason: `aria-disabled="true"` and no `disabled` attribute,
  so the button keeps focus; a click or Enter shows the reason as a toast
  instead of acting. Used only by `New tab` at the session cap. Every other
  unavailable control uses the real `disabled` attribute.

Contrast: primary text 10.10 on accent, 11.56 on hover, 8.07 on active;
secondary text 13.75 on `--surface-2`; ghost text 8.46 on `--surface`; danger text
7.82 on `--surface` (error and failure text; no danger button ships).

### 8.2 Text input (password)

| Property | Value |
|---|---|
| Height | 40 px |
| Fill | `--surface-2` |
| Border | 1 px `--border-control` |
| Radius | 6 px |
| Padding | 0 12 px, right 64 px when the Show toggle is present |
| Text | 16 px `--text` |
| Placeholder | none for the password field |
| Label | 13/500 `--text`, 4 px above the field |

States:

| State | Change |
|---|---|
| Default | as above |
| Hover | no colour change; the boundary is already at 3:1 |
| Focus-visible | outline 2 px `--focus`, offset 2 px; border stays `--border-control` |
| Invalid | border `--danger`; error text below; `aria-invalid="true"` |
| Disabled | fill `--surface`, text `--text-disabled`, border `--border` |
| Read-only (submitting) | fill `--surface-2`, text `--text`, border `--border`; `readonly` |

The Show/Hide control is a 32 px ghost button inside the field, right 4 px,
font 12/500, `aria-pressed`. It never submits the form. Its focus ring is drawn
inside the field.

### 8.3 Select (target picker)

- One place in the product: the `New tab` dialog, where it picks the target of
  the tab that is about to open. There is no target select in the header and no
  way to change a tab's target.
- Native `<select>`, `appearance: none`, height 32 px, full dialog width (420 px
  minus 24 px padding each side), fill `--surface-2`, border `--border-control`,
  radius 6 px, text 13/500 `--text`, padding 0 32 px 0 8 px.
- The chevron is a CSS-drawn 6 px square rotated 45°, `--text-muted`, in a
  wrapper's `::after`; no image or font glyph.
- The visible label "Target" is a `<label for>` to the left, 13/500
  `--text-muted`. If it must be hidden at narrow widths, use a visually hidden
  class, not `display: none`, so the control keeps its name.
- The native dropdown uses the OS palette; `color-scheme: dark` is the only
  styling attempt. Never fake a listbox.
- Long labels truncate in the closed control. The full label is in the select's
  `title` and in the accessible name's option text.
- Disabled: fill `--surface`, text `--text-disabled`, border `--border`. The
  `New tab` dialog never disables it, even with one target.

### 8.4 Badge (cleartext)

- Height 22 px, padding 0 8 px, radius 4 px.
- Fill `--warning-bg`, border 1 px `--warning-border`, text `--warning`, 12/600,
  letter-spacing 0.04em, sentence case: `Cleartext`.
- A 12 px open-lock inline SVG sits before the text, `aria-hidden="true"`.
- The visible word is the signal. A visually hidden sentence follows:
  `This page is served over plain HTTP. Traffic is not encrypted.`
- The badge has no hover or focus state and is not interactive. It is shown
  only when `location.protocol === "http:"`.

**Cleartext note (login only)**

- Full card width; fill `--warning-bg`; 3 px left border `--warning`; radius
  `--radius-md`; padding 8 px 12 px; 14 px warning icon at `--warning`.
- First sentence 13/600 `--warning`; remainder 13/400 `--text-muted`. One
  sentence is always visible; never a tooltip. Not rendered on HTTPS.

### 8.5 Status indicator

- 8 px dot, 1 px gap of air, 8 px to the label. Label 13/500 `--text`.
- Dot colours from §2.2. The label is always present.
- Container: `role="status" aria-live="polite" aria-atomic="true"`.
- Connecting and reconnecting dot: 1.6 s opacity pulse (0.45 ↔ 1), stopped under
  reduced motion. No other status animation.

### 8.6 Centred panel (empty, connecting, limit, failed)

- Scrim: `--overlay`, covers the terminal area only. Both header rows stay
  legible. The empty-state panel has no scrim because nothing is behind it.
- Panel: max-width 400 px, `width: calc(100% - 48px)`, fill `--surface`, border
  1 px `--border`, radius 10 px, padding 24 px, `--shadow-card`.
- Anatomy: optional 22/600 title, 14/400 `--text-muted` body (1.5 line-height),
  action row 16 px below, right-aligned. The connecting variant is a compact
  row: 18 px spinner + 14/500 `--text` sentence + `Cancel` below.
- Entrance: fade + 4 px rise over `--motion-base`; none under reduced motion.
- A failed panel is `role="alert"` with `aria-labelledby` and
  `aria-describedby`; it takes focus on the heading. A connecting panel is
  `role="status"` (polite).
- Panels are not modal; the header stays usable. Only one panel is visible.
- The empty-state variant has no scrim, no button, and no live region. Its copy
  is `No open tabs` and `Open a tab to start a shell on a target.` It appears
  only when the tab count is zero.

### 8.7 Dialog

- Native `<dialog>` with `showModal()`, styled `::backdrop { background:
  var(--overlay); }`, panel styles as §8.6, width 420 px.
- Anatomy: 18/600 title, 14/400 `--text-muted` body, action row. The safe action
  (`Cancel`) is left of the destructive or confirming action and receives the
  default focus.
- Escape cancels through the dialog's `cancel` event; the page does not add a
  key handler. Focus returns to the control that opened the dialog.
- Default focus is `Cancel` for the New tab dialog, and the textarea for Paste.
  `Cancel` closes any dialog without acting.
- The Paste dialog adds a 120 px mono textarea with a 13/500 label and a 12/400
  `--text-muted` hint. The `New tab` dialog adds one `Target` select (§8.3) and
  is 420 px wide like the others.
- The confirming action uses the primary fill and names itself (`Open tab`,
  `Send to terminal`). `Cancel` is secondary. Never a red filled button; red is
  reserved for failures.
- Dialogs used: New tab, Paste. There is no Switch target dialog (a tab's target
  is fixed for its life) and no Disconnect dialog (closing the tab ends the
  session).

### 8.8 End bar

- Fill `--surface`, 1 px `--border` top, `--shadow-bar`, min-height 56 px,
  padding 12 px 20 px (16 px at 900–1099).
- Layout: a text column (title 13/600 `--text`; detail 13/400 `--text-muted`,
  max 70 ch) and a primary `Reconnect` button pushed right. Wraps without
  horizontal scroll.
- The text column is `role="status" aria-live="polite"`; the button sits outside
  the live region so it is not re-announced. The button points at the detail with
  `aria-describedby`.
- Receives focus on the Reconnect button when it appears; the terminal buffer is
  still readable with the mouse and by using the focus chord to return to it.
- Entrance: 4 px rise + fade over `--motion-fast`; none under reduced motion.

### 8.9 Toast

- Bottom centre, 16 px above the end bar or viewport bottom, max 420 px, fill
  `--surface-3`, border 1 px `--border`, radius 6 px, padding 8 px 12 px, text
  13/400 `--text`, `--shadow-toast`.
- `role="status"`, polite. One at a time; a new message replaces the old.
- Visible 2.5 s then fades out (no fade under reduced motion).
- Copy is exact and short; see the console spec.

### 8.10 Terminal frame

- The xterm mount fills the host inside the 12/16 px padding. Background
  `--term-bg`, no border, no radius.
- Focus-visible: the host gets a 2 px inset ring in `--accent` while focus is
  inside it. Draw it as a `pointer-events: none` overlay above the xterm canvas
  (for example `host::after`); a `box-shadow` on the host is painted over by
  xterm's opaque background. The cursor also changes from outline to block.
  Both remain under reduced motion (a solid cursor, no blink).
- `scrollbar-width: thin; scrollbar-color: var(--border-control) var(--term-bg)`
  on the terminal host as a fallback for the xterm scrollbar.
- The host owns `overscroll-behavior: contain`. The page itself never scrolls in
  the console layout.
- The host is the `role="tabpanel"` for the active tab, with `aria-labelledby`
  pointing at the active tab's id. xterm's own textarea is its focusable content.

### 8.11 Tab and tab strip

One tab is one PTY and one WebSocket. A tab's target is fixed for its life.

Roles: the scroller is `role="tablist"` with the accessible name `Open tabs`;
each tab is `role="tab"` with `aria-selected="true"` on the active one only and
`aria-controls` pointing at the one terminal panel id; the terminal host is the
single `role="tabpanel"`. The tablist is one tab stop in the page (roving
tabindex), not one stop per tab.

Anatomy, left to right: state marker (0–6 px), label, close button. Height 40 px,
min-width 104 px, max-width 200 px, padding 0 3 px 0 12 px, gap 6 px, top corners
4 px (`--radius-sm`), square bottom corners, 2 px between tabs. Label 13/500,
tracking 0.01em, one line, `max-width: 140px` with `text-overflow: ellipsis`.

Label: the program title from `term.onTitleChange` (OSC 0/2) when the program
sets one, else the target label. Inserted with `textContent`, never HTML —
program titles are untrusted text from the shell. The `title` attribute carries
the untruncated label.

| State | Fill | Label | Marker |
|---|---|---|---|
| Inactive | transparent | `--text-muted` 8.46 on `--surface` | none |
| Inactive, hover | `--surface-2` | `--text` 13.75 on `--surface-2` | none |
| Active | `--surface-3` | `--text` 12.32 on `--surface-3` | none |
| Focus-visible | as its state | as its state | none |
| Connecting / reconnecting | as its state | as its state | 6 px dot `--warning` 10.68, 1.6 s pulse |
| Failed | as its state | as its state | 6 px dot `--danger` 7.82, static |
| Ended | as its state | `--text-faint` 5.69 on `--surface`, 4.64 on `--surface-3` | 6 px hollow ring, 1 px `--text-faint` |

- The active tab carries a 2 px `--accent` bar across its top edge, full width
  (10.76 on `--surface`). The bar marks position; it is not a state.
- Focus-visible on a tab: `outline: 2px solid var(--focus); outline-offset: -2px`
  so the scroll box cannot clip the ring (13.88 on `--surface`).
- The marker sits before the label with the tab's 6 px gap. A tab's accessible
  name adds the state word when a marker is present: `ssh bench-01, connecting`,
  `ssh bench-01, closed`. Without a marker the name is the label alone.
- A hidden tab's marker is the only visual state cue. The state word lives in
  the tab's accessible name and, once the tab is active, in the session header.
  This is the one place a state leans on a shape plus a colour; it is stated
  rather than hidden.
- No tab state animates except the busy dot's pulse, which stops under reduced
  motion.

**Close button.** 24 × 24 px hit area, 10 px glyph (two 1.5 px strokes), radius
4 px, glyph `--text-faint` 5.69 on `--surface` (non-text, ≥ 3:1). Hover and
active: glyph `--text`, no fill change, because the tab already shows the hover.
Focus-visible: 2 px `--focus` ring at offset −2. Accessible name `Close {label}`
(for example `Close ssh bench-01`), `type="button"`, `tabindex="-1"`: the tab
owns the roving focus and `Delete` closes it, so the button adds no tab stops
but stays reachable in a screen reader's button list.

Pressing it ends that session and removes the tab. There is no confirmation: the
scope is one tab, the name states it, and clearing a finished session needs none.
Closing a tab is the only way to end a session.

**Strip layout.** `[tablist][New tab][spacer][Cleartext badge]`, `min-height:
40px`, `--surface`, 1 px `--border` bottom, padding 20 px (16 px at 900–1099).

- `New tab` follows the tablist, outside the scroller, 8 px away. Secondary
  button, 32 px high, padding 0 12 px, a 12 px plus glyph (`aria-hidden="true"`)
  and the visible label `New tab`. The label is never dropped: no icon-only
  buttons.
- The cleartext badge is page-level and right-aligned after `margin-left: auto`.
  Nothing else in the strip is page-level.
- Overflow: the tablist is the only scroller —
  `overflow-x: auto; overflow-y: hidden; scrollbar-width: none;`
  `::-webkit-scrollbar { display: none }`. A 16 px edge fade (§2.4) appears on a
  side whose tabs are scrolled out of view. On activation the tab is brought in
  with `scrollIntoView({ inline: "nearest", block: "nearest" })`. Wheel over the
  strip scrolls it sideways. No scroll buttons.
- Roving tabindex: the active tab is `tabindex="0"`, all other tabs `-1`.

| Key | Action |
|---|---|
| `Tab` / `Shift+Tab` | Enters the strip on the active tab / leaves it. |
| `ArrowLeft` / `ArrowRight` | Focus and activate the previous / next tab; wraps at both ends. |
| `Home` / `End` | First / last tab. |
| `Enter` / `Space` | Activate the focused tab; no-op while arrows already activate. |
| `Delete` | Close the focused tab. Focus moves to the next tab, or the previous one if it was last. |

- Selection follows focus. Switching tabs costs nothing and hidden sockets stay
  open, so a two-step arrow-then-Enter model would only add a step.
- No live region announces a tab switch: an `aria-live` region that fires on
  every arrow key is noise. The newly active tab's state word is in the session
  header, which is the existing polite status region.
- At the cap `New tab` is `aria-disabled="true"` (§8.1), keeps focus, and says
  `Tab limit reached. Close a tab to open another.` — in its `title`, in the
  element its `aria-describedby` points at (so a keyboard user hears the reason
  on focus), and as a toast on activation. Never hidden: the reason must stay
  reachable. The cap comes from
  the capacity probe, and the probe is a hint, never a gate: activation always
  re-probes once, the socket is the authority, and a stale `full` must never stop
  the user for good. A `302` from the probe means the sign-in expired: disable
  `New tab` and set its description to
  `Your sign-in expired. Reload the page to sign in.` Do not navigate; that would
  kill every open shell.
- At 900 px the fixed items are `flex: 0 0 auto` and only the tablist shrinks and
  scrolls. No tab is dropped or narrowed below 104 px; both rows stay 40 px.

---

## 9. Keyboard and focus

The terminal owns the keyboard. While xterm has focus, every key goes to the
shell, including Tab, Escape, Ctrl+C, Ctrl+D, Ctrl+Z, and the function keys.
There are no single-letter page shortcuts and no `Ctrl+letter` page shortcuts.

The only global shortcut is one modifier chord that does not produce a typed
character. It never captures a bare letter, a digit, or a Ctrl+letter
combination; without the page handler xterm would send a control sequence, not
text.

| Chord | Action | Scope / condition |
|---|---|---|
| `Ctrl+Shift+Space` | Toggle focus between the terminal and the tab strip (focuses the active tab) | Console screen only; ignored while a dialog is open or no tab is open |
| `Escape` | Cancel the open dialog | Handled by the native `<dialog>` only; when no dialog is open it goes to the shell |
| `Shift+PageUp` / `Shift+PageDown` | Scroll the xterm scrollback | xterm.js default; not a page shortcut |

xterm.js-free implementation: one capture-phase listener on `document`:

```js
document.addEventListener("keydown", onGlobalKey, true);

function onGlobalKey(e) {
  if (e.defaultPrevented) return;
  if (document.querySelector("dialog[open]")) return;
  if (!e.ctrlKey || !e.shiftKey || e.altKey || e.metaKey) return;
  if (e.code !== "Space") return;
  /* focus the active tab, or term.focus() if focus is elsewhere */
  e.preventDefault();
  e.stopPropagation();
}
```

- Capture phase means xterm's textarea handler never sees the event.
- `event.code` makes the chord layout-independent.
- `preventDefault` runs only when an action is handled; otherwise the shell gets
  the key.
- No `attachCustomKeyEventHandler` and no xterm key API are used.
- The login screen registers no global handler.
- Dialog-scoped only: `Ctrl+Enter` in the Paste textarea sends the text. The
  terminal does not own the keyboard while the dialog is open, so this is not a
  global shortcut.
- The table also lists Escape and `Shift+PageUp` / `Shift+PageDown`, which are
  terminal or dialog behaviour, not page shortcuts.

Tab order in the live state: the tablist (one stop, on the active tab) →
`New tab` → Paste → Copy (only when a selection enables it) → the
terminal. Tab inside the terminal goes to the shell, so `Ctrl+Shift+Space` is the
documented way out. When the end bar appears, focus is already on `Reconnect`, so
Enter reconnects without a second shortcut. Arrow keys, `Home`, `End`, and
`Delete` act inside the tablist only; they are component keys, not page
shortcuts, and they are dead whenever focus is outside the strip.
Browser-reserved chords (Ctrl+W, Ctrl+T, Alt+Tab, F11, …) are out of the page's
reach and are not product shortcuts.

Focus rules:

- Focus ring is a 2 px `--focus` outline at 2 px offset on every focusable
  control; the terminal uses the 2 px inset accent ring.
- `<dialog>` traps focus natively; `Cancel` is the default focus for the two
  confirmations, and the textarea for Paste.
- Focus is never moved while the user is typing in the terminal, except when the
  active tab's session ends, and then it moves to `Reconnect`. A session that ends
  in a hidden tab moves nothing.
- After a successful connect, focus the terminal only if focus is still on the
  connecting panel or the page body.

---

## 10. Accessibility

- **Contrast**: every text pair is listed in §2.2 with its ratio; every pair used
  is ≥ 4.5:1 at normal size, except disabled text (exempt; still ≥ 3.41:1 on every
  surface). Control boundaries use `--border-control` at 3.21–3.80:1.
- **Non-text contrast**: focus ring 13.88:1 on `--surface`; terminal focus ring
  11.59:1 on `--term-bg`; input/select borders 3.21:1; status dots 5.69–12.30:1;
  cleartext badge border 3.15:1; tab marker 5.69–10.68:1 on `--surface`;
  active-tab bar 10.76:1; close glyph 5.69:1.
- **Tabs**: the tablist is one tab stop with a roving tabindex; `aria-selected`
  is set on the active tab only; every tab's accessible name carries its state
  word when it has a marker; the terminal is the panel, labelled by the active
  tab. Selection follows focus, so a keyboard user is never focused on a tab
  that is not shown.
- **Quiet background change**: a session that ends in a hidden tab moves no
  focus and makes no announcement. The ring marker and the tab's accessible name
  carry it, and the end bar and its live region appear only when that tab is
  activated.
- **Not colour-only**: every state pairs its dot with the words in §2.2; the
  cleartext badge is text + icon + hidden sentence; errors are icon + text; the
  selected target is text in the select.
- **Live regions**: connection state (`role="status"`), panel alerts
  (`role="alert"` once), the end-bar text column (`role="status"`), toast
  (`role="status"`). Terminal output is not announced by the page; xterm's own
  accessibility tree is out of scope.
- **Reduced motion**: §6. Connection transitions, spinner, dot pulse, footer
  rise, toast, and cursor blink all stop.
- **Labels**: every input has a visible `<label>`; buttons have visible labels;
  the cleartext detail is a visually hidden sentence, not a hover-only tooltip.
- **Zoom / reflow**: the AA checks above target 900 px and wider, per the product
  constraint. Reflow below 900 px is not promised.
- **Known limit**: text selection in xterm.js is pointer-driven. The Copy button
  only enables with a selection. A keyboard-only user cannot create a terminal
  selection; this is an xterm.js limitation, documented rather than hidden.

---

## 11. Do / Don't

**Do**

- Keep the terminal background identical to the page background.
- Use one accent and let state colours do the signalling, always with words.
- Keep both header rows at 40 px, one line each; let only the tablist scroll
  sideways.
- One tab is one session. Keep a hidden tab's socket and buffer alive and fit it
  again only when it is activated.
- Put page-level information (the cleartext badge, `New tab`) in the strip and
  per-session information (state word, target, actions) in the session header.
- Put a destructive or connection-ending action behind a confirm dialog, except
  the single tab's close button, whose name states its one-tab scope. There is no
  other way to end a session, so no other confirmation exists.
- Say "new shell" whenever a reconnect starts one. Sessions do not resume.
- Send the current rows and columns on connect and on every fit change.
- Test the page at 900 × 800 and 1280 × 800 with the browser at 100 % zoom.
- Test with `prefers-reduced-motion: reduce` and with a keyboard only.

**Don't**

- Don't call a reconnect a resume, restore, or continue.
- Don't print page-authored text into the terminal buffer.
- Don't duplicate the shell's or ssh's error text in a panel.
- Don't add a page shortcut on a printable key or a common Ctrl chord.
- Don't steal Escape or Tab while the terminal is focused.
- Don't animate the terminal, its rows, or its scroll position.
- Don't use colour alone for connection state, errors, or warnings.
- Don't use icon-only buttons, hover-only information, or placeholder-only
  labels.
- Don't build a tab strip as a wrapped row of buttons; it is a scrollable
  tablist with a roving tabindex.
- Don't print the session count, the cap, or the idle timeout as a number.
- Don't move focus or announce when a session ends in a hidden tab.
- Don't add a light theme, a theme switch, a sidebar, tabs for navigating
  screens, or decorative cards around the terminal.
- Don't style native select options; let the OS draw the dropdown.
- Don't introduce a new colour, radius, shadow, or duration outside the tokens.

---

## 12. Assumptions (cross-cutting)

Full list with owners in [README.md](README.md#assumptions). The values below
are invented because the product brief did not fix them:

- The product name shown in the UI is "Web terminal" (placeholder).
- Routes are `/login` and `/`.
- The close-code mapping (4000 idle, 4001 target exit) and the capacity signal
  for the 503 are backend contracts, not existing facts.
- The idle timeout duration is server-set and is not displayed.
- Reconnect is manual only; the page never opens a new shell on its own.
- Only the dark theme ships.
- The tab cap is `max_sessions` as reported by the capacity probe's `max`, and the
  number is never printed. The probe is a hint, never a gate: activation always
  re-probes once, the socket is the authority, and a stale `full` must never stop
  the user for good. A `302` means the sign-in expired; the page disables
  `New tab` with the description `Your sign-in expired. Reload the page to sign
  in.` and never navigates.
- The `New tab` dialog (a native select plus `Open tab`) is an invention. The
  brief fixed only that adding a tab picks a target and that the Switch-target
  dialog is gone.
- Tabs are append-only and in creation order: no drag, no reordering, no
  restore. A reload loses every tab; closing the browser tab ends every session.
- A tab's label box is fixed at 140 px, about 19 characters at 13/500. It
  keeps a 15-character bash title whole and truncates longer program titles with
  an ellipsis. A 140 px label makes a 185 px tab, inside the 200 px maximum.
- The tab strip needs no new colour token: `--surface` for the strip,
  `--surface-2` for hover, `--surface-3` for the active tab, `--accent` for the
  active-tab bar, `--text-faint` for the ended marker and label.
