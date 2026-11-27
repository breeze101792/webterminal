# Scope

## The problem

The user needs a shell on a Linux host from a different laptop's browser,
without an SSH client on that laptop. The host itself sits on a LAN or VPN. He
is the only user.

## Must have (MVP line)

| # | Capability | Why |
|---|---|---|
| 1 | Browser terminal with correct rendering of `vim`, `tmux`, pagers, colours, and Ctrl-keys | It is the whole product; a terminal that mis-renders full-screen apps is useless |
| 2 | Local shell on the server as one target | The stated primary use |
| 3 | `ssh -t user@host` targets from config, with password prompts and MOTD working | The stated secondary use |
| 4 | Client-IP allowlist | The whitelist the user asked for |
| 5 | One password, session cookie, and a login screen | The user's stated auth model |
| 6 | Correct resize on window change and on header/end-bar layout change | Full-screen apps |
| 7 | Bounded concurrency and clean teardown: no orphan `ssh`, no zombie, no leaked fd | A web terminal that leaks processes is worse than no web terminal |
| 8 | Both plain HTTP and TLS, chosen by config | User decision: both, plain by default |
| 9 | Runs as a systemd service, restarts without orphaning children | It must survive a reboot |
| 10 | Zero network fetches at runtime; xterm.js vendored | LAN use, and no CDN supply chain |

| # | Capability | Why |
|---|---|---|
| 11 | Several shells at once in one page, one tab each, capped by `max_sessions` | The page is a workspace, not one shell |

## Should have (not the MVP line)

| # | Capability | Note |
|---|---|---|
| 1 | Idle timeout, off by default | Config key exists from day one; default 0 keeps it out of the way |
| 2 | Capacity probe so the page can show "Session limit reached" instead of a silent failure | Small JSON endpoint. The UI cannot distinguish a full server from a dead one without it, so it ships with the MVP even though the screen is a should-have |
| 3 | Per-target `cwd` and `env` | Needed for `SSH_AUTH_SOCK` and project directories |
| 4 | Self-signed cert helper (`start.sh cert`) | Makes TLS a five-minute switch |

## Out of scope

| Not built | Why |
|---|---|
| More than one user, accounts, roles | One password, one user. No user table exists |
| Session resume, replay, or persistence across reload | Reconnect starts a new shell, stated in the UI copy. Use `tmux -A` in the target argv when persistence is wanted |
| File upload/download, SFTP | Not requested; a terminal is enough |
| Multiple panes inside one page, or split views | The tab strip ships; panes and drag-reorder do not |
| Mobile layout | PC or laptop only |
| A logout button | The cookie expires after `session_hours` (12 h default) and closing the tab ends the shell. A shared laptop is out of scope; the allowlist is per-machine |
| Audit log persistence | Server log lines per session start and end only |
| Reverse proxy support, `X-Forwarded-For` | The app binds the LAN interface directly. A proxy in front would make the allowlist silently wrong (see threat model RISK-0005) |
| A light theme, theme switch | `ui/guidelines.md` §1 |
| Web notifications, terminal bell handling beyond xterm's default | Not requested |

## Assumptions

| # | Assumption | If false |
|---|---|---|
| A1 | The server is a Linux host with `/dev/pts` and Python 3.11+ | The design's PTY and `termios` calls do not exist on macOS/Windows |
| A2 | The service runs as the user who owns the SSH keys and wants the local shell | Remote targets fail with no keys; the local shell is the wrong identity |
| A3 | `sshd` on each remote accepts key auth for that user, so `ssh -t host` needs no password | Password prompts still work: the PTY is the controlling terminal, so `ssh` prompts into the browser |
| A4 | The browser is current Chrome or Firefox on the laptop | `dialog`, `ResizeObserver`, `100dvh`, and `binaryType` are assumed |
| A5 | The LAN is trusted enough for plain HTTP to be a conscious choice, not an oversight | See ADR-0004 and RISK-0001 |
| A6 | Traffic fits one gunicorn worker: at most `max_sessions` live shells, in one page or split across pages | Defaults `max_sessions = 8`, `threads = 16`; different values are a config change plus a thread-count change |
