# Contract — HTTP surface

Contract ID: **IF-0002**. Implemented by MOD-0005 `views.py`. Consumed by a
browser and by `curl` during verification.

All responses include `Cache-Control: no-store` for HTML and JSON,
`X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`.
No HSTS is sent on plain HTTP; on TLS it is omitted too, because the
certificate is self-signed and pinning is the user's choice.

## 1. Routes

| Method | Path | Auth required | Success | Failure |
|---|---|---|---|---|
| `GET` | `/` | cookie | `200` console HTML | `302 → /login`; `403` off-list; `400` bad `Host` |
| `GET` | `/settings` | cookie | `200` the same console document with the Settings page visible and the console `inert` | `302 → /login`; `403` off-list; `400` bad `Host` |
| `GET` | `/login` | none (allowlist + `Host` still apply) | `200` form | `302 → /` if already authenticated; `403`; `400` |
| `POST` | `/login` | none | `303 → /`, sets cookie | `401` wrong password; `429` throttled with `Retry-After`; `400` bad `Host` or bad `Origin`; `403` off-list |
| `GET` | `/api/capacity` | cookie | `200` JSON `{"max":N,"used":N,"full":bool}` | `302 → /login`; `403`; `400` |
| `GET` | `/static/<path>` | none | `200` asset | `403`; `404` |
| `GET` | `/ws/<target_id>` | cookie + `Origin` + capacity | `101` then the WS protocol | `403` off-list; `401` no/invalid cookie; `404` unknown target; `503` full; `400` bad `Host`/`Origin`; `400` an HTTP request that is not an upgrade |

Rules that are not negotiable:

- The allowlist check runs on **every** route, including `/login` and
  `/static`. There is no unauthenticated exemption from the IP check.
- The exemption from the *cookie* check is by **endpoint name**, a fixed set
  `{login, static}`, never by path prefix. A new route is authenticated by
  default.
- `/settings` is a second URL for the console document, not a second page. It
  carries the page-view flag that the template uses to render the Settings page
  already visible and the console `inert`, so a reload or a bookmark lands on
  the page without a flash. The console's in-place link never fetches it; it
  pushes the URL with `history.pushState`, which is why no session is lost.
- An unauthenticated `GET /settings` is `302 → /login` like `/`. A successful
  login always returns to `/`, not to the page that was originally requested;
  the user clicks `Settings` again. No `next` parameter exists.
- The capacity check **and the reservation** both happen in the gate for the
  WS endpoint, before the upgrade. A full server never sends `101`: the client
  gets `503`. The reservation is what bounds concurrent forks; there is no
  reserve-then-upgrade race to handle.
- A plain HTTP `GET` to a WS route (no `Upgrade` header) is `400` and reserves
  nothing.
- No redirect on a WS request. A browser cannot follow one usefully; return
  `401`/`403`/`503` instead.

## 2. Login form

`GET /login` renders one form:

```html
<form method="post" action="/login" autocomplete="on">
  <label for="password">Password</label>
  <input id="password" name="password" type="password" required
         autocomplete="current-password" autofocus>
  <button type="submit">Sign in</button>
</form>
```

- No CSRF token. The form changes no state that another site could exploit
  (there is one account), and it is protected by `SameSite=Strict`, the
  `Origin` check, and the allowlist. This is a deliberate, documented gap, not
  an omission.
- The password field has no placeholder and no `maxlength`.
- The form is a real `<form method="post" action="/login">`. The page intercepts
  the submit, sends the POST itself with `redirect: "manual"`, and renders the
  state from the response **status**. The body is ignored and the password never
  round-trips through the server: the field's value stays in the DOM.
  - `401` → wrong password, field keeps its value, selected, focus back in it.
  - `429` → throttled: read `Retry-After` (seconds), fall back to 30, count down
    in place. Disable the field, the Show toggle, and the button; move focus to
    the error once.
  - `403` → the request was refused before authentication (the client-IP
    allowlist). Show the server-error copy, `Something went wrong. Try again.`,
    and never claim the password was wrong; the owner can see the 403 in the log.
  - `5xx` or a rejected fetch → the server-error or network string, field
    re-enabled and focused with its value intact.
  - `303` with `redirect: "manual"` surfaces as an opaque redirect, which the
    page treats as success and follows with `location.assign("/")`. It does not
    re-fetch the console page through `fetch`.
- Without JavaScript the form still posts. The server answers `401` or `429`
  with a short plain-text body and no inline state; that is the documented
  degradation, not a broken page.
- The throttle is checked **before** `check_password_hash`, so a refused attempt
  costs no CPU. Every unthrottled failure is padded to a 300 ms floor
  (REQ-AUTH-002). The window is fixed at 60 s (REQ-AUTH-007), so the worst
  self-inflicted wait is 60 s and there is no permanent lockout and no operator
  unlock step.
- A successful `POST` sets the cookie on the `303` response. The page follows it
  with a normal navigation; the fetch is not the mechanism that grants access,
  it only reports the status.

## 3. Session cookie

| Attribute | Value |
|---|---|
| Name | `wt_session` |
| Value | Flask signed session containing `{"exp": <unix seconds>, "pw": <16 hex chars>}` |
| `pw` | First 16 hex characters of SHA-256 over `password_hash`; changing the password invalidates every cookie |
| `HttpOnly` | yes |
| `SameSite` | `Strict` |
| `Secure` | yes if and only if the transport is TLS |
| `Path` | `/` |
| Expiry header | Flask emits `Expires` for a permanent session; the `exp` claim is authoritative and is checked on every request |
| Expiry model | absolute from issue. Flask's `SESSION_REFRESH_EACH_REQUEST` is set `False` so an active tab cannot extend it |

A closed terminal socket does not extend or shorten the cookie: the WS is
authorized once, at the handshake.

## 4. Capacity probe

The browser cannot read the status of a refused WebSocket upgrade, so the page
learns about the limit over HTTP before opening the socket.

`GET /api/capacity` →

```json
{"max": 4, "used": 3, "full": false}
```

- `used` counts reserved slots, including a slot reserved for a socket whose
  upgrade has not completed. Since the gate reserves before the upgrade, `full`
  and the `503` can never disagree.
- `used` is **process-wide**: one number for every page and every browser
  window. A page cannot tell its own share from it, so the UI never prints
  "3 of 8".
- The probe is a **hint, never a gate**. It is fetched on page load, after a
  session ends, and when the page is about to open a tab. It is never polled, and
  it can be stale in both directions: another tab may have closed after the
  snapshot, or another page may have taken a slot since.
- The socket is the authority. Tab activation re-probes once and then opens the
  socket regardless; a refusal is classified by a second probe. A stale `full`
  must never stop the user for good, and a cached `full` must never be trusted.
- The probe is authenticated with the same cookie. A `302` to `/login` means the
  sign-in expired: request it with `redirect: "manual"` and treat that response
  as "sign-in expired". **Do not navigate** — that would kill every open shell.
  Disable the page's new-tab control, keep the running sessions, and tell the
  user to reload.
- `Retry-After: 5` on the `503` is unreadable by a browser: it cannot see the
  status or the headers of a refused upgrade. The header exists for `curl` and
  for the log. Pacing the page's retry is the page's own rule.

## 5. Static assets

| Path | File | Source |
|---|---|---|
| `/static/app.css` | Tokens and layout, per `ui/guidelines.md` | written in this project |
| `/static/app.js` | Console + login behaviour | written in this project |
| `/static/vendor/xterm.js` | xterm.js 6.0.0 UMD | `@xterm/xterm@6.0.0/lib/xterm.js` |
| `/static/vendor/xterm.css` | xterm.js 6.0.0 CSS | `@xterm/xterm@6.0.0/css/xterm.css` |
| `/static/vendor/addon-fit.js` | fit addon 0.11.0 UMD | `@xterm/addon-fit@0.11.0/lib/addon-fit.js` |
| `/static/vendor/LICENSE.xterm` | MIT licence | core tarball |
| `/static/vendor/LICENSE.addon-fit` | MIT licence | addon tarball |

No file is fetched from a network at runtime (REQ-OPS-003). No source map is
served.

## 6. Error bodies

| Status | Body | When |
|---|---|---|
| `400` | `plain text: bad host` | `Host` not in `allowed_hosts`; or WS `Origin` missing or mismatched; or a non-upgrade request to the WS route |
| `401` | `text/plain: wrong password`, or `text/plain: unauthorized` on the WS route | wrong password; no/invalid cookie on `POST`, or on the WS route |
| `302` | `Location: /login` | no/expired cookie on a `GET` HTML route |
| `403` | `plain text: forbidden` | peer address outside `[allow].clients` |
| `404` | `plain text: no such target` | WS target id not in config |
| `429` | login HTML with the countdown state + `Retry-After: <seconds>` | 5 failures from one client within 60 s (REQ-AUTH-007) |
| `503` | `plain text: max sessions reached` + `Retry-After: 5` | capacity full at the pre-upgrade check |

Error bodies never echo a target id, a header value, or a path back into HTML.
The console inserts every server-supplied string with `textContent`.
