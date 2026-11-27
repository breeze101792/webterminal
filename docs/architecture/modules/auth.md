# MOD-0002 — `auth.py`

| | |
|---|---|
| Module ID | MOD-0002 |
| Purpose | Security predicates with no I/O: client-network membership, Host/Origin agreement, password check, cookie payload and validity. |
| Must not | Import Flask or `request`; read files; log; store a cleartext password; return a secret. |
| Depends on | Standard library, `werkzeug.security` (`check_password_hash`). |
| State owned | A bounded failed-attempt table (the throttle) and the lock that guards it. Nothing else. |
| Visibility | Internal; called by `app.py` (request gate) and `views.py` (WS re-check, login). |

Pure functions are used twice on purpose: the same predicate gates the HTTP
request and re-checks inside the WebSocket view before any fork
(REQ-AUTH-005). Two call sites, one implementation.

## PROVIDES

### `client_in_networks`

```python
def client_in_networks(
    remote_addr: str | None,
    networks: tuple[IPv4Network | IPv6Network, ...],
) -> bool
```

| Field | Content |
|---|---|
| Purpose | Decide whether the peer address is allowed. |
| Parameters | `remote_addr` from the WSGI environ; may be `None` or `""`; `networks`; not empty (validated upstream). |
| Returns | `True` only when the address parses and is contained in at least one network. |
| Rules | `::ffff:a.b.c.d` is normalised to the IPv4 address before comparison. IPv4 and IPv6 networks are both honoured. `None`, `""`, a hostname, or a parse failure returns `False` (deny). |
| Postconditions | Never raises. |
| Context | Any thread; reentrant; does not block. |
| Timing | No I/O; microseconds. |

### `host_ok`

```python
def host_ok(host: str | None, allowed_hosts: frozenset[str]) -> bool
```

`True` when `host` is present, lowercased, and either exactly in
`allowed_hosts` or is a `host:port` entry present in the set. A `host` entry in
the config also matches `host:<server.port>`, which is resolved by the caller
passing both spellings into the set (see `contracts/schemas.md` §4).

### `origin_ok`

```python
def origin_ok(
    origin: str | None,
    allowed_hosts: frozenset[str],
    secure: bool,
    required: bool,
) -> bool
```

| Field | Content |
|---|---|
| Purpose | Reject cross-origin WebSocket upgrades and cross-site login POSTs, and DNS rebinding. |
| Rules | Absent `origin` → `False` when `required`, `True` when not. Parsed `origin` must have scheme `https` iff `secure`, and its `host[:port]` must be in `allowed_hosts`. Any parse failure → `False`. |
| Callers | WS view: `required=True`. Login POST: `required=False` (a cross-site login POST only logs the single user in as themselves). |

### `password_matches`

```python
def password_matches(password_hash: str, cleartext: str) -> bool
```

| Field | Content |
|---|---|
| Purpose | Constant-time-ish verification of the submitted password against the stored hash. |
| Returns | `check_password_hash`'s boolean. `False` for an empty password. |
| Raises | Nothing; a malformed hash from the environment returns `False` (startup validation should have caught it). |
| Side effects | CPU only. scrypt at the default Werkzeug cost is the throttle. |
| Timing | About 50–100 ms at default parameters; the view adds a fixed delay to reach the 300 ms floor (REQ-AUTH-002). |

### `cookie_payload`

```python
def cookie_payload(password_hash: str, ttl_s: int, now: float) -> dict[str, object]
```

Returns `{"exp": int(now + ttl_s), "pw": <first 16 hex of sha256(password_hash)>}`.
Flask signs it; this function only builds the payload.

### `cookie_valid`

```python
def cookie_valid(payload: Mapping[str, object], password_hash: str, now: float) -> bool
```

| Rules | `False` if `exp` is missing, not an `int`, or `<= now`; `False` if `pw` is missing or does not equal the current tag. Both checks use `hmac.compare_digest`. |
| Effect | Changing `password_hash` invalidates every outstanding cookie (REQ-AUTH-003). |

## REQUIRES

`werkzeug.security.check_password_hash` only.

### `Throttle`

```python
class Throttle:
    def __init__(self, window_s: float = 60, max_failures: int = 5,
                 max_entries: int = 1024) -> None
    def retry_after(self, client: str, now: float) -> int
    def record_failure(self, client: str, now: float) -> None
    def record_success(self, client: str) -> None
```

| Field | Content |
|---|---|
| Purpose | Bound failed login attempts per client without a permanent lockout (REQ-AUTH-007). |
| `client` | The request's peer address, already normalised by the caller: IPv4, or an IPv6 /64 prefix. This function does not parse addresses. |
| `retry_after` | `0` when the client may attempt now; otherwise the whole seconds remaining in its fixed 60 s window, for `Retry-After`. |
| `record_failure` | Appends `now` to the client's list, drops entries older than the window, and prunes the whole table when it exceeds `max_entries` (oldest window first). |
| `record_success` | Removes the client's entry. |
| Postconditions | `len(table) <= max_entries`; no entry holds a timestamp older than `window_s`. |
| Side effects | Memory only. |
| Context | Any thread; the table and one `threading.Lock` are the only mutable state in this module. |
| Timing | Bounded by `max_failures` per entry; microseconds. |

The window is fixed, not sliding: the 6th failure in a window starts the 60 s
refusal, and the counter resets when the window expires. That caps a
self-inflicted lockout at 60 s, which is the trade against RISK-0002.

## OWNS

| State | Protected by |
|---|---|
| `Throttle._failures: dict[str, list[float]]` | `Throttle._lock` |
| `Throttle._lock` | — |

No module-level mutable state otherwise (this matters: a cache of the allowlist
or the config here would be a second source of truth across a restart).

## INVARIANTS

| # | Invariant |
|---|---|
| I1 | No function raises on untrusted input; every path returns a bool. |
| I2 | `client_in_networks` is deny-by-default: an empty `networks` tuple returns `False`. |
| I3 | `origin_ok(..., secure=True)` never accepts an `http` origin, and the converse. |
| I4 | `cookie_valid` returns `False` when `password_hash` changes, for every payload. |
| I5 | `Throttle` never holds more than `max_entries` keys, and `retry_after` never returns a value above `window_s` or below `0`. |

## ERRORS

No exceptions by design. A raising predicate on the request path would turn a
bad header into a 500, which is the wrong answer to "is this allowed?".

## CONCURRENCY

Reentrant predicates: no state, no locks, no I/O.

`Throttle` is the exception: one `threading.Lock` guards one dict. No lock is
held across `check_password_hash`, and no method blocks. The lock order is
"throttle, then nothing" — the throttle is never held while calling another
module.

## RESOURCES

No allocations that outlive the call, except `Throttle`'s table: at most 1024
keys × at most 5 timestamps × 8 bytes, under 64 KiB. `password_matches`
allocates per Werkzeug's implementation; bounded by the hash parameters.

## VERIFICATION

| Clause | Method | Test | Where |
|---|---|---|---|
| CIDR: v4 inside, v4 outside, v6, `::ffff:` mapped, `None`, `""`, hostname, empty tuple | host unit test, parameterised | T-0010 | host |
| Host: exact, `host:port`, uppercase input, foreign host, absent | host unit test | T-0011 | host |
| Origin: matching http, matching https, scheme mismatch, foreign host, absent with `required` both ways | host unit test | T-0012 | host |
| Password: correct, wrong, empty, malformed hash | host unit test | T-0013 | host |
| Cookie: valid, expired, tampered `pw`, wrong type for `exp` | host unit test | T-0014 | host |
| Password change invalidates | host unit test: issue with hash A, validate with hash B | T-0015 | host |
| Throttle: 5 failures pass, 6th returns `retry_after > 0`, success clears, window expiry clears | host unit test with a fake clock | T-0016 | host |
| Throttle table stays bounded; IPv6 /64 keying is done by the caller | host unit test: 5000 distinct clients | T-0017 | host |
