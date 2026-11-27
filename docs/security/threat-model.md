# Threat model

Scope: one user, one password, a client-IP allowlist, LAN or VPN only. The
attacker is anyone who can reach the port, on-list or off-list, plus anyone
on-path on the LAN.

## 1. Assets

| Asset | Why it matters |
|---|---|
| The password | Reused elsewhere, most likely |
| The session cookie | Full terminal access for up to `session_hours` |
| The terminal stream | Every command, every output, every prompt answer, including `sudo` and `ssh` passwords typed into it |
| The service user's SSH keys | Reach every host those keys reach, with agent forwarding if enabled |
| The host itself | The local shell target is a real shell on the server |

## 2. Attackers

| # | Attacker | Position | Can do |
|---|---|---|---|
| A1 | Off-list stranger | Reaches the port, not in `[allow].clients` | One `403`. No route, no hint, no password attempt |
| A2 | On-list stranger | Any machine inside the allowed CIDR, no password | Password guessing at scrypt speed; sees the login page |
| A3 | On-path sniffer | Same LAN or Wi-Fi, plain HTTP only | Read and modify everything in transit |
| A4 | Cross-site attacker | A web page the user visits while a session cookie exists | WebSocket upgrade with the cookie, if `SameSite`/`Origin` checks fail |
| A5 | Local user on the server | A shell account on the host | Read the config if permissions are wrong; kill the service |
| A6 | The user's own laptop | Stolen or unlocked | Everything, if the cookie is still valid |

## 3. Risks and controls

### RISK-0001 — Cleartext transport on plain HTTP

| | |
|---|---|
| Applies to | A3, A6; the default configuration |
| Control | The mode is chosen by config and shown on every screen: cleartext badge in the console header, note on login, one startup log line. `start.sh cert` makes TLS a two-command change |
| Residual | **Accepted by the user's decision** (ADR-0004). On a shared Wi-Fi with a common PSK, another client can decrypt traffic. A `sudo` password typed through the web terminal is exposed |
| Revisit | `ADR-0004` §Revisit when |

### RISK-0002 — Password guessing from an allowed address

| | |
|---|---|
| Applies to | A2 |
| Control | scrypt at Werkzeug's default cost; a 300 ms floor on every failure; a fixed-window throttle of 5 failures per 60 s per client, keyed by IPv4 address or IPv6 /64, returning `429` with `Retry-After` (REQ-AUTH-007); the allowlist reduces the attacker set to the user's own network |
| Residual | An allowed client gets 5 attempts per minute. A weak password is the real vulnerability, and no software control fixes it |
| New risk introduced by the control | The single user can lock himself out for up to 60 s by mistyping five times. Accepted: the window is fixed and short, and there is no permanent lockout and no operator unlock step |

### RISK-0003 — An authenticated terminal is a shell

| | |
|---|---|
| Applies to | A2 that succeeds, A6 |
| Control | The target list is config-only and reached by id (ADR-0002), so *one-click* destinations are bounded |
| Residual | The local shell target is a full shell: an authenticated user can `ssh` anywhere the service user's keys reach. The allowlist constrains **who** connects, not **where they go**. Any design where the local shell is a target has this property. Removing it would mean dropping the local shell, which is the primary requirement |
| Note | `ssh -A` (agent forwarding) widens this: a compromised remote host can use the loaded keys. It is off unless the operator adds it to a target's argv |

### RISK-0004 — Cookie theft with no server-side revocation

| | |
|---|---|
| Applies to | A3, A6 |
| Control | `HttpOnly`, `SameSite=Strict`, absolute expiry (`SESSION_REFRESH_EACH_REQUEST=False`), and a `pw` tag that invalidates every cookie when the password changes |
| Residual | A stolen cookie works until expiry or password change. There is no session table to revoke, and adding one is multi-user machinery for a single-user tool |
| Operator action | Change the password to revoke; `start.sh passwd` prints the new hash |

### RISK-0005 — A reverse proxy would silently break the allowlist

| | |
|---|---|
| Applies to | Any deployment change |
| Control | `X-Forwarded-For` is never read; `ProxyFix` is never installed; there is no proxy setting in the config |
| Residual | An operator who puts nginx or Caddy in front for TLS sees `remote_addr = 127.0.0.1` for every client. The allowlist then either blocks everyone or is loosened to `127.0.0.1/32` plus nothing — the failure is visible as "nobody can connect", not as "everybody can connect" |
| Warning | Do not "fix" this with a `trusted_proxies` list under time pressure; that is a new check, not a config tweak. Terminate TLS in gunicorn instead (REQ-OPS-001) |

### RISK-0006 — Running as root

| | |
|---|---|
| Applies to | Deployment |
| Control | The service unit names a `User=`; the local shell is that user. Documented in `operations/deploy.md` |
| Residual | If the operator runs it as root, the browser holds a root shell. Nothing in the code prevents it, because the code cannot know what the right user is |

### RISK-0007 — A background job survives teardown

| | |
|---|---|
| Applies to | REQ-TERM-005 |
| Control | `SIGHUP` to the foreground pgrp and to the child's pgrp, then `SIGTERM`, then `SIGKILL` |
| Residual | A job the shell moved to its own non-foreground pgrp (an `&` background job) is unreachable by any signal this process can name. It survives until the host reboots or the user kills it. A `/proc` session scan is unbounded work on a shutdown path, so it is not done |
| Intentional exception | `tmux new -A`: killing the client is supposed to leave the server and its jobs running. That is why tmux is the persistence answer |

### RISK-0008 — DNS rebinding

| | |
|---|---|
| Applies to | A4 |
| Control | `Host` must be in `server.allowed_hosts`; a WS upgrade additionally requires an `Origin` whose host is in the same set and whose scheme matches the transport; `SameSite=Strict` on the cookie |
| Residual | An attacker who controls a name inside `allowed_hosts` (only the operator does) has already won |
| Not done | Comparing `Origin` to `Host` alone, without a configured set: under rebinding, both are the attacker's name |

### RISK-0009 — Escape-sequence injection from shell output

| | |
|---|---|
| Applies to | Any process running in the terminal, including a remote host's MOTD or `ls` colours |
| Control | xterm.js 6 renders escape sequences; it does not execute HTML. The page never writes terminal output into `innerHTML`. A remote title (`OSC 0/2`) is written to `textContent` only. The default OSC 8 link handler asks before opening a link |
| Residual | A malicious program can print a convincing fake prompt or a phishing link. That is inherent to a terminal, not a defect of this page. There is no clipboard write path (`OSC 52`) enabled in the default configuration |

### RISK-0010 — Supply chain

| | |
|---|---|
| Applies to | Python dependencies and the two vendored JS files |
| Control | Exact pins for all five runtime packages (Flask 3.1.3, Werkzeug 3.1.9, gunicorn 23.0.0, flask-sock 0.7.0, simple-websocket 1.1.0), because the handshake ordering and the blocking send are load-bearing; vendored `@xterm/xterm@6.0.0` and `@xterm/addon-fit@0.11.0` with their MIT licence files next to them; no CDN, so nothing is fetched at runtime (REQ-OPS-003) |
| Residual | No hash pinning of wheel files in the first iteration; the pins are versions only. `operations/repos.md` records the versions and where each file came from |

### RISK-0011 — Slot exhaustion by an allowed client

| | |
|---|---|
| Applies to | A2, or any device on the LAN that opens tabs |
| Control | `max_sessions` (default 8), atomic reservation before fork, `503` plus a per-tab state, a sweep for leaks |
| Residual | Filling four slots denies the user his own terminal until the tabs close or the idle timeout fires. This is a self-inflicted DoS from inside the allowlist, and there is no way to distinguish it from the user's own forgotten tabs |
| Mitigation | `idle_timeout_s` can be turned on; closing tabs is the manual answer |
| New with tabs | One page can hold every slot by itself: eight tabs, eight shells, and the user cannot open a ninth in any window. The tab strip shows what holds the slots, which is at least visible, unlike a forgotten browser window |

### RISK-0012 — Output flood or a stalled reader

| | |
|---|---|
| Applies to | `yes`, `cat` of a huge file, a laptop that sleeps |
| Control | Output high-water mark stops reading the PTY (the child blocks); input cap 1 MiB; a 20 s no-progress abort; `simple-websocket`'s ping interval |
| Residual | A child that ignores `SIGWINCH`/output backpressure still holds a thread until the stall abort or the idle timeout. One session, not the process |

## 4. What the design does not defend against

| Not defended | Why |
|---|---|
| An attacker who has the user's laptop unlocked with the cookie valid | No second factor exists |
| A malicious process already running as the service user | It can read the config, `ptrace` the process, and open its own sockets |
| A compromised remote host that the user `ssh`s to | It can attack the client side over the terminal (RISK-0009) and, with `-A`, use the agent |
| Timing or side-channel attacks on the password hash | Not the threat |
| Physical access to the host | Not the threat |
