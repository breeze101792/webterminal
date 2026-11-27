# Web terminal: verified facts (flask-sock, WS auth, xterm.js, PTY/ssh, resize)

Date: 2026-11-27
Scope: the project directory was empty at the time of research — there is no
manifest, lockfile, or pinned version to ground against. All version facts below
are therefore the upstream current release on 2026-11-27, not a project pin.

---

## 1. flask-sock: version, dependency, binary frames, handshake rejection, servers

### Finding

- Current release: **flask-sock 0.7.0**, uploaded **2023-10-02**. It is still the
  latest release on PyPI as of 2026-11-27.
- Runtime dependency: **`simple-websocket >= 0.5.1`** (and `flask >= 2`).
- Binary frames are supported:
  - `ws.send(data)` sends a **binary** message when `data` is `bytes`, otherwise
    a text message.
  - `ws.receive()` returns `bytes` or `str` depending on the incoming frame type.
- Handshake: flask-sock does **not** expose a reject-the-upgrade hook. The view
  wrapper constructs `simple_websocket.Server(request.environ, ...)` *before* it
  calls the route function. The `Server` constructor performs the handshake and
  sends the `101` (via wsproto `AcceptConnection`) before user code runs.
- What Flask/Werkzeug does at the routing layer: when `Connection: Upgrade` and
  `Upgrade: websocket` are present, Werkzeug binds the request with scheme
  `ws`/`wss`; an ordinary HTTP request that matches a websocket rule (or the
  reverse) raises `WebsocketMismatch`, a `BadRequest` subclass (HTTP 400).
- The practical handshake-time rejection path: a Flask **`before_request`**
  handler that returns `401`/`403`. Flask runs `preprocess_request()` before
  `dispatch_request()`; if it returns a response, the websocket view is never
  called, so no `101` is sent. This is a Flask mechanism applied to a websocket
  route, not a flask-sock API.
- Supported servers documented by flask-sock: **Werkzeug (dev server)**,
  **Gunicorn** (with `--threads`), **Eventlet**, **Gevent**.

### Evidence

- PyPI JSON for `flask-sock`: `"version": "0.7.0"`, wheel upload time
  `2023-10-02T22:32:41Z`, `requires_dist: ["flask >=2", "simple-websocket >=0.5.1", ...]`.
  https://pypi.org/pypi/flask-sock/json
- README: "does not require a greenlet based server (gevent, eventlet) to work.
  ... compatible with the Flask development web server. For a production
  deployment it can be used with Gunicorn, Eventlet or Gevent."
  https://raw.githubusercontent.com/miguelgrinberg/flask-sock/main/README.md
- Supported servers page (Gunicorn section): "each active WebSocket client will
  use up a worker. For that reason, the most practical way to run a WebSocket
  server is to use the `--threads` option ... `gunicorn -b :5000 --threads 100 module:app`".
  https://flask-sock.readthedocs.io/en/latest/web_servers.html
- Binary send/receive docstrings and code:
  `simple_websocket/ws.py`, `Base.send` ("If `data` is of type `bytes`, then a
  binary message is sent") and `Base.receive` ("as `bytes` or `str`, depending on
  the type of the incoming message"); `_handle_events` keeps `TextMessage`
  payloads as `str` and `BytesMessage` payloads as `bytes`.
  https://raw.githubusercontent.com/miguelgrinberg/simple-websocket/main/src/simple_websocket/ws.py
- Handshake before view: `flask_sock/__init__.py`, `Sock.route` →
  `ws = Server(request.environ, **current_app.config.get('SOCK_SERVER_OPTIONS', {}))`
  then `f(ws, *args, **kwargs)`. `Server.__init__` calls `super().__init__`, whose
  `Base.__init__` calls `self.handshake()`; `Server.handshake` feeds a synthesized
  GET request into wsproto and `_handle_events` answers a `Request` with
  `AcceptConnection`.
  https://raw.githubusercontent.com/miguelgrinberg/flask-sock/main/src/flask_sock/__init__.py
- Werkzeug detection: `MapAdapter.bind_to_request` sets scheme to `ws`/`wss` when
  `Connection` contains `upgrade` and `Upgrade` contains `websocket`;
  `MapAdapter.match` raises `WebsocketMismatch` when a WS rule is hit by an HTTP
  request or vice versa. `WebsocketMismatch(BadRequest)` → 400.
  https://raw.githubusercontent.com/pallets/werkzeug/main/src/werkzeug/routing/map.py
  https://raw.githubusercontent.com/pallets/werkzeug/main/src/werkzeug/routing/exceptions.py
- Rejection before dispatch: Flask `full_dispatch_request` calls
  `preprocess_request()` and only then `dispatch_request()`.
  https://raw.githubusercontent.com/pallets/flask/main/src/flask/app.py (`full_dispatch_request`, ~line 1023; `preprocess_request`, ~line 1409)

### Observed vs inferred

- Observed: version, dependency, binary send/receive, handshake ordering, server
  list, Werkzeug 400 on a protocol mismatch.
- Inferred: a `before_request` returning 401 prevents the `101`. This follows
  from the observed dispatch order and the observed fact that the `101` is sent
  inside the view wrapper's `Server(...)` call; it is not documented by
  flask-sock. Test it once against the chosen server.

### Verdict

flask-sock 0.7.0 is adequate for a single-user LAN server, but authentication
must run in `before_request` (or accept-then-close); there is no flask-sock hook
that replaces the upgrade response with a 401.

---

## 2. Flask + WebSocket + blocking PTY reads under gunicorn

### Finding

- `gunicorn --threads N` **is** supported by flask-sock, and is what the flask-sock
  docs recommend.
- Gunicorn's default worker class is `sync`, and its docs state: "If you try to
  use the sync worker type and set the threads setting to more than 1, the gthread
  worker type will be used instead." So `--threads N` (>1) selects gthread even
  without `-k gthread`.
- gthread accepts connections in one main loop and runs each request in a thread
  pool of size `--threads`. One long-lived WebSocket holds one thread for its
  lifetime, so N concurrent browser tabs need N threads (plus headroom).
- Under the default **sync** worker, the worker handles a request synchronously
  inside its accept loop. flask-sock's view blocks until the WebSocket closes, so
  the worker does not return to the loop and does not update its heartbeat.
  With the default `--timeout 30`, the arbiter logs `WORKER TIMEOUT` and sends
  `SIGABRT` to the worker, killing the WebSocket. The only ways to avoid that are
  a non-sync worker or disabling timeouts (`--timeout 0`), and even with timeouts
  disabled a sync worker can serve only one WebSocket at a time.

### Evidence

- flask-sock Gunicorn docs: "each active WebSocket client will use up a worker
  ... use the `--threads` option to allocate the number of clients that you need."
  https://flask-sock.readthedocs.io/en/latest/web_servers.html
- Gunicorn settings:
  - `worker_class` default `'sync'`.
  - `threads`: "This setting only affects the Gthread worker type. ... If you try
    to use the sync worker type and set the threads setting to more than 1, the
    gthread worker type will be used instead."
  - `timeout` default 30: "Workers silent for more than this many seconds are
    killed and restarted. ... Only set this noticeably higher if you're sure of
    the repercussions for sync workers. For the non sync workers it just means
    that the worker process is still communicating and is not tied to the length
    of time required to handle a single request."
  https://gunicorn.org/reference/settings/
- Sync worker: `SyncWorker.run_for_one` calls `self.notify()` once per loop
  iteration, then `accept()` → `handle()` → `handle_request()`, which runs the WSGI
  application synchronously. No `notify()` runs while the application is blocked.
  https://raw.githubusercontent.com/benoitc/gunicorn/master/gunicorn/workers/sync.py
- gthread: `ThreadWorker.run` calls `self.notify()` on every main-loop iteration
  (1 s poll) while requests run in `ThreadPoolExecutor(max_workers=cfg.threads)`.
  https://raw.githubusercontent.com/benoitc/gunicorn/master/gunicorn/workers/gthread.py
- Arbiter: `murder_workers()` logs `WORKER TIMEOUT (pid:...)` and sends `SIGABRT`
  when a worker's heartbeat file is older than `timeout`.
  https://raw.githubusercontent.com/benoitc/gunicorn/master/gunicorn/arbiter.py
- `gunicorn.socket` is present in the WSGI environ for all workers
  (`default_environ`), which is why flask-sock can obtain the socket under
  gunicorn.
  https://raw.githubusercontent.com/benoitc/gunicorn/master/gunicorn/http/wsgi.py

### Observed vs inferred

- Observed: the documented auto-switch to gthread, the sync worker's notify
  placement, the gthread loop's notify placement and thread pool, the arbiter's
  timeout kill.
- Inferred: the exact sequence "30 s of a blocked sync WS → SIGABRT → connection
  drops". It is a direct composition of the observed code paths; reproduce it
  once if it matters.

### Verdict

Use gthread with enough threads for the maximum number of open tabs. A
long-lived WebSocket under the default sync worker is killed at the default
30 s timeout and can never serve more than one client at a time.

---

## 3. Browsers and HTTP Basic auth on a WebSocket handshake

### Finding

For the scenario in the question — the page was loaded from the same host and
port and the browser answered a Basic `401` challenge — **both Chrome and
Firefox send the cached `Authorization` header on the WebSocket upgrade**:

- **Chrome:** yes, since the 2014 fix. The Chromium issue was filed in 2012
  against Chrome 18, fixed in 2014, and its status is **Fixed**. The fix
  ("Map WebSocket URL schemes to HTTP URL schemes for auth purposes") exists
  specifically so "WebSocket connections inherit credentials from HTTP pages".
  A 2017 comment from the assignee: "This is fixed. We have tests in place to
  ensure that it does not stop working."
- **Firefox:** yes. The same Chromium issue contains a captured Firefox 11
  handshake that includes `Authorization: Basic ...` after the user answered a
  `401`; later comments describe Firefox as the browser that handled Basic auth
  over WebSockets. The maintained `websockets` library docs (2026) say Firefox
  "caches credentials too aggressively" and reuses old credentials on new
  connections — i.e. it does consult the HTTP auth cache for the WebSocket.

Important boundaries:

- **No prompt on a WebSocket 401.** Chrome "will never display an authentication
  dialogue for a WebSocket connection" (Chromium engineer, 2014 and 2015). If
  credentials are not already cached, the handshake fails with 401 and the
  socket closes with code 1006; there is no login box.
- **Same host and port is required.** `ws://localhost:5000` does not inherit
  credentials cached for `http://127.0.0.1:5000`; the engineer's rule is: "The
  host and port must match, i.e. `wss://example.com:8443/` will inherit
  authentication credentials from `https://example.com:8443/` but not from
  `https://example.com/`."
- **Cross-origin does not inherit the page's credentials.** A WebSocket to a
  different host/port gets credentials only if the browser already has an
  authentication entry for *that* origin (or cookies for that domain). The page's
  own Basic credentials do not transfer.
- **Cookies are sent regardless.** The reports show the cookie present in the
  same handshake where `Authorization` was missing. The WebSockets standard
  builds the handshake as a Fetch request with `credentials mode` = `"include"`.
- **JavaScript cannot set `Authorization`.** The `WebSocket` constructor accepts
  only URL and subprotocols; there is no header API, so the browser's credential
  cache is the only way to get Basic auth onto the upgrade.

### Evidence

- Chromium issue 40193544, "WebSocket upgrade handshake does not handle HTTP
  status 401": status **Fixed**; created 2012-04-17; fix commit message quoted in
  comment #45/#46 (2014-07-29) "Map WebSocket URL schemes to HTTP URL schemes for
  auth purposes. This permits WebSocket connections to inherit credentials from
  HTTP pages, and matches the behaviour of other browsers." Comment #34: Chrome
  needs cached credentials and "won't popup a login box for a WebSocket".
  Comment #36: `127.0.0.1` vs `localhost` fails. Comment #50: host and port must
  match. Comment #78 (2017-04-14): "This is fixed. We have tests in place...".
  https://issues.chromium.org/issues/40193544
  (The tracker renders via JavaScript; the page was read through
  `https://r.jina.ai/https://issues.chromium.org/issues/40193544`.)
- Duplicate issue 40394090 confirms the same bug and that Chrome 38+ carries the
  fix: "This issue was fixed on Chrome 38".
  https://issues.chromium.org/issues/40394090
- Current Chromium source still routes WebSocket handshakes through the normal
  HTTP auth path: `HttpNetworkTransaction::DoGenerateServerAuthToken` creates a
  server auth controller, and `ShouldApplyServerAuth()` returns true unless
  privacy mode is enabled; `MaybeGenerateAuthToken` can emit a preemptive token
  from the shared `HttpAuthCache`. `BuildRequestHeaders` then adds
  `Authorization` when `HaveAuth(AUTH_SERVER)`.
  https://raw.githubusercontent.com/chromium/chromium/main/net/http/http_network_transaction.cc
  (`DoGenerateServerAuthToken` ~1505, `BuildRequestHeaders` ~1575, `ShouldApplyServerAuth` ~2542)
- WebSockets Standard §2.2: handshake request has `credentials mode` `"include"`.
  https://websockets.spec.whatwg.org/#the-websocket-interface (opening handshake)
- Fetch Standard §4.6: if the request has no `Authorization`, and there is an
  authentication entry, the entry is appended as `Authorization`; the spec notes
  "This intentionally does not depend on httpRequest's credentials mode."
  https://fetch.spec.whatwg.org/#http-network-or-cache-fetch
- `websockets` docs, "Authentication": "Chrome behaves as expected. Firefox caches
  credentials too aggressively. When connecting again to the same server with
  new credentials, it reuses the old credentials...". Also: custom headers are
  not supported by the WebSocket API.
  https://websockets.readthedocs.io/en/stable/topics/authentication.html

### Observed vs inferred

- Observed: the Chromium issue history and status, the Chrome fix, the captured
  Firefox 11 handshake, the current Chromium auth code path, the spec text, the
  `websockets` doc statement.
- Inferred / not primary-sourced: Firefox's behavior on *current* versions after a
  page-level 401. The Mozilla evidence I have is a 2012 packet capture quoted in a
  Chromium bug and a 2026 third-party library doc, not a Mozilla bug, commit, or
  vendor doc. Treat Firefox as "established at secondary-source level", not
  "vendor-confirmed", and test it on the target build.
- Not established: whether any specific Chrome/Firefox version drops the header
  after a long-lived page session (credential cache eviction). I found no source
  on eviction.

### Verdict

Basic auth can work for a same-origin WebSocket, but it is a cached-credential
path with no prompt and host/port sensitivity. Do not make the WebSocket's only
auth gate depend on it; a session cookie set by the page (sent with the
handshake) or a `before_request` check that accepts either header is the safer
design.

---

## 4. xterm.js: version, package names, bundles, license, API changes

### Finding

- Current stable: **`@xterm/xterm` 6.0.0**, published **2025-12-22**. The `latest`
  npm tag is `6.0.0`; a `6.1.0-beta.*` line exists but is not stable.
- Fit addon: **`@xterm/addon-fit` 0.11.0** (same release commit as 6.0.0).
- The old package **`xterm` is deprecated at 5.3.0**: npm's deprecation message is
  "This package is now deprecated. Move to @xterm/xterm instead."
- Package contents (npm tarball, 6.0.0):
  - Core UMD bundle: **`lib/xterm.js`** — verified to start with the UMD wrapper
    (`typeof exports === "object" ... define.amd ... globalThis`).
  - Core ESM bundle: `lib/xterm.mjs`.
  - Core CSS: **`css/xterm.css`** (declared as `"style"` in `package.json`).
  - Fit addon UMD bundle: **`lib/addon-fit.js`**; ESM: `lib/addon-fit.mjs`.
  - Types: `typings/xterm.d.ts`, `typings/addon-fit.d.ts`.
- License: **MIT** (`"license": "MIT"` in both `package.json` files; `LICENSE`
  files are included in the tarballs).
- API relevant to this design is unchanged from 5.x:
  - `Terminal.onData: IEvent<string>`
  - `Terminal.open(parent: HTMLElement): void`
  - `Terminal.write(data: string | Uint8Array, callback?)`
  - `Terminal.writeln(data: string | Uint8Array, callback?)` (still present)
  - `Terminal.loadAddon(addon: ITerminalAddon): void`
- 5.0 breaking changes (not 6.0): `getOption`/`setOption` removed in favor of
  `options`; `writeUtf8` removed in favor of `write`; `addMarker` removed in favor
  of `registerMarker`; `registerLinkMatcher`/`deregisterLinkMatcher` removed in
  favor of link providers; `cols`/`rows` constructor-only; `bellStyle`/`bellSound`
  removed; `allowProposedApi` defaults to `false`.
- 6.0 breaking changes: canvas renderer addon removed; deprecated `windowsMode`
  and `fastScrollModifier` removed; `overviewRulerWidth` moved into
  `overviewRuler`; alt→ctrl key hack removed; ESM build added. None of these
  affect the core + fit path above.

### Evidence

- npm registry, `@xterm/xterm` latest: version `6.0.0`, `main: "lib/xterm.js"`,
  `module: "lib/xterm.mjs"`, `style: "css/xterm.css"`, `license: "MIT"`.
  https://registry.npmjs.org/@xterm/xterm/latest
  https://unpkg.com/@xterm/xterm@6.0.0/package.json
- Release date and notes: GitHub release `6.0.0`, published 2025-12-22.
  https://github.com/xtermjs/xterm.js/releases/tag/6.0.0
- Tarball file list: `lib/xterm.js`, `lib/xterm.mjs`, `css/xterm.css`,
  `typings/xterm.d.ts`, `LICENSE`.
  https://data.jsdelivr.com/v1/packages/npm/@xterm/xterm@6.0.0
- UMD wrapper: first bytes of `lib/xterm.js`.
  https://cdn.jsdelivr.net/npm/@xterm/xterm@6.0.0/lib/xterm.js
- Fit addon: `main: "lib/addon-fit.js"`, `module: "lib/addon-fit.mjs"`,
  `license: "MIT"`; usage example `import { Terminal } from '@xterm/xterm';
  import { FitAddon } from '@xterm/addon-fit'; terminal.loadAddon(fitAddon);
  terminal.open(el); fitAddon.fit();`.
  https://registry.npmjs.org/@xterm/addon-fit/latest
  https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.11.0/README.md
  https://data.jsdelivr.com/v1/packages/npm/@xterm/addon-fit@0.11.0
- Old package deprecation:
  https://registry.npmjs.org/xterm/latest
- API presence: `typings/xterm.d.ts` 6.0.0 contains `onData`, `open`, `write`,
  `writeln`, `loadAddon`.
  https://cdn.jsdelivr.net/npm/@xterm/xterm@6.0.0/typings/xterm.d.ts
- 5.0 breaking changes:
  https://github.com/xtermjs/xterm.js/releases/tag/5.0.0

### Observed vs inferred

- Observed: all version numbers, names, filenames, license fields, UMD wrapper,
  API declarations, release-note items.
- Inferred: none material. "The old `xterm` package is stuck at 5.3.0" is observed
  from its registry `latest`.

### Verdict

Pin `@xterm/xterm@6.0.0` and `@xterm/addon-fit@0.11.0`; serve `lib/xterm.js`,
`lib/addon-fit.js`, and `css/xterm.css` directly. No bundler is required, and
the `onData` / `open` / `write` / `loadAddon` APIs in the 6.0 typings are the
same ones used by 5.x examples.

---

## 5. `ssh` inside a PTY: prompts, MOTD, TERM, askpass, agent, controlling tty

### Finding

- **`-t`**: forces pseudo-terminal allocation. With no remote command, `ssh`
  requests a pty only if it has a local tty; `-t` overrides that, and multiple
  `-t` options force allocation even when `ssh` has no local tty. If the child's
  stdin is already the PTY slave, a single `-t` is enough; `-tt` is the
  belt-and-braces form when stdin is not the pty.
- **Prompts**: `ssh` reads passwords/passphrases from `/dev/tty`, not stdin
  (`readpass.c` opens `_PATH_TTY`, i.e. `/dev/tty`). Therefore the PTY must be
  the child's **controlling terminal**; then prompts render in the terminal.
  If there is no tty, `ssh` uses `SSH_ASKPASS` only when `DISPLAY` (or
  `WAYLAND_DISPLAY`) and `SSH_ASKPASS` are set; `SSH_ASKPASS_REQUIRE=force`
  forces askpass regardless. This is not the right path for an interactive web
  terminal.
- **TERM**: `ssh_config(5)` `SendEnv` says "the TERM environment variable is
  always sent whenever a pseudo-terminal is requested as it is required by the
  protocol." `sshd_config(5)` `AcceptEnv` says "The TERM environment variable is
  always accepted whenever the client requests a pseudo-terminal." Set `TERM`
  (e.g. `xterm-256color`) in the child environment before exec; the remote needs
  a matching terminfo entry.
- **MOTD**: `sshd` prints `/etc/motd` "when a user logs in interactively"
  (`PrintMotd`, default `yes`). That requires a login session (no remote command)
  and, in practice, a pty. So `ssh -t user@host` with no command is the
  interactive-login shape; `ssh -t user@host command` is not.
- **Agent forwarding**: `-A` enables forwarding of `ssh-agent` connections. The
  server process must have `SSH_AUTH_SOCK` in its environment. The man page warns
  that forwarding should be enabled with caution: a user who can bypass file
  permissions on the remote host can use the forwarded agent (not extract key
  material, but perform operations with the loaded keys). It is off by default.
- **Controlling terminal in Python**:
  - `pty.fork()` is documented as "Connect the child's controlling terminal to a
    pseudo-terminal"; the child gets pid 0, the parent gets `(pid, fd)` where `fd`
    is connected to the child's controlling terminal and to its stdin/stdout.
  - `os.forkpty()` is documented as "Fork a child process, using a new
    pseudo-terminal as the child's controlling terminal."
  - `pty.openpty()` / `os.openpty()` only open a pair and return
    `(master, slave)`; neither is documented as assigning a controlling terminal.
  - `os.login_tty(fd)` (Python 3.11+) is the documented non-fork recipe: "Make the
    calling process a session leader; make the tty the controlling tty, the stdin,
    the stdout, and the stderr of the calling process; close fd." Call it in the
    child after `fork()`, with `fd` = the PTY slave.
  - `TIOCSCTTY` is exposed by CPython's `termios` module when the platform defines
    it (`#ifdef TIOCSCTTY` in `Modules/termios.c`), but it is not separately
    documented as the Python API. `setsid()` + `ioctl(slave, TIOCSCTTY, 0)` is the
    underlying mechanism; `os.login_tty` already makes the process a session
    leader, so calling `os.setsid()` first is redundant and can fail.

### Evidence

- `ssh(1)`: `-t` "Force pseudo-terminal allocation... Multiple -t options force
  tty allocation, even if ssh has no local tty." "If an interactive session is
  requested, ssh by default will only request a pseudo-terminal (pty) for
  interactive sessions when the client has one. The flags -T and -t can be used
  to override this behaviour." `-A` forwarding and caution. `SSH_ASKPASS`:
  "If ssh needs a passphrase, it will read the passphrase from the current
  terminal if it was run from a terminal. If ssh does not have a terminal
  associated with it but DISPLAY and SSH_ASKPASS are set, it will execute the
  program specified by SSH_ASKPASS..." `SSH_ASKPASS_REQUIRE` `never`/`prefer`/
  `force`. `SSH_AUTH_SOCK` "Identifies the path of a Unix-domain socket used to
  communicate with the agent."
  https://man.openbsd.org/ssh.1 (OpenBSD-current, 2026-11-02)
- `ssh_config(5)` `SendEnv`: "the TERM environment variable is always sent
  whenever a pseudo-terminal is requested as it is required by the protocol."
  https://man.openbsd.org/ssh_config.5
- `sshd_config(5)` `AcceptEnv`: "The TERM environment variable is always accepted
  whenever the client requests a pseudo-terminal"; `PrintMotd`: "print /etc/motd
  when a user logs in interactively", default `yes`.
  https://man.openbsd.org/sshd_config.5
- OpenSSH `readpass.c`: comment "Reads a passphrase from /dev/tty with echo turned
  off/on"; code opens `_PATH_TTY` and falls back to askpass if it cannot.
  https://raw.githubusercontent.com/openssh/openssh-portable/master/readpass.c
- Python `pty` docs: `pty.fork()` "Connect the child's controlling terminal to a
  pseudo-terminal"; `pty.openpty()` returns `(master, slave)` with no controlling
  terminal claim.
  https://docs.python.org/3/library/pty.html
- Python `os` docs: `os.forkpty()` "using a new pseudo-terminal as the child's
  controlling terminal"; `os.login_tty(fd)` "Make the calling process a session
  leader; make the tty the controlling tty, the stdin, the stdout, and the stderr
  of the calling process; close fd." Added 3.11.
  https://docs.python.org/3/library/os.html#os.login_tty
  https://docs.python.org/3/library/os.html#os.forkpty
- CPython `termios` exposes `TIOCSCTTY` under `#ifdef TIOCSCTTY`.
  https://raw.githubusercontent.com/python/cpython/main/Modules/termios.c

### Observed vs inferred

- Observed: the man-page statements, the `readpass.c` behavior, the Python
  documentation, the `termios` constant.
- Inferred: that `os.setsid()` before `os.login_tty()` is redundant/can fail
  (from "Make the calling process a session leader" in the docs). This is a
  standard `setsid(2)` constraint, not stated in the Python docs.
- Not established: whether the user's target `sshd` has `PrintMotd` enabled; that
  is server configuration, not protocol.

### Verdict

Fork with `pty.fork()` (or `openpty()` + `fork()` + `os.login_tty()` in the
child), exec `ssh -t user@host` with `TERM` set, and do not plan on
`SSH_ASKPASS` for interactive prompts. Add `-A` only if agent forwarding is
actually wanted, and ensure `SSH_AUTH_SOCK` is in the server's environment.

---

## 6. PTY resize: ioctl, struct, and SIGWINCH

### Finding

- The ioctl is `TIOCSWINSZ`. `termios.TIOCSWINSZ` is exposed by Python on Linux
  (CPython adds it when defined), and `fcntl.ioctl(fd, termios.TIOCSWINSZ, buf)`
  issues it.
- `struct winsize` is four `unsigned short` fields:
  `ws_row`, `ws_col`, `ws_xpixel` (unused), `ws_ypixel` (unused). The matching
  Python packing is `struct.pack("HHHH", rows, cols, 0, 0)` (`H` = unsigned short,
  2 bytes; four identical 2-byte members need no padding in native mode).
- Python 3.11+ has a documented wrapper: `termios.tcsetwinsize(fd, (rows, cols))`,
  which performs `TIOCSWINSZ` and preserves the pixel fields. This is preferable
  to hand-packing unless 3.11 cannot be assumed.
- The kernel sends `SIGWINCH` to the **foreground process group** when the window
  size changes. The server does not need to signal the child. The signal reaches
  the child only if the PTY is its controlling terminal and it (or its job) is in
  the foreground process group of that terminal; a shell forwards `SIGWINCH` to
  its foreground job, and full-screen programs redraw on it.

### Evidence

- `TIOCGWINSZ, TIOCSWINSZ(2const)`: `struct winsize { unsigned short ws_row;
  unsigned short ws_col; unsigned short ws_xpixel; unsigned short ws_ypixel; }`;
  "When the window size changes, a SIGWINCH signal is sent to the foreground
  process group."
  https://man7.org/linux/man-pages/man2/TIOCSWINSZ.2const.html
- Python `termios` docs: `tcgetwinsize(fd)` returns `(ws_row, ws_col)`;
  `tcsetwinsize(fd, winsize)` sets it; both added in 3.11 and require
  `TIOCGWINSZ`/`TIOCSWINSZ` (or the `TIOCGSIZE`/`TIOCSSIZE` pair).
  https://docs.python.org/3/library/termios.html
- CPython `termios.c`: `TIOCSWINSZ` and `TIOCSCTTY` are added to the module's
  constants under `#ifdef`; `tcsetwinsize` reads the old winsize with
  `TIOCGWINSZ`, updates `ws_row`/`ws_col`, then calls `ioctl(fd, TIOCSWINSZ, &w)`.
  https://raw.githubusercontent.com/python/cpython/main/Modules/termios.c
- Python `struct` docs: `H` is `unsigned short`, standard size 2 bytes; native
  mode pads only between members that need alignment.
  https://docs.python.org/3/library/struct.html#format-characters

### Observed vs inferred

- Observed: the ioctl, the struct layout, the SIGWINCH statement, the Python
  wrapper, the `TIOCSWINSZ` constant.
- Inferred: issuing the ioctl on the master fd is the usual server-side choice
  (the man page only says "fd"; either end of a Linux pty refers to the same
  terminal). Verify on the target if the slave is held elsewhere.
- Inference with a hard prerequisite: SIGWINCH reaches the child only when the
  PTY is its controlling terminal and a foreground process group exists. If the
  child was started with plain `openpty()` and never made the PTY controlling,
  the kernel has no foreground group to signal; this is why the controlling-tty
  step in question 5 is also a resize requirement.

### Verdict

On a browser resize, send `{rows, cols}` over the WebSocket and have the server
call `termios.tcsetwinsize(master_fd, (rows, cols))` (or the `TIOCSWINSZ` +
`struct.pack("HHHH", ...)` equivalent). The kernel raises `SIGWINCH` for the
shell/application automatically, provided the PTY is the child's controlling
terminal.

---

## Open items and what would settle them

1. **No project pins.** The directory was empty. If a `requirements.txt` or
   `package.json` is added, re-check the versions against it; the versions above
   are upstream `latest` on 2026-11-27.
2. **Firefox current behavior after a page-level Basic 401.** Not confirmed by a
   Mozilla primary source at current versions. Settle it with a two-minute test
   on the target Firefox build (load a Basic-protected page, open a WS to the same
   host:port, log the upgrade headers) or a Mozilla bug/commit reference.
3. **flask-sock rejection via `before_request`.** Inferred from Flask dispatch
   order. Settle it by hitting the route with and without credentials under the
   chosen server and confirming a 401 without an `Upgrade` response.
4. **Gunicorn sync-worker kill at 30 s.** Inferred from `sync.py` + `arbiter.py`.
   Settle it by running a sync worker with a long-lived WS and watching for
   `WORKER TIMEOUT`.
5. **PTY controlling terminal + SIGWINCH.** The mechanism is documented; the
   project-specific question is whether the child is actually in the foreground
   process group. Settle it with `os.tcgetpgrp(slave_fd)` (or `tcgetpgrp(3)`) and
   a resize test.
