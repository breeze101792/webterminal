# ADR-0004 — Plain HTTP by default, TLS when configured

Status: accepted. Date: 2026-11-27.

## Decision

The server serves plain HTTP when `server.certfile` and `server.keyfile` are
empty, and TLS when both are set. Everything else is identical. The session
cookie carries `Secure` if and only if the transport is TLS. The UI shows a
cleartext badge and a login note when the page is served over `http`.

The user's instruction was "1 and 3, default 3": support both, default to
plain.

## Why this needs an ADR at all

An allowlist of client addresses and a password are a perimeter, and plain HTTP
assumes the path inside the perimeter is safe. Those two assumptions conflict:
the device that can sniff or spoof traffic is usually already inside the
allowlist. So the default is less secure than it looks, and that has to be
written down rather than implied.

| Exposure on plain HTTP | Consequence |
|---|---|
| Login POST | Password readable by any on-path device |
| Session cookie | Copyable, giving session takeover until expiry |
| Terminal stream | Every command, every output, every password typed at an `ssh` or `sudo` prompt |
| JavaScript assets | Modifiable in transit, so the password can be exfiltrated despite all of the above being "only" an eavesdropper |
| `navigator.clipboard` | Unavailable (not a secure context), so copy/paste falls back to `execCommand` (REQ-UI-003) |

## Why default to it anyway

- The stated exposure is LAN or VPN only, and the user asked for it.
- A self-signed certificate needs a one-time trust exception per client
  browser, and an untrusted-cert warning is easy to click through — which trains
  exactly the habit that defeats TLS.
- The threat this design actually defends against is a stranger who reaches
  the port without being on the allowlist, or an off-list machine that finds
  the URL. Both plain and TLs stop that. Plain stops it as well as TLS does.

## Mitigations that ship with the default

| Mitigation | Effect |
|---|---|
| Cleartext badge in the console header and note on login | The mode is visible on every screen; it cannot be forgotten |
| One startup log line stating `transport=plain` or `transport=tls` | Visible in `journalctl` |
| `start.sh cert --host <ip>` | Makes TLS a two-command change: generate, set two keys |
| `Secure` flag derived, never configured | A half-configured mode is a startup error (V14), not a silently dropped cookie |
| No HSTS on plain | Nothing to clean up when TLS is turned on |

## Revisit when

- The host is reachable from a network with clients the user does not control
  (a café, a shared office VLAN, an untrusted VPN exit).
- The user starts typing `sudo` passwords through the web terminal.
- The terminal is used from a device that is not the user's own.
