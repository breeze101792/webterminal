# Deploy

## 1. Target host

| Requirement | Detail |
|---|---|
| OS | Linux with `/dev/pts` |
| Python | 3.11+ in a venv owned by the service user |
| Service user | **The user who owns the SSH keys and wants the local shell.** Not root. Not a fresh system account with no keys |
| Network | LAN or VPN. The port is reachable by the allowlisted clients only, enforced in the app and, preferably, also by the host firewall |

RISK-0006: running as root gives the browser a root shell. Running as a
dedicated user with no keys makes every `ssh` target fail. The two requirements
conflict and the user's identity wins, because the local shell and the keys are
the product.

## 2. Files on the host

| Path | Content | Mode |
|---|---|---|
| `/opt/webterminal/` | The checkout or the installed package | `755`, owned by the service user |
| `/etc/webterminal/webterminal.toml` | The configuration | `600`, owned by the service user |
| `/etc/webterminal/secret_key` | 32+ random bytes, one line | `600` |
| `/etc/webterminal/cert.pem`, `key.pem` | TLS, only if used | `644` / `600` |
| `~/.ssh/` of the service user | Keys and `known_hosts` for every `ssh` target | `700` |

The app refuses to start on a config file or key file that is group- or
world-writable (V4, V16).

## 3. First run

Try it in place first. With no config, `./start.sh` creates the environment,
writes `webterminal.toml` from the example (mode 600), asks for the password,
generates the key, resolves the target programs on this machine, validates, and
runs:

```
./start.sh
```

`check` is the gate that matters afterwards: it prints the resolved allowlist,
the target ids, the thread budget, and `transport=plain|tls`, and it never
prints the secret or the hash.

For the service, keep the config out of the checkout:

```
./start.sh init
sudo install -d -m 755 -o "$USER" /etc/webterminal
./start.sh --config /etc/webterminal/webterminal.toml --port 8080
#   the first run asks for the password and writes the file with mode 600
sudo systemctl enable --now webterminal
```

`check` is the gate that matters: it prints the resolved allowlist, the target
ids, the thread budget, and `transport=plain|tls`, and it never prints the
secret or the hash.

First login, in order, to catch the failures that only appear on a real host:

1. From an **off-list** machine: expect `403` on `/login`.
2. From an on-list machine: log in, get a prompt in the local shell.
3. Connect the `ssh` target; answer any passphrase prompt; confirm the MOTD.
4. Open eight tabs across at least two targets; confirm the ninth is refused
   with the limit message and that closing one lets another open.
5. `vim`, resize the window across 900 px; confirm the redraw.
6. Switch to a hidden tab that has been printing; confirm its buffer is intact
   and that it redraws at the current size.
7. Close one tab; `pgrep -u "$USER" ssh` must be empty for that session only.
8. `systemctl restart webterminal` while a `vim` session is open; every socket
   must close and `pgrep` must be empty afterwards.

## 4. systemd unit

```ini
[Unit]
Description=Web terminal
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=shaun
Group=shaun
WorkingDirectory=/opt/webterminal
Environment=WEBTERMINAL_CONFIG=/etc/webterminal/webterminal.toml
ExecStart=/opt/webterminal/start.sh run
Restart=on-failure
RestartSec=2

# Sessions are sessions in their own right; the worker's SIGTERM handler
# closes them. KillMode=control-group is a second net, not the mechanism.
KillMode=control-group
TimeoutStopSec=20
# A runaway shell must not take the host down.
TasksMax=128
MemoryMax=2G

NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
```

| Directive | Why |
|---|---|
| `User=` | RISK-0006. Also gives the service the user's keys and home |
| `KillMode=control-group` | Catches anything the app's teardown misses at shutdown. It is a net: the design does not depend on it |
| `TimeoutStopSec=20` | Larger than gunicorn's `--graceful-timeout 15`, so systemd does not `SIGKILL` before the sessions close |
| `TasksMax=128` | 1 main + 16 pool + 3 × 8 sessions = 41 threads; a `make -j16` inside one of the eight shells still fits, and a fork bomb in a target is bounded |
| `MemoryMax=2G` | A `cat` of a huge file is flow-controlled, but a shell can still allocate |
| `NoNewPrivileges=yes` | Nothing here needs setuid |
| Not set | `ProtectHome`, `ProtectSystem=strict`, `PrivateTmp`, `PrivateDevices`: they break `~/.ssh`, `/dev/pts`, and `/tmp` inside target shells. If hardening is wanted, add `ReadWritePaths=/home/shaun` and test that `ssh` and `pty.fork` still work |

## 5. TLS

```
./start.sh cert --host 192.168.1.20
# set server.certfile and server.keyfile in the config
./start.sh check        # expect transport=tls
systemctl restart webterminal
```

On each client, open `https://192.168.1.20:8080/` and trust the certificate once.
Then:

- The cleartext badge and the login note disappear (the UI keys off
  `location.protocol`).
- The cookie gains `Secure`; the old plain-HTTP cookie is not sent.
- `navigator.clipboard` becomes available; the fallback stays for plain HTTP.

A self-signed certificate over a LAN address needs a SAN for that address, which
`start.sh cert` writes. An untrusted-certificate warning is exactly as weak as
plain HTTP if it is clicked through every time; pin the certificate if the
browser can.

## 6. Restart and update

```
git pull            # or replace /opt/webterminal
./start.sh init
./start.sh test
./start.sh check
systemctl restart webterminal
```

A restart drops every open terminal (REQ-OPS-004). With `tmux new -A -s main`
as a target's argv, the work inside survives; the browser starts a new client.

## 7. Troubleshooting

| Symptom | Cause | Check |
|---|---|---|
| `403` from a machine that should be allowed | Peer address is not in any `[allow].clients` CIDR; or the host binds dual-stack and the client has an IPv6 privacy address | `ss -tnp` for the peer; `./start.sh check` for the resolved networks |
| `400 bad host` | `server.allowed_hosts` does not contain the exact name in the address bar, including the port | `./start.sh check` |
| Login works, `/` redirects back to `/login` | `session_hours` expired, or the password hash changed, or two workers with different keys | `journalctl`; assert `--workers 1` |
| Terminal never opens, no error in the page | `max_sessions` reached, or a thread-starved pool (`max_sessions + 8 > threads`) | `/api/capacity`; `./start.sh check` |
| A new tab hangs at `Connecting…` forever, with no `503` | The gthread pool is full: `threads == max_sessions` or close to it, so the gate for the new socket never runs and gunicorn queues the request | `./start.sh check`; raise `threads` to `max_sessions + 8` |
| `ssh` target shows `Permission denied (publickey)` | The service user has no key for that host, or `known_hosts` is not writable | `sudo -u <user> ssh -t <host>` by hand |
| A job survives a tab close | It was backgrounded in its own pgrp (RISK-0007), or it is a tmux server | `pgrep -u <user>` |
| Session dies after 30 s | Gunicorn is running the sync worker (no `--threads`) | `start.sh run` output; the worker class must be `gthread` |
