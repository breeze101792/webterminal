# MOD-0001 — `config.py`

| | |
|---|---|
| Module ID | MOD-0001 |
| Purpose | Parse `webterminal.toml` and reject every invalid configuration before any socket is opened. |
| Must not | Import Flask, open sockets, read environment variables implicitly, log or return a secret in an error message. |
| Depends on | Standard library only (`tomllib`, `ipaddress`, `pathlib`, `os`, `stat`, `werkzeug.security` for the hash sanity check). |
| State owned | None. It returns a frozen `Config`. |
| Visibility | Internal to the package; its only consumer is `app.py`. |

## PROVIDES

### `load`

```python
def load(path: pathlib.Path) -> Config
```

| Field | Content |
|---|---|
| Purpose | Read and validate the whole configuration. |
| Parameters | `path`; in; must exist and be readable; the caller owns it. |
| Returns | A frozen `Config`. |
| Raises | `ConfigError(problems: list[str])` with **every** failure, each prefixed by the file path and, when `tomllib` supplies one, the line number. |
| Preconditions | None. |
| Postconditions | Every rule V1–V16 in `contracts/schemas.md` §3 has passed; all derived values in §4 are populated; no secret appears in `problems`. |
| Side effects | Reads one file and, if configured, one key file. No writes. |
| Context | Called once, from `create_app`, before the app is built. Not thread-safe by design: it runs before threads exist. |
| Timing | Bounded by file size; microseconds. |

### `ConfigError`

```python
class ConfigError(Exception):
    problems: list[str]
```

`str(exc)` is the failures joined by `"\n"`, ready to be printed by the CLI
entry point. The message never contains the password hash or the secret key.

## REQUIRES

Nothing. MOD-0001 is a leaf.

## OWNS

Nothing after return. The returned `Config` is immutable (frozen dataclass,
tuples, frozensets, `MappingProxyType` for `target_by_id`).

## INVARIANTS

| # | Invariant |
|---|---|
| I1 | `Config` never contains `None` where a value is required: `certfile is None` iff `keyfile is None`. |
| I2 | `len(allowed_hosts) >= 1`, `len(allowed_networks) >= 1`, `len(targets) >= 1`. |
| I3 | `max_sessions + 8 <= threads`. |
| I4 | `target_by_id` has exactly one entry per element of `targets`. |
| I5 | Every `Target.argv[0]` is absolute and was executable at load time. |
| I6 | `cookie_secure == (certfile is not None)`. |

## ERRORS

| Code | Meaning | When |
|---|---|---|
| `ERR-CFG-0001` | Unreadable file | `OSError` on the config path |
| `ERR-CFG-0002` | TOML syntax error | `tomllib.TOMLDecodeError`, message includes the line |
| `ERR-CFG-0003` | Unknown or missing key | V1, V2 |
| `ERR-CFG-0004` | Bad secret | V3, V4 |
| `ERR-CFG-0005` | Bad password hash | V5 |
| `ERR-CFG-0006` | Bad network list | V6 |
| `ERR-CFG-0007` | Bad host list | V7 |
| `ERR-CFG-0008` | Bad target | V8–V11 |
| `ERR-CFG-0009` | Bad numeric limit or port | V12, V13, V15 |
| `ERR-CFG-0010` | Bad TLS pair | V14 |
| `ERR-CFG-0011` | Config file permissions too open | V16 |

Each code is a stable prefix inside the message, so a test can assert the code
rather than the prose.

## CONCURRENCY

None. Runs before any thread or socket exists.

## RESOURCES

No persistent allocation. One `tomllib` parse of a file under 16 KiB.
**Bounds:** a config file larger than 1 MiB is rejected as `ERR-CFG-0001`
rather than parsed.

## VERIFICATION

| Clause | Method | Test | Where |
|---|---|---|---|
| V1–V16, one case each | host unit test, one table row per rule | T-0001 | host |
| All failures reported at once | host unit test: two broken keys produce two problems | T-0002 | host |
| No secret in an error message | host unit test: assert the hash string absent from `str(exc)` | T-0003 | host |
| I3 (thread budget) | host unit test: `threads=8, max_sessions=2` raises; `=1` passes | T-0004 | host |
| I6 (derived `Secure`) | host unit test: both transports | T-0005 | host |
| File larger than 1 MiB rejected | host unit test | T-0006 | host |
