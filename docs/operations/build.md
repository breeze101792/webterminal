# Build

## 1. Toolchain

| Item | Value |
|---|---|
| Python | 3.11 or newer (`os.login_tty`, `termios.tcsetwinsize`) |
| OS | Linux, with `/dev/pts` mounted |
| Environment | `start.sh` creates `.venv_<hostname>` inline on first run and reinstalls when `pyproject.toml` changes, matching the web apps (`webapp/notebook-server`, `webapp/dashboard`). `WEBTERMINAL_VENV` overrides the directory |
| Node | Not required at build time for the app. Only to fetch the two vendored xterm files, once, when their versions change |
| Web server | gunicorn, one worker, gthread |

## 2. Manifest (written by `build`)

`pyproject.toml`, setuptools backend, package at `src/webterminal`:

```toml
[project]
requires-python = ">=3.11"
dependencies = [
  "flask==3.1.3",
  "flask-sock==0.7.0",
  "simple-websocket==1.1.0",
  "gunicorn==23.0.0",
  "werkzeug==3.1.9",
]

[project.optional-dependencies]
dev = ["pytest>=8.0", "websockets>=13"]   # websockets is test-only

[project.scripts]
webterminal = "webterminal.app:cli"
```

Every runtime dependency is an exact pin, because the whole set is what the
suite was verified against: `flask-sock` 0.7.0 for the handshake ordering and
the `receive(timeout=)` behaviour (`research/pty-web-terminal-facts.md` §1),
`simple-websocket` for the blocking send that forces the stall watchdog.
`websockets` appears only in the test extra, so the harness can read the HTTP
status of a refused upgrade. Bump a pin deliberately, run `./start.sh test`, and
record it in `repos.md`.

`dev` is an optional-dependency extra, not a PEP 735 group: `start.sh` installs
with `pip install -e '.[dev]'`, so an extra is what pip reads.

## 3. Vendored assets

| Target path | Source | Version |
|---|---|---|
| `src/webterminal/static/vendor/xterm.js` | `@xterm/xterm@6.0.0/lib/xterm.js` | 6.0.0 |
| `src/webterminal/static/vendor/xterm.css` | `@xterm/xterm@6.0.0/css/xterm.css` | 6.0.0 |
| `src/webterminal/static/vendor/addon-fit.js` | `@xterm/addon-fit@0.11.0/lib/addon-fit.js` | 0.11.0 |
| `src/webterminal/static/vendor/LICENSE.xterm` | core tarball `LICENSE` | 6.0.0 |
| `src/webterminal/static/vendor/LICENSE.addon-fit` | addon tarball `LICENSE` | 0.11.0 |

Fetched once with `./start.sh vendor` (`npm pack` + `tar -x`, or `curl` from the
registry with the version in the path), committed, and never fetched again at
runtime. `operations/repos.md` records the URLs. A version bump is a deliberate
edit of both the path and the version, not a range.

## 4. `start.sh`

Same shape as the web apps in `webapp/` (`notebook-server`, `dashboard`,
`travelplan`): with no target it creates the environment if needed and runs the
server. Flags override the config file; the environment is per host and lives
inside `start.sh`, not a separate helper script.

| Invocation | Does |
|---|---|
| `./start.sh` | Create the environment if needed, then run gunicorn from `./webterminal.toml` |
| `./start.sh --debug` | Flask dev server with reload; prints that it is single-threaded and not for use |
| `./start.sh --host H` / `--port P` | Override `server.bind` / `server.port` for this run |
| `./start.sh --config PATH` | Use another config file |
| `./start.sh --restart` | Stop the instance started from this folder on that port (SIGTERM, then SIGKILL after 6 s), then run |
| `./start.sh init` | Create the environment and install, then exit |
| `./start.sh run` | Explicit form of the default |
| `./start.sh test [args]` | `python -m pytest <args>` |
| `./start.sh test deploy` | Print the two checklist paths in `tests/deploy/`; does not run them |
| `./start.sh check` / `status` | Validate the config, print the derived values (never the secret), exit non-zero on any problem |
| `./start.sh passwd` | Prompt twice without echo, print the `password_hash` line |
| `./start.sh secret` | Print a 32-byte base64 key and the `chmod 600` line |
| `./start.sh cert --host <ip>` | Write `cert.pem` and `key.pem` with a SAN for that address |
| `./start.sh vendor` | Re-fetch the vendored xterm files at the pinned versions and verify five sha256 sums |
| `./start.sh -h` / `--help` | Print the usage, exit 0 |

Global flags (`--config`, `--host`, `--port`, `--debug`, `--restart`) come
before the target; anything after the target belongs to it, which is what makes
`cert --host <ip>` and `test -q` work. `-h` exits 0; an unknown option or target
prints the usage and exits 2.

Environment, lowest precedence first: the config file, then the variable, then
the flag.

| Variable | Meaning |
|---|---|
| `WEBTERMINAL_CONFIG` / `CONFIG` | Config path; default `./webterminal.toml` |
| `HOST` | Bind address; overrides `server.bind` |
| `PORT` | Port; overrides `server.port` |
| `DEBUG=1` | Same as `--debug` |
| `WEBTERMINAL_VENV` | Use a different environment directory |

`--host` and `--port` are exported to the app as `WEBTERMINAL_BIND` and
`WEBTERMINAL_PORT`, because `config.load` derives the accepted `Origin` set from
the **effective** port. Overriding only gunicorn would leave the Origin check
comparing against the file's port.

The environment is `.venv_<hostname>`. On every run `start.sh` compares the
sha256 of `pyproject.toml` with a stamp inside the venv and reinstalls
`-e '.[dev]'` when it differs, so a dependency change needs no manual step. A
missing venv is created with `python3 -m venv`.

**First run.** `./start.sh` with no config copies `webterminal.example.toml` to
`webterminal.toml` (mode 600) and fills what the template cannot know: it asks
twice for the password and stores only the scrypt hash, generates the signing
key, sets `allowed_hosts` from the machine's hostname and primary address plus
loopback (all at the configured port), keeps the template's `[allow].clients` and appends loopback
plus the primary address's /24 when they are missing, resolves every target's `argv[0]` with `shutil.which`
and drops a target whose program is missing, and points each `cwd` at the
user's home. It then validates the result and prints the derived values, so the
first login works without editing anything. Review the two allowlists before
exposing the port.

Without a terminal (systemd, CI, a piped stdin) the bootstrap refuses rather than
blocking: copy the example to the config path and run `./start.sh passwd`.

`run` builds exactly this:

```
gunicorn \
  --workers 1 \
  --worker-class gthread \
  --threads "$(server.threads)" \
  --bind "$(server.bind):$(server.port)" \
  --graceful-timeout 15 \
  --max-requests 0 \
  --access-logfile - \
  [--certfile C --keyfile K] \
  'webterminal.app:build()'
```

Rules encoded in the script, not left to the operator:

| Rule | Reason |
|---|---|
| `--workers 1` always | Two workers double `max_sessions` and split the registry (MOD-0006 I5) |
| `--threads` read from the config | The value validated against `max_sessions` must be the value gunicorn uses |
| `--max-requests 0` | A finite value makes a worker exit and drop open terminals |
| `--graceful-timeout 15` | Must exceed the session teardown budget (`close_grace_s` 5 s + join) |
| cert flags only when both are set | A half-TLS mode is a config error already |
| No `--preload` | Nothing to gain with one worker; keeps the test and dev paths identical |

## 5. Local development loop

1. `./start.sh init`
2. `./start.sh passwd` → paste the hash into `webterminal.toml`
3. `./start.sh check`
4. `./start.sh run` (or `dev` while iterating on the page)
5. `./start.sh test` before every handoff

For a session test without a browser, the integration fixture in
`testing/TEST_PLAN.md` §2 starts the same gunicorn command on a free port.

## 6. What `build` must not change

| Not changed | Why |
|---|---|
| The frame types in `contracts/protocols.md` | The page and the server are two sides of one contract; a change needs this doc updated first |
| The close-code table | The UI maps specific codes to copy; a new code silently becomes "Connection lost" |
| The `80×24` start and the first-resize rule | The UI sends its real size on `open`; the fallback is what makes the ordering unambiguous |
| The config key names | `start.sh`, the systemd unit, and the validation table all read them |
