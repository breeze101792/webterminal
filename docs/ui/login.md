# Login screen

Route: `/login`. File served on plain HTTP or HTTPS.
Traceability: tokens and components follow [guidelines.md](guidelines.md) §2–§8.
Demo: [mockup/index.html](mockup/index.html) §01.

## 1. Purpose

Collect the single password, show the cleartext warning before the password is
typed, and report wrong-password and rate-limit states inline without a page
reload. One user, one password, no username field.

## 2. Layout

```
┌──────────────────────────────────────────────────────────────┐
│                                                              │
│                 ┌────────────────────────────┐               │
│                 │ >_                         │               │
│                 │ Web terminal               │               │
│                 │ Sign in to open a shell on │               │
│                 │ this server.               │               │
│                 │ ┌ Cleartext connection ──┐ │               │
│                 │ │ …not encrypted.        │ │               │
│                 │ └────────────────────────┘ │               │
│                 │ Password          [Show]   │               │
│                 │ [                      ]   │               │
│                 │ error (when present)       │               │
│                 │ [       Sign in        ]   │               │
│                 └────────────────────────────┘               │
│                   http://192.168.1.20:8080                   │
└──────────────────────────────────────────────────────────────┘
```

- The screen is a grid with `place-items: center` and 24 px page padding.
- Card: 384 px wide, max `calc(100vw - 48px)`, `--surface`, 1 px `--border`,
  `--radius-lg`, `--shadow-card`, 32 px padding.
- The origin line is outside the card, 16 px below it, centred, 12 px mono,
  `--text-faint`. Content is `location.origin`.
- No header, footer, navigation, or theme switch on this screen.

## 3. Elements

Zones in DOM order: mark → title → subtitle → cleartext note → password field →
error → primary action → origin.

| Element | Spec |
|---|---|
| Mark | Prompt mark: `>` in 20 px `--font-mono` `--accent`, followed by a 9 × 2 px `--accent` cursor bar; `aria-hidden="true"` |
| Title `<h1>` | `Web terminal`; 28/1.2/600 `--text`; 8 px below the mark |
| Subtitle | 14/1.5 `--text-muted`; 8 px below the title: "Sign in to open a shell on this server." |
| Cleartext note | Full width, `--warning-bg`, 3 px left border `--warning`, radius `--radius-md`, padding 8 px 12 px; 20 px above the field group. Icon 14 px `--warning`. First sentence 13/600 `--warning`; second sentence 13/400 `--text-muted`. Not rendered at all on HTTPS. |
| Password label | `Password`; 13/500 `--text`; 4 px above the input; `<label for="password">` |
| Password input | §8.2; 40 px; `type="password"`; `name="password"`; `autocomplete="current-password"`; `autocapitalize="off"`; `spellcheck="false"`; required |
| Show toggle | 32 px ghost, 12/500 `--text-muted`, inside the field at right 4 px; visible `Show` / `Hide`; `aria-pressed`; `aria-label="Show password"` / `"Hide password"`; never submits |
| Error | 13/400 `--danger`, 8 px below the field, 14 px inline alert icon, `role="alert"` |
| Submit | Primary button, 40 px, full width, 14/600; `Sign in` |
| Origin | Mono 12/1.4 `--text-faint`; `location.origin`; 16 px below the card |

## 4. Copy (verbatim)

| Context | String |
|---|---|
| Page title | `Sign in — Web terminal` |
| Heading | `Web terminal` |
| Subtitle | `Sign in to open a shell on this server.` |
| Cleartext note | `Cleartext connection. The password and terminal traffic are not encrypted.` |
| Field label | `Password` |
| Show toggle | `Show` / `Hide` |
| Toggle accessible names | `Show password` / `Hide password` |
| Primary action | `Sign in` |
| Busy action | `Signing in…` |
| Empty-password error | `Enter the password.` |
| Wrong-password error | `Wrong password. Try again.` |
| Rate-limit error | `Too many attempts. Try again in {n} seconds.` (use `1 second` when n = 1) |
| Rate-limit default, no header | `Too many attempts. Try again later.` |
| Network error | `Cannot reach the server. Check the connection and try again.` |
| Server error (5xx) | `Something went wrong. Try again.` |
| Rate-limit cleared | `You can try again.` (polite status, visually hidden) |

Punctuation and the ellipsis in `Signing in…` are part of the strings. The page
never renders text supplied by the server; status codes choose the copy.

## 5. States

| State | Trigger | Field | Note | Error | Action | Focus |
|---|---|---|---|---|---|---|
| Idle | page load | enabled, empty, `autofocus` | as configured | absent | `Sign in`, enabled | password field |
| Submitting | valid submit | `readonly`, muted border | unchanged | absent | `Signing in…`, `aria-disabled="true"`, spinner, width fixed | stays on the button |
| Empty | submit with empty value | enabled, `aria-invalid` | unchanged | `Enter the password.` | enabled | password field |
| Wrong password | `401` | enabled, value kept, `aria-invalid` | unchanged | `Wrong password. Try again.` | enabled | password field, text selected |
| Rate limited | `429` | disabled for the wait | unchanged | countdown string; announced once | disabled | error message (tabindex −1) |
| Rate cleared | countdown reaches 0 | enabled | unchanged | removed | `Sign in`, enabled | password field |
| Network | fetch rejects | enabled, value kept | unchanged | network string | enabled | password field, text selected |
| Server error | `5xx` | enabled, value kept | unchanged | 5xx string | enabled | password field, text selected |
| Success | `2xx` | — | — | absent | — | navigate to `/` |

- Submitting keeps focus because the submit uses `aria-disabled`, not `disabled`.
  A repeat submit is ignored by a boolean flag.
- Rate limiting uses both the input and the Show toggle disabled, and the submit
  disabled. Disabling the focused button drops focus, so focus is moved to the
  error paragraph once (`tabindex="-1"`).
- The countdown is updated once per second. The error announces once
  (`role="alert"`); after the first render its live behaviour is turned off so
  screen readers are not interrupted every second. A separate visually hidden
  polite region announces `You can try again.` at zero.
- Wrong password keeps the typed value and selects it, so retyping is one action.
  It is never stored in `localStorage` or a URL.
- The Show toggle is available in idle, error, and success states. It is disabled
  while submitting and rate limited. Clicking it does not move focus out of it.

## 6. Behaviour

- The form is a real `<form method="post" action="/login">`. JS intercepts
  `submit`, sends a same-origin `fetch` with `URLSearchParams({ password })` and
  `redirect: "manual"`, and prevents the default. Without JS the form posts; the
  server answers `401`/`429` with a plain body. The inline states require JS.
- Status mapping: an opaque redirect (the `303`) → `location.assign("/")`; 401 →
  wrong password; 403 → `Something went wrong. Try again.` (never claim the
  password was wrong when the allowlist refused the device); 429 → rate limited;
  5xx → server error; other 4xx → server error. The body is ignored.
- Rate limit: read `Retry-After` as seconds. If missing or invalid, use 30 s and
  show the default string. Do not count down below zero; at zero remove the
  error, re-enable, announce, and focus the field.
- The cleartext note is shown when `location.protocol === "http:"`. Do not use
  `window.isSecureContext` (localhost reports secure on HTTP). On HTTPS the note
  is absent; there is no success badge for TLS.
- On success, set `document.title` to `Connecting — Web terminal` before the
  navigation so the tab does not flash the previous title.
- The page makes no API request on load. The only requests are the page itself
  and the login POST.

## 7. Keyboard

| Key | Action |
|---|---|
| `Tab` | Password → Show/Hide → Sign in → browser chrome. The cleartext note and origin are not focusable. |
| `Shift+Tab` | Reverse order. |
| `Enter` in the password field | Submit the form. |
| `Space` / `Enter` on a focused button | Activate it. |
| `Escape` | Does nothing on this screen. |

- No global shortcut is registered on login. No key is captured at `document`.
- Autofocus lands in the password field on load. Focus is never trapped.
- After an error, focus is in the password field with the value selected (or on
  the rate-limit message while the field is disabled).
- The Show toggle uses `aria-pressed`, so screen readers announce "pressed" /
  "not pressed" in addition to the visible label.

## 8. Responsive

- 384 px card at 1280 and at 900. The card shrinks only below 432 px viewport
  width, which is outside the product range.
- The page has no horizontal scrollbar at 900 px.
- Font sizes do not change at 900 px. At 200 % browser zoom the card is still
  centred; the page may scroll vertically only.

## 9. Accessibility

| Pair | Ratio |
|---|---|
| Title `--text` on card `--surface` | 15.11 |
| Subtitle / label `--text-muted` on `--surface` | 8.46 |
| Input text `--text` on `--surface-2` | 13.75 |
| Input border `--border-control` on `--surface-2` | 3.21 |
| Cleartext first sentence `--warning` on `--warning-bg` | 9.48 |
| Cleartext body `--text-muted` on `--warning-bg` | 7.51 |
| Cleartext border `--warning-border` on `--warning-bg` | 3.15 |
| Error `--danger` on `--surface` | 7.82 |
| Primary label `--accent-ink` on `--accent` | 10.10 |
| Focus ring `--focus` on `--surface` / `--surface-2` | 13.88 / 12.63 |
| Origin `--text-faint` on `--bg` | 6.12 |

- The cleartext note is plain text, not a tooltip or an icon-only warning. Its
  full sentence is always visible.
- The error is icon + text. The invalid field adds `aria-invalid`; colour is not
  the only cue.
- The rate-limit countdown uses tabular numerals so the text does not jitter.
- The card's border is decorative; the note and field boundaries carry the
  information at ≥ 3:1.

## 10. Assumptions

- The route `/login` and the page title are not specified by the brief; both are
  invented.
- The product name "Web terminal" is a placeholder.
- The server accepts a `POST /login` form with a `password` field and replies
  with status codes (204/302, 401, 429 with `Retry-After`, 5xx). The brief says
  one password but does not fix the transport.
- A 30 s fallback rate-limit wait is used when `Retry-After` is missing.
- The client-IP allowlist is enforced server-side and has no UI. A rejected
  address is not a login error; the server's response (for example a 403) is
  outside this screen's copy. If it returns 403, show `Something went wrong.
  Try again.`; do not claim the password was wrong.
- No username, remember-me, password reset, or theme switch exists.
