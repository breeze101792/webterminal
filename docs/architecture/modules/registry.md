# MOD-0003 — `registry.py`

| | |
|---|---|
| Module ID | MOD-0003 |
| Purpose | Own the session table: atomic capacity reservation, lookup, release, and a leak sweep. |
| Must not | Import `views` or `terminal`; call into a session beyond reading its `done` attribute; fork or touch a socket. |
| Depends on | Standard library (`threading`, `time`, `secrets`, `dataclasses`). |
| State owned | The slot dict and its one lock, for the process lifetime. |
| Visibility | Internal; used by `views.py`. |

## PROVIDES

### `Registry.__init__`

```python
def __init__(self, max_sessions: int) -> None
```

Precondition: `max_sessions >= 1` (validated by MOD-0001). Owns the lock; the
lock is a plain `threading.Lock`, never held across `fork()`.

### `reserve`

```python
def reserve(self) -> Slot
```

| Field | Content |
|---|---|
| Purpose | Atomically check capacity and claim a slot, **before** any fork. |
| Returns | A `Slot` with a fresh 128-bit `id`, `created=now`, `session=None`. |
| Raises | `CapacityReached` when `len(slots) >= max_sessions` after a sweep attempt. |
| Preconditions | None. |
| Postconditions | The returned slot counts against capacity immediately, even though no session is attached yet. |
| Side effects | May run `sweep` under the same lock (at most once per 10 s, and always when full). |
| Context | Any thread; may block for the duration of a dict operation only. |
| Timing | Microseconds plus an occasional sweep of at most `max_sessions` entries. |

### `attach`

```python
def attach(self, slot: Slot, session: object) -> None
```

Records the session on the slot. Idempotent; a second call is a no-op, so a
view that attaches twice does not corrupt anything.

### `release`

```python
def release(self, slot: Slot) -> None
```

Removes the slot by id. Idempotent: releasing an already-removed slot is a
no-op, because two cleanup paths (view `finally`, supervisor `finally`) can
both run.

### `full`

```python
def full(self) -> bool
```

A read-only capacity report for `/api/capacity`. Advisory: the gate uses
`reserve`, which is authoritative.

### `snapshot`

```python
def snapshot(self) -> list[Slot]
```

A copy for logging and the capacity JSON. Never returns the live dict.

### `sweep`

```python
def sweep(self, now: float, reserve_grace_s: float) -> list[str]
```

| Removes | When |
|---|---|
| A slot whose `session is None` | Older than `reserve_grace_s` (30 s): a view reserved and died between reserve and attach |
| A slot whose `session.done` is true | The session finished but the view's `finally` has not run (a stuck view) |

Every removal logs WARNING with the slot id and the reason: a leak is a bug, not
routine.

## REQUIRES

Nothing.

## OWNS

| State | Protected by |
|---|---|
| `_slots: dict[str, Slot]` | `_lock` |
| `_lock: threading.Lock` | — |
| `_last_sweep: float` | `_lock` |
| `_max: int` | immutable after `__init__` |

## INVARIANTS

| # | Invariant |
|---|---|
| I1 | `len(_slots) <= _max` at every instant, including between reserve and attach. |
| I2 | No slot id is ever reused or exposed to the client; it appears only in logs. |
| I3 | `release` is safe to call twice and from two threads. |
| I4 | No method holds the lock while calling anything that can block or fork. |
| I5 | `full()` is a hint, never a guarantee: two threads can both see `False` and only one `reserve()` succeeds. |

## ERRORS

| Code | Meaning | When |
|---|---|---|
| `CapacityReached` | No slot available | `reserve` after a sweep |
| `ERR-REG-0001` | Unknown slot | `attach`/`release` with a slot not in the table; logged at WARNING, not raised |

## CONCURRENCY

| Method | Context | Atomic |
|---|---|---|
| `reserve` | any thread | yes: check and insert under one lock |
| `full` | any thread | yes per call |
| `attach`, `release` | any thread | yes; both idempotent |
| `sweep` | called from `reserve` only | under the same lock as the caller |

The lock is never held across `fork()`. `views.py` calls `reserve()` and
releases the lock before calling `start()`.

## RESOURCES

One dict entry per slot: id (32 chars), float, and one object reference. Eight
slots is under 2 KiB. No threads.

## VERIFICATION

| Clause | Invariant/method | Test | Where |
|---|---|---|---|
| I1 under 8 concurrent `reserve()` calls at `max=4`, and 16 at `max=8` | host test with N threads, assert exactly `max` succeed | T-0020 | host |
| `release` idempotent, from two threads | host test | T-0021 | host |
| Sweep removes an unattached slot older than 30 s | host test with a fake clock | T-0022 | host |
| No lock held across `fork` | inspection + host test that `reserve` returns before a fake `start` blocks | T-0023 | host |
| `full()` after release is `False` | host test | T-0024 | host |
