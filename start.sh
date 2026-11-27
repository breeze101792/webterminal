#!/usr/bin/env bash
#
# start.sh — set up the Python environment (if needed) and run the web terminal.
#
# Usage:
#   ./start.sh                    run gunicorn (first run creates the config)
#   ./start.sh --debug            Flask dev server with reload (local only)
#   ./start.sh --host 127.0.0.1   override the bind address
#   ./start.sh --port 8080        override the port
#   ./start.sh --restart          stop the instance from this folder on that port, then run
#   ./start.sh --config PATH      use another config file
#   ./start.sh init               create .venv_<host> and install, then exit
#   ./start.sh test [-q]          run the test suite
#   ./start.sh test deploy        print the deployment checklist paths
#   ./start.sh check | status     validate the config, print derived values
#   ./start.sh passwd             prompt twice, print the password_hash line
#   ./start.sh secret             print a 32-byte base64 key and the chmod line
#   ./start.sh cert --host IP     write cert.pem/key.pem with a SAN for IP
#   ./start.sh vendor             re-fetch the vendored xterm files
#   ./start.sh -h | --help        this help
#
# Global flags come before the target; anything after the target belongs to it.
#
# Environment (a flag wins over the variable; both win over the config file):
#   WEBTERMINAL_CONFIG / CONFIG   config path, default ./webterminal.toml
#   HOST                          bind address
#   PORT                          port
#   DEBUG=1                       same as --debug
#   WEBTERMINAL_VENV              use a different environment directory
#
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"
ROOT="$(pwd -P)"
VENDOR="$ROOT/src/webterminal/static/vendor"

VENV_DIR="${WEBTERMINAL_VENV:-$ROOT/.venv_$(hostname)}"
PY="$VENV_DIR/bin/python"
STAMP="$VENV_DIR/.pyproject.sha256"

TERM_TIMEOUT=6

CONFIG="${CONFIG:-${WEBTERMINAL_CONFIG:-$ROOT/webterminal.toml}}"
HOST_OPT=""
PORT_OPT=""
DEV=0
RESTART=0
TARGET=""

# Pinned tarballs; a version bump edits the URLs, the sums below, and the table
# in docs/operations/repos.md together.
XTERM_URL="https://registry.npmjs.org/@xterm/xterm/-/xterm-6.0.0.tgz"
ADDON_FIT_URL="https://registry.npmjs.org/@xterm/addon-fit/-/addon-fit-0.11.0.tgz"

XTERM_JS_SHA256="14903579ff54664cd72f8e8699e6961a6272c21863ec1c3b118cdc8af5d4a972"
XTERM_CSS_SHA256="854a7c0fb70e8b1a083c16797ab827299fb18744f5ad34f227b48337e33293c6"
ADDON_FIT_JS_SHA256="ba3ea256ce0620a0992a197d6c9baea64823fc93d8da07a9e366ca9943c18527"
LICENSE_XTERM_SHA256="b569f629d00f2626a8100df2a1798210535621e42164dfd426a6fe5aac7b0ccd"
LICENSE_ADDON_FIT_SHA256="e256f01188af527e4d06d21d06fbf785ae9c50d4b328bf03cbe0ba7f0aa4228f"

usage() {
  sed -n '2,30p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

die() {
  echo "start.sh: $*" >&2
  exit 1
}

# --- 1. Parse flags, then the optional target --------------------------------
while [ "$#" -gt 0 ]; do
  case "$1" in
    --config)
      [ "$#" -ge 2 ] || die "--config needs a path"
      CONFIG="$2"; shift 2 ;;
    --config=*) CONFIG="${1#*=}"; shift ;;
    --host|-H)
      [ "$#" -ge 2 ] || die "--host needs an address"
      HOST_OPT="$2"; shift 2 ;;
    --host=*) HOST_OPT="${1#*=}"; shift ;;
    --port|-p)
      [ "$#" -ge 2 ] || die "--port needs a number"
      PORT_OPT="$2"; shift 2 ;;
    --port=*) PORT_OPT="${1#*=}"; shift ;;
    --debug) DEV=1; shift ;;
    --restart) RESTART=1; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; break ;;
    -*)
      echo "unknown option: $1" >&2
      echo >&2
      usage >&2
      exit 2 ;;
    *)
      TARGET="$1"; shift; break ;;
  esac
done

if [ -n "${DEBUG:-}" ] && [ "${DEBUG}" != "0" ]; then
  DEV=1
fi

# --- 2. Environment ----------------------------------------------------------
ensure_env() {
  if [ ! -x "$PY" ]; then
    echo ">> creating python virtualenv at $VENV_DIR"
    python3 -m venv "$VENV_DIR"
  fi
  local want
  want="$(sha256sum "$ROOT/pyproject.toml" | cut -d' ' -f1)"
  if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP" 2>/dev/null || true)" != "$want" ] ||
     ! "$PY" -c 'import flask' 2>/dev/null; then
    echo ">> installing dependencies from pyproject.toml"
    "$PY" -m pip install --quiet --disable-pip-version-check -e '.[dev]'
    printf '%s\n' "$want" > "$STAMP"
  fi
}

# First run: build the config from the example, with a password, a signing key,
# host names, client networks and the target programs found on this machine.
ensure_config() {
  [ -f "$CONFIG" ] && return 0
  local template="$ROOT/webterminal.example.toml"
  if [ ! -f "$template" ]; then
    echo "start.sh: no config at $CONFIG and no template at $template" >&2
    return 1
  fi
  if [ ! -t 0 ]; then
    echo "start.sh: no config at $CONFIG and no terminal to set it up" >&2
    echo "          copy $template to $CONFIG, then run ./start.sh passwd" >&2
    return 1
  fi
  echo ">> first run: creating $CONFIG from $(basename "$template")"
  "$PY" -m webterminal bootstrap --config "$CONFIG" --from "$template" || return 1
  echo
}

# Print the values gunicorn needs as shell assignments. The app validates the
# whole file; this reads only the five keys the command line carries.
config_values() {
  "$PY" - "$1" <<'PYEOF'
import shlex
import sys
import tomllib

path = sys.argv[1]
try:
    with open(path, "rb") as handle:
        server = tomllib.load(handle).get("server", {})
except OSError as exc:
    raise SystemExit(f"start.sh: cannot read {path}: {exc}")
except tomllib.TOMLDecodeError as exc:
    raise SystemExit(f"start.sh: {path} is not valid TOML: {exc}")

values = {
    "BIND": server.get("bind", "0.0.0.0"),
    "PORT": server.get("port", 8080),
    "THREADS": server.get("threads", 16),
    "CERTFILE": server.get("certfile", ""),
    "KEYFILE": server.get("keyfile", ""),
}
for name, value in values.items():
    print(f"{name}={shlex.quote(str(value))}")
PYEOF
}

# --- 3. Restart: stop only the instance started from this folder -------------
server_pids_on_port() {
  local port="$1" pid cwd
  for pid in $(pgrep -f 'webterminal' 2>/dev/null || true); do
    [ "$pid" = "$$" ] && continue
    cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
    [ "$cwd" = "$ROOT" ] || continue
    ss -tlnpH "sport = :$port" 2>/dev/null | grep -q "pid=$pid," || continue
    echo "$pid"
  done
}

kill_previous() {
  local port="$1" pids p deadline ppid master_pids
  pids="$(server_pids_on_port "$port")"
  if [ -z "$pids" ]; then
    echo ">> no webterminal instance on port ${port}; nothing to stop"
    return 0
  fi
  # Signal the gunicorn master only: TERM to the worker would be answered by a
  # respawn. The master is the pid in the set whose parent is not in the set.
  master_pids=""
  for p in $pids; do
    ppid="$(awk '/^PPid:/{print $2}' "/proc/$p/status" 2>/dev/null || true)"
    if ! printf '%s\n' "$pids" | grep -qx "${ppid:-}"; then
      master_pids="$master_pids $p"
    fi
  done
  [ -n "${master_pids// /}" ] || master_pids="$pids"
  echo ">> stopping the previous instance on port ${port} (pid $(echo "$master_pids" | tr -s ' ' | sed 's/^ //'))"
  for p in $master_pids; do kill -TERM "$p" 2>/dev/null || true; done
  deadline=$(( $(date +%s) + TERM_TIMEOUT ))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    sleep 0.2
    pids="$(server_pids_on_port "$port")"
    [ -z "$pids" ] && { echo ">> previous instance stopped"; return 0; }
  done
  echo ">> previous instance did not exit within ${TERM_TIMEOUT}s; sending SIGKILL" >&2
  for p in $pids; do kill -KILL "$p" 2>/dev/null || true; done
}

# --- 4. Targets --------------------------------------------------------------
do_init() {
  ensure_env
  if [ ! -f "$CONFIG" ]; then
    if [ -t 0 ]; then
      ensure_config
    else
      echo ">> no config yet; run ./start.sh once in a terminal to create it"
    fi
  fi
  echo ">> environment ready at $VENV_DIR"
}

do_run() {
  ensure_env
  ensure_config || die "no usable config; see the message above"
  eval "$(config_values "$CONFIG")"
  if [ -n "$HOST_OPT" ]; then BIND="$HOST_OPT"; fi
  if [ -n "$PORT_OPT" ]; then PORT="$PORT_OPT"; fi

  # The app derives the accepted Origin set from the effective port, so the
  # override has to reach it, not just gunicorn.
  export WEBTERMINAL_CONFIG="$CONFIG" WEBTERMINAL_BIND="$BIND" WEBTERMINAL_PORT="$PORT"

  if [ "$RESTART" = 1 ]; then kill_previous "$PORT"; fi

  # gunicorn wants an IPv6 literal in brackets; an IPv4 address is passed as is.
  local bind="$BIND"
  case "$bind" in *:*) bind="[$bind]" ;; esac

  # One worker always: a second doubles max_sessions and splits the registry.
  # --max-requests 0: a finite value makes a worker exit and drop open terminals.
  # --graceful-timeout 15 exceeds the 9 s teardown budget, under systemd's 20.
  local args=(
    --workers 1
    --worker-class gthread
    --threads "$THREADS"
    --bind "$bind:$PORT"
    --graceful-timeout 15
    --max-requests 0
    --access-logfile -
  )
  if [ -n "$CERTFILE" ] && [ -n "$KEYFILE" ]; then
    args+=(--certfile "$CERTFILE" --keyfile "$KEYFILE")
  fi

  echo ">> starting webterminal on http://${BIND}:${PORT}"
  exec "$VENV_DIR/bin/gunicorn" "${args[@]}" 'webterminal.app:build()'
}

do_dev() {
  ensure_env
  ensure_config || die "no usable config; see the message above"
  eval "$(config_values "$CONFIG")"
  if [ -n "$HOST_OPT" ]; then BIND="$HOST_OPT"; fi
  if [ -n "$PORT_OPT" ]; then PORT="$PORT_OPT"; fi
  export WEBTERMINAL_CONFIG="$CONFIG" WEBTERMINAL_BIND="$BIND" WEBTERMINAL_PORT="$PORT"

  echo ">> Flask dev server is single-threaded; a terminal blocks every other request. Not for use."
  echo ">> starting webterminal (debug) on http://${BIND}:${PORT}"
  exec "$PY" -m flask --app 'webterminal.app:build()' run \
    --debug --host "$BIND" --port "$PORT"
}

do_test() {
  if [ "${1:-}" = "deploy" ]; then
    echo "$ROOT/tests/deploy/check_browser.md"
    echo "$ROOT/tests/deploy/check_service.sh"
    exit 0
  fi
  ensure_env
  exec "$PY" -m pytest "$@"
}

do_check() {
  ensure_env
  [ -f "$CONFIG" ] || die "no config at $CONFIG"
  export WEBTERMINAL_CONFIG="$CONFIG"
  exec "$PY" -m webterminal check --config "$CONFIG"
}

do_cli() {
  ensure_env
  export WEBTERMINAL_CONFIG="$CONFIG"
  exec "$PY" -m webterminal "$@"
}

do_vendor() {
  local tmp
  tmp="$(mktemp -d)"
  trap 'rm -rf "${tmp:-}"' EXIT
  mkdir -p "$tmp/core" "$tmp/addon"

  echo ">> fetching @xterm/xterm 6.0.0"
  curl -fsSL "$XTERM_URL" -o "$tmp/xterm.tgz"
  echo ">> fetching @xterm/addon-fit 0.11.0"
  curl -fsSL "$ADDON_FIT_URL" -o "$tmp/addon.tgz"
  tar -xzf "$tmp/xterm.tgz" -C "$tmp/core"
  tar -xzf "$tmp/addon.tgz" -C "$tmp/addon"

  check_sha256() {
    local file="$1" want="$2" got
    got="$(sha256sum "$file" | cut -d' ' -f1)"
    [ "$got" = "$want" ] || die "sha256 mismatch for $file: want $want, got $got"
  }
  check_sha256 "$tmp/core/package/lib/xterm.js" "$XTERM_JS_SHA256"
  check_sha256 "$tmp/core/package/css/xterm.css" "$XTERM_CSS_SHA256"
  check_sha256 "$tmp/addon/package/lib/addon-fit.js" "$ADDON_FIT_JS_SHA256"
  check_sha256 "$tmp/core/package/LICENSE" "$LICENSE_XTERM_SHA256"
  check_sha256 "$tmp/addon/package/LICENSE" "$LICENSE_ADDON_FIT_SHA256"

  mkdir -p "$VENDOR"
  install -m 0644 "$tmp/core/package/lib/xterm.js" "$VENDOR/xterm.js"
  install -m 0644 "$tmp/core/package/css/xterm.css" "$VENDOR/xterm.css"
  install -m 0644 "$tmp/addon/package/lib/addon-fit.js" "$VENDOR/addon-fit.js"
  install -m 0644 "$tmp/core/package/LICENSE" "$VENDOR/LICENSE.xterm"
  install -m 0644 "$tmp/addon/package/LICENSE" "$VENDOR/LICENSE.addon-fit"
  echo ">> 5 files verified in $VENDOR"
}

if [ -z "$TARGET" ]; then
  if [ "$DEV" = 1 ]; then TARGET=dev; else TARGET=run; fi
fi

case "$TARGET" in
  init) do_init ;;
  run) do_run ;;
  dev) do_dev ;;
  test) do_test "$@" ;;
  check|status) do_check ;;
  passwd|secret|cert) do_cli "$TARGET" "$@" ;;
  vendor) do_vendor ;;
  *)
    echo "unknown target: $TARGET" >&2
    echo >&2
    usage >&2
    exit 2 ;;
esac
