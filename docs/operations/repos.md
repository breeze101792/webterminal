# Dependencies

Pins are deliberate. A version bump is a change to this file and to
`operations/build.md`, with the tests re-run.

## 1. Runtime (Python)

| Package | Pin | Licence | Source | Why it is here |
|---|---|---|---|---|
| `flask` | `>=3.0,<4` | BSD-3-Clause | PyPI | Routing, sessions, Jinja templates, static files |
| `flask-sock` | `==0.7.0` | MIT | PyPI | `Sock.route`, wrapping the WSGI socket gunicorn already owns |
| `simple-websocket` | via `flask-sock` (`>=0.5.1`) | MIT | PyPI | The `send`/`receive` pair; its handshake ordering and `receive(timeout=)` behaviour are what the design was verified against |
| `werkzeug` | `>=3.0,<4` | BSD-3-Clause | PyPI | `check_password_hash` (scrypt), the WSGI request object |
| `gunicorn` | `>=22,<24` | MIT | PyPI | The process, the gthread pool, signal handling |

`flask-sock` is an exact pin because its behaviour is load-bearing: it sends the
`101` inside the view wrapper and has no reject hook, which is why the gate is a
`before_request` plus a view re-check (`ADR-0001`). A new release could change
that ordering.

## 2. Test-only (Python)

| Package | Pin | Licence | Why |
|---|---|---|---|
| `pytest` | `>=8.0` | MIT | Test runner |
| `websockets` | `>=13` | BSD-3-Clause | The integration harness needs the HTTP status of a refused upgrade, which a browser hides. Never imported by the app |

## 3. Vendored (JavaScript)

| File | Package | Version | Licence | Source URL |
|---|---|---|---|---|
| `lib/xterm.js` | `@xterm/xterm` | 6.0.0 | MIT | `https://registry.npmjs.org/@xterm/xterm/-/xterm-6.0.0.tgz` → `package/lib/xterm.js` |
| `css/xterm.css` | `@xterm/xterm` | 6.0.0 | MIT | same tarball → `package/css/xterm.css` |
| `lib/addon-fit.js` | `@xterm/addon-fit` | 0.11.0 | MIT | `https://registry.npmjs.org/@xterm/addon-fit/-/addon-fit-0.11.0.tgz` → `package/lib/addon-fit.js` |
| `LICENSE.xterm` | `@xterm/xterm` | 6.0.0 | MIT | same tarball → `package/LICENSE` |
| `LICENSE.addon-fit` | `@xterm/addon-fit` | 0.11.0 | MIT | same tarball → `package/LICENSE` |

Facts checked 2026-11-27 (`research/pty-web-terminal-facts.md` §4): 6.0.0 is the
`latest` tag; the old `xterm` package is deprecated at 5.3.0; the UMD global is
`Terminal`, the addon's is `FitAddon`; `lib/xterm.js` is a real UMD bundle; the
fit addon pairs with 6.0.0.

### Vendor provenance

Fetched 2026-11-27 with `npm pack` from:

- `https://registry.npmjs.org/@xterm/xterm/-/xterm-6.0.0.tgz`
- `https://registry.npmjs.org/@xterm/addon-fit/-/addon-fit-0.11.0.tgz`

sha256 of each file exactly as vendored; `./start.sh vendor` re-fetches and
fails on any mismatch:

| File | sha256 |
|---|---|
| `xterm.js` | `14903579ff54664cd72f8e8699e6961a6272c21863ec1c3b118cdc8af5d4a972` |
| `xterm.css` | `854a7c0fb70e8b1a083c16797ab827299fb18744f5ad34f227b48337e33293c6` |
| `addon-fit.js` | `ba3ea256ce0620a0992a197d6c9baea64823fc93d8da07a9e366ca9943c18527` |
| `LICENSE.xterm` | `b569f629d00f2626a8100df2a1798210535621e42164dfd426a6fe5aac7b0ccd` |
| `LICENSE.addon-fit` | `e256f01188af527e4d06d21d06fbf785ae9c50d4b328bf03cbe0ba7f0aa4228f` |


## 4. System tools

| Tool | Needed for | Note |
|---|---|---|
| `openssl` | `start.sh cert` | Writes a self-signed certificate with a SAN |
| `ssh`, `ssh-agent` | `ssh` targets | Not a dependency of the app; a dependency of the deployment |
| `tmux` | Optional persistence (`tmux new -A -s main` in a target's argv) | Not a dependency of the app |
| `systemd` | Service management | A plain `start.sh run` works without it |
| `uv` | Venv creation at build time | Not used at runtime or on the host if the venv is pre-built |

## 5. Not used, and why

| Not used | Why |
|---|---|
| A JS framework or bundler | Two UMD files and one page do not need one; it also keeps the build Node-free |
| A CDN | REQ-OPS-003: no runtime fetch. A LAN client may have no route to the internet |
| `paramiko` or another SSH library | `ssh` inside the PTY gives the real prompts, MOTD, `known_hosts`, agent, and config. A library re-implements all of it and still needs a PTY for prompts |
| `ttyd`, `gotty`, `wetty` | ADR-0001: they bring the terminal and none of the allowlist, session, or target-switcher logic this project exists for |
| `eventlet`, `gevent` | Monkey-patching under `fork()` and `termios` |
| A database | No persistence; see `architecture/data-model.md` |
