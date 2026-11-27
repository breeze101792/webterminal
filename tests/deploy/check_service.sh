#!/usr/bin/env bash
# T-0080 … T-0086 — the curl half of the service checklist.
#
# curl can prove the HTTP side: the response headers, the session cookie
# attributes, that every asset the console page references is same-origin, and
# that /api/capacity answers. The steps that need eyes (the transport log line,
# the ssh prompt and MOTD, vim resize, restart orphans, the journal) are printed
# as MANUAL lines.
#
# usage: check_service.sh --base-url URL --target ID [--password PW]
#
#   --base-url  the deployed origin, http:// or https://, e.g. http://127.0.0.1:8080
#   --target    one target id from the config, e.g. ssh-bench-01
#   --password  the login password, else $WEBTERMINAL_PASSWORD, else a tty prompt
#
# exit: 0 every automated check passed, 1 an automated check failed, 2 usage or
# environment error. A MANUAL line never changes the exit status.

set -u
set -o pipefail

FAILED=0
TMPDIR_CHECK=""

usage() {
  sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

die() {
  printf 'check_service.sh: %s\n' "$2" >&2
  exit "$1"
}

ok() {
  printf 'ok:    %s\n' "$*"
}

fail() {
  FAILED=$((FAILED + 1))
  printf 'FAIL:  %s\n' "$*" >&2
}

manual() {
  printf 'MANUAL: %s\n' "$*"
}

cleanup() {
  if [ -n "$TMPDIR_CHECK" ] && [ -d "$TMPDIR_CHECK" ]; then
    rm -rf "$TMPDIR_CHECK"
  fi
}
trap cleanup EXIT

# ----------------------------------------------------------------- arguments

BASE_URL=""
TARGET=""
PASSWORD=""

while [ "$#" -gt 0 ]; do
  case "$1" in
  --base-url)
    [ "$#" -ge 2 ] || die 2 "--base-url needs a value"
    BASE_URL="$2"
    shift 2
    ;;
  --base-url=*)
    BASE_URL="${1#*=}"
    shift
    ;;
  --target)
    [ "$#" -ge 2 ] || die 2 "--target needs a value"
    TARGET="$2"
    shift 2
    ;;
  --target=*)
    TARGET="${1#*=}"
    shift
    ;;
  --password)
    [ "$#" -ge 2 ] || die 2 "--password needs a value"
    PASSWORD="$2"
    shift 2
    ;;
  --password=*)
    PASSWORD="${1#*=}"
    shift
    ;;
  -h | --help)
    usage
    exit 0
    ;;
  *)
    die 2 "unknown argument: $1 (try --help)"
    ;;
  esac
done

[ -n "$BASE_URL" ] || die 2 "--base-url is required"
[ -n "$TARGET" ] || die 2 "--target is required"
command -v curl >/dev/null 2>&1 || die 2 "curl is not installed"

BASE_URL="${BASE_URL%/}"
case "$BASE_URL" in
http://*) SCHEME="http" ;;
https://*) SCHEME="https" ;;
*) die 2 "--base-url must start with http:// or https://" ;;
esac

if [ -z "$PASSWORD" ]; then
  PASSWORD="${WEBTERMINAL_PASSWORD:-}"
fi
if [ -z "$PASSWORD" ]; then
  if [ -t 0 ]; then
    read -rsp 'password: ' PASSWORD
    printf '\n'
  else
    die 2 "no password: pass --password, set WEBTERMINAL_PASSWORD, or run on a tty"
  fi
fi

TMPDIR_CHECK="$(mktemp -d)" || die 2 "cannot create a temporary directory"
BODY="$TMPDIR_CHECK/body"
HEADERS="$TMPDIR_CHECK/headers"
JAR="$TMPDIR_CHECK/cookies"
STATUS=""

# ------------------------------------------------------------------ helpers

# http_get PATH — fill $STATUS, $BODY and $HEADERS; non-zero when curl failed.
http_get() {
  local path="$1"
  local code
  if ! code=$(curl -sS --max-time 15 -b "$JAR" -D "$HEADERS" -o "$BODY" \
    -w '%{http_code}' "$BASE_URL$path"); then
    return 1
  fi
  STATUS="$code"
  return 0
}

# has_header NAME — true when the last response carried that header.
has_header() {
  tr -d '\r' <"$HEADERS" | grep -qi "^$1:"
}

# expect_header NAME VALUE CHECK — CHECK is "has", "contains" or "lacks".
expect_header() {
  local name="$1" value="$2" mode="$3" line
  line=$(tr -d '\r' <"$HEADERS" | grep -i "^$name:" | tail -n 1)
  case "$mode" in
  has)
    [ -n "$line" ] || fail "$4: $name is missing"
    ;;
  contains)
    if [ -z "$line" ]; then
      fail "$4: $name is missing, expected it to contain '$value'"
    elif ! printf '%s\n' "$line" | grep -qF -- "$value"; then
      fail "$4: $name does not contain '$value': $line"
    fi
    ;;
  lacks)
    if [ -n "$line" ] && printf '%s\n' "$line" | grep -qF -- "$value"; then
      fail "$4: $name must not contain '$value': $line"
    fi
    ;;
  esac
}

# ------------------------------------------------------------------- login

printf 'checking %s\n' "$BASE_URL"

if ! code=$(curl -sS --max-time 15 -c "$JAR" -D "$HEADERS" -o "$BODY" \
  -w '%{http_code}' --data-urlencode "password=$PASSWORD" \
  "$BASE_URL/login"); then
  die 1 "T-0080: the login POST did not reach $BASE_URL"
fi
if [ "$code" != "303" ] && [ "$code" != "302" ]; then
  fail "T-0080: POST /login returned $code, expected 303 (wrong password?)"
  printf 'body: %s\n' "$(head -c 200 "$BODY")" >&2
  exit 1
fi
ok "T-0080: POST /login → 303"

# --------------------------------------------------- T-0080 cookie attributes

cookie_line=$(tr -d '\r' <"$HEADERS" | grep -i '^set-cookie: *wt_session=' | tail -n 1)
if [ -z "$cookie_line" ]; then
  fail "T-0080: no Set-Cookie for wt_session on the login response"
else
  for attribute in HttpOnly 'SameSite=Strict' 'Path=/'; do
    if printf '%s\n' "$cookie_line" | grep -qF -- "$attribute"; then
      ok "T-0080: session cookie carries $attribute"
    else
      fail "T-0080: session cookie is missing $attribute: $cookie_line"
    fi
  done
  if [ "$SCHEME" = "https" ]; then
    if printf '%s\n' "$cookie_line" | grep -qF -- 'Secure'; then
      ok "T-0080: session cookie is Secure over TLS"
    else
      fail "T-0080: session cookie lacks Secure over TLS: $cookie_line"
    fi
  elif printf '%s\n' "$cookie_line" | grep -qF -- 'Secure'; then
    fail "T-0080: session cookie is Secure on a plain HTTP login: $cookie_line"
  else
    ok "T-0080: session cookie is not Secure over plain HTTP"
  fi
fi

# ------------------------------------------------ T-0080/T-0082 headers, page

if ! http_get "/"; then
  fail "T-0082: GET / did not answer"
  exit 1
fi
if [ "$STATUS" != "200" ]; then
  fail "T-0082: GET / returned $STATUS, expected 200"
else
  ok "T-0082: GET / → 200"
fi

expect_header "X-Content-Type-Options" "nosniff" contains "T-0080: response headers"
expect_header "Referrer-Policy" "no-referrer" contains "T-0080: response headers"
expect_header "X-Frame-Options" "DENY" contains "T-0080: response headers"
expect_header "Content-Security-Policy" "default-src 'self'" contains "T-0080: response headers"
expect_header "Cache-Control" "no-store" contains "T-0080: response headers"
if has_header "X-Content-Type-Options" &&
  has_header "Referrer-Policy" &&
  has_header "X-Frame-Options" &&
  has_header "Content-Security-Policy" &&
  has_header "Cache-Control"; then
  ok "T-0080: the console response sets the security and cache headers"
fi

if grep -qF -- "\"id\": \"$TARGET\"" "$BODY"; then
  ok "T-0083: the console page knows target '$TARGET'"
else
  fail "T-0083: the console page does not list target '$TARGET'"
fi

# ------------------------------------------------- T-0082 same-origin assets

assets=$(grep -oE '(src|href)="[^"]+"' "$BODY" | sed -E 's/^(src|href)="//; s/"$//' |
  grep -v '^#' | sort -u)
if [ -z "$assets" ]; then
  fail "T-0082: the console page references no assets"
fi

while IFS= read -r asset; do
  [ -n "$asset" ] || continue
  case "$asset" in
  //*)
    fail "T-0082: protocol-relative asset, not same-origin: $asset"
    continue
    ;;
  http://* | https://*)
    fail "T-0082: third-party asset: $asset"
    continue
    ;;
  /*) ;;
  *)
    fail "T-0082: asset path is not absolute: $asset"
    continue
    ;;
  esac
  if http_get "$asset"; then
    if [ "$STATUS" = "200" ]; then
      ok "T-0082: same-origin asset served: $asset"
    else
      fail "T-0082: asset $asset returned $STATUS"
    fi
  else
    fail "T-0082: asset $asset did not answer"
  fi
done <<<"$assets"

# ------------------------------------------------------- T-0083 capacity route

if ! http_get "/api/capacity"; then
  fail "T-0083: GET /api/capacity did not answer"
elif [ "$STATUS" != "200" ]; then
  fail "T-0083: GET /api/capacity returned $STATUS, expected 200"
else
  ok "T-0083: GET /api/capacity → 200"
  json="$(tr -d '\n' <"$BODY")"
  for field in '"max"[[:space:]]*:[[:space:]]*[0-9]+' \
    '"used"[[:space:]]*:[[:space:]]*[0-9]+' \
    '"full"[[:space:]]*:[[:space:]]*(true|false)'; do
    if printf '%s\n' "$json" | grep -Eq "$field"; then
      ok "T-0083: capacity answers ${field%%\[*}"
    else
      fail "T-0083: capacity body is missing ${field%%\[*}: $json"
    fi
  done
fi

# ------------------------------------------------------------------- manual

manual "T-0080 transport line — grep 'webterminal transport=' in the service log
        and expect transport=plain for http, transport=tls for https; the
        cleartext badge must appear on the HTTP login page and never on TLS."
manual "T-0081 restart orphans — open two terminals, run 'systemctl restart
        webterminal'; both sockets must close, 'pgrep -u <user> ssh' must show
        nothing, and the service must answer again."
manual "T-0082 the DevTools half — open DevTools Network with the cache
        disabled and reload the console; every request must be a same-origin
        /static/... request and no third-party request may appear."
manual "T-0083 the fifth tab — open four terminals, then load /login in a fifth
        tab: the page must answer within 1 s and capacity must report full."
manual "T-0084 ssh prompt and MOTD — connect the ssh target that asks for a
        passphrase or password; the prompt must appear in the browser, typing
        must answer it, and the MOTD must follow."
manual "T-0085 vim resize — open vim over ssh, ':e' a wide file, and drag the
        window across the 900 px breakpoint; vim must redraw once at the new
        size with no stray characters, and a tmux status bar must reflow."
manual "T-0086 log accounting — type a distinctive string, run a command, then
        read 'journalctl -u webterminal'; start and end lines must carry
        sid/target/pid/peer/reason, and the typed string must not appear."

# ------------------------------------------------------------------ summary

if [ "$FAILED" -gt 0 ]; then
  printf '\n%d automated check(s) failed\n' "$FAILED" >&2
  exit 1
fi
printf '\nautomated checks passed; run the MANUAL lines above before signing off\n'
exit 0
