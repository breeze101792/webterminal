# MOD-0004 — `terminal.py`

| | |
|---|---|
| Module ID | MOD-0004 |
| Purpose | Own one PTY from fork to reap: the child, the master fd, the input and output queues, resize, teardown. |
| Must not | Import Flask, `views`, or `registry`; touch a WebSocket; know about cookies, HTTP, or HTML. |
| Depends on | Standard library (`os`, `pty`, `termios`, `selectors`, `signal`, `threading`, `queue`, `time`, `ctypes` for `prctl`). `config.Target` and `config.Limits` as types only (`architecture/data-model.md` §2, §2a). |
| State owned | The master fd, the child pid, the queues, and the session state, from `start()` to `REAPED`. |
| Visibility | Internal; used by `views.py`, which never touches the fd. |

This is the module the whole design exists to keep honest. It is testable
against a fake sender and a real `/bin/bash` or `ssh`, with no Flask and no
socket.

## PROVIDES

### `TerminalSession.__init__`

```python
def __init__(self, target: Target, limits: Limits, stopping: threading.Event) -> None
```

Creates queues and events only. No thread, no fd, no fork.

### `start`

```python
def start(self, timeout: float = 5.0) -> int
```

| Field | Content |
|---|---|
| Purpose | Fork the target under a controlling PTY and start the supervisor thread. |
| Returns | The child pid. |
| Raises | `SpawnError(reason)` if `openpty`, `fork`, or the child's readiness handshake fails within `timeout`. Nothing is left running. |
| Preconditions | Called from the view thread; the slot is already reserved; the session is `ACCEPT`. |
| Postconditions | State `RUNNING`; `master` is non-blocking and owned by the supervisor; exactly one supervisor thread exists. |
| Side effects | Forks one child; starts one thread. |
| Context | View (pool) thread. |
| Timing | Bounded by `timeout`, normally under 10 ms. |

The pid handshake: `start()` forks nothing itself. It starts the supervisor and
waits on a `threading.Event` that the supervisor sets after `fork()` — the fork
happens in the supervisor thread so that `PR_SET_PDEATHSIG` is bound to a
thread whose lifetime is the session's, not a recycled pool thread's
(ADR-0003, consequence 4).

### `feed`

```python
def feed(self, data: bytes) -> None
```

View thread → input queue. Maintains `input_pending` (a byte counter, because
`queue.SimpleQueue` counts items, not bytes). When the counter would exceed
`limits.input_cap_bytes` (1 MiB), calls `request_stop("overflow")` and drops the
bytes; the session is ending anyway. Never writes to the fd: only the supervisor
does.

### `resize`

```python
def resize(self, rows: int, cols: int) -> None
```

Records the requested size; the supervisor applies it with
`termios.tcsetwinsize(master, (rows, cols))` at its next 200 ms tick, coalesced
to at most one ioctl per 50 ms. Invalid values (`bool`, non-int, out of
`1..65535`) are rejected here and logged; they never reach the ioctl.

### `next_output`

```python
def next_output(self, timeout: float) -> bytes | None
```

Sender thread. Returns the next chunk (≤ 4096 bytes), or `None`. `None` means
either "nothing yet" or "session over"; the sender distinguishes them by reading
`done` **before** calling, so the order is: teardown sets `done = True`, then
pushes the sentinel. A `None` accompanied by `done` is the end of stream; a
`None` with `done` false is a timeout and the sender loops.

### `mark_progress` / `last_progress` / `output_pending`

```python
def mark_progress(self) -> None          # sender, after a completed ws.send
def last_progress(self) -> float         # view, for the stall watchdog
def output_pending(self) -> bool         # view, for the stall watchdog
```

### `request_stop`

```python
def request_stop(self, reason: str) -> None
```

Idempotent, safe from any thread. Sets `stop_event` and records the first
`close_reason`. Does **not** close the fd, signal the child, or join anything:
teardown is the supervisor's job, and only the supervisor owns those resources.

### `wait`

```python
def wait(self, timeout: float) -> bool
```

Joins the supervisor. `True` if it exited. `False` means the supervisor is
stuck: the view logs ERROR and releases its slot, and does not touch the pid or
the fd. The child, if still alive, dies when the process does.

### Properties

`pid: int`, `done: bool`, `exit_status: int | None`, `close_reason: str`.

## REQUIRES

`config.Target` (id, argv, cwd, env, default rows/cols) and `config.Limits`
(`send_stall_timeout_s`, `idle_timeout_s`, queue caps). Types only; no
behaviour.

## OWNS

| State | Who may touch it |
|---|---|
| `master` fd (or `-1`) | supervisor thread only |
| child pid | supervisor thread only |
| `input`, `output` queues | any thread, via the queue object |
| `stop_event`, `close_reason` | any thread via `request_stop` |
| `last_client_input`, `last_pty_output`, `last_send_progress` | one writer each: view, sender, sender |
| `rows`, `cols` request | view writes, supervisor consumes |

## INVARIANTS

| # | Invariant |
|---|---|
| I1 | Exactly one thread reads, writes, resizes, and closes `master`. |
| I2 | `master` is closed exactly once, and set to `-1` in the same block that closes it. |
| I3 | The child closes the master; the supervisor closes the slave immediately after `fork()` returns. The parent then holds no slave reference, so `EIO` on its read really does mean the child side is gone. |
| I4 | `prctl(PR_SET_PDEATHSIG, SIGKILL)` is set in the child, and the child exits if `getppid()` changed before the prctl. |
| I5 | `waitpid` is called only for this session's pid, and only by the supervisor; `ECHILD` is terminal. With N tabs this is what keeps teardown O(1) in N: a `waitpid(-1)` or a global teardown lock would serialise N × 5 s and break the 15 s graceful timeout. |
| I6 | `EIO` on the master read is EOF, not an error, and never skips the `waitpid`. |
| I7 | Teardown always ends in `done=True` and the sender receiving the end sentinel. |
| I8 | No `ws.send` happens on the supervisor thread. |

## The child body

Runs between `fork()` and `execvpe`. It calls only `os`/`termios` C entry
points and `os._exit`; it takes no lock, logs nothing, and allocates nothing
non-trivial.

```python
master, slave = os.openpty()
os.set_blocking(master, False)
termios.tcsetwinsize(slave, (target.default_rows, target.default_cols))
pid = os.fork()
if pid == 0:
    try:
        os.close(master)
        os.login_tty(slave)              # setsid + dup2(0,1,2) + TIOCSCTTY + close(slave)
        _set_pdeathsig(SIGKILL)
        if os.getppid() != parent_pid:
            os._exit(1)
        os.execvpe(argv[0], argv, env)
    finally:
        os._exit(127)
os.close(slave)                          # parent: otherwise EIO never arrives
```

`os.login_tty` (3.11+) is what makes `ssh`'s `/dev/tty` prompts and `SIGWINCH`
work; `openpty()` alone would leave the child with no controlling terminal
(`docs/research/pty-web-terminal-facts.md` §5, §6). `execvpe` is used with an
absolute `argv[0]` validated at startup, so `PATH` cannot substitute a
different binary.

## The supervisor loop

```
set_blocking(master, False)
loop every 200 ms:
  if stop_event:                    -> teardown
  apply pending resize (coalesced)
  drain input queue -> write(master) in a loop until EAGAIN or queue empty
     (partial write: keep the remainder at the head of the buffer)
  if output_pending < high_water:  select([master], [], [], 0.2)
  else:                            sleep up to 0.05 and re-check the watermark
  on readable: read up to 4096
     -> 0 bytes or EIO: EOF, waitpid(WNOHANG), drain, teardown
     -> data: output.put_nowait(chunk); last_pty_output = now
  waitpid(pid, WNOHANG) every tick -> teardown if reaped
```

`select` on a non-blocking fd plus the input drain in the same thread is what
prevents the classic PTY deadlock: a program that is not reading its stdin can
never wedge the output path, because the output path stops reading the master
instead of blocking on the write.

## Teardown

Runs in the supervisor thread with a 5 s budget. The order is the whole point:

```
1. fg  = os.tcgetpgrp(master)              # before any close; OSError -> -1
2. for pg in {fg, child_pid} - {-1}: os.killpg(pg, SIGHUP)
3. os.close(master); master = -1          # HUP on the slave side
4. waitpid(child_pid, WNOHANG) every 20 ms for 2 s
5. if unreaped: killpg(child_pid, SIGTERM), poll 2 s
6. if unreaped: killpg(child_pid, SIGKILL), poll 1 s
7. still unreaped: log ERROR "unreapable child", set done
8. done = True, then push the end sentinel to the output queue
```

Why each step:

- `tcgetpgrp` is read **before** the close, and it names a *job* of the shell,
  not the shell: an interactive `ssh` runs in its own pgrp. `killpg(child_pid)`
  alone would miss it and leak the remote session.
- Closing the master alone sends `SIGHUP` to the foreground pgrp, which covers
  the cooperative case. Steps 5–6 exist because `nohup`, and bash in interactive
  mode, can ignore `SIGHUP` and `SIGTERM`.
- `SIGKILL` to the child's pgrp cannot be caught. A background job the shell put
  in its own pgrp is out of reach of any signal we can name — documented as a
  known limit in `security/threat-model.md`, not solved with a `/proc` scan.

| Target shape | Step 2 kills | Survives by design |
|---|---|---|
| `["/bin/bash"]`, idle | bash | — |
| `["/bin/bash"]` with `ssh` running | `ssh` (fg pgrp) and bash (child pgrp) | — |
| `["/usr/bin/ssh","-t",…]` | ssh (fg pgrp == child pgrp) | — |
| `["tmux","new","-A","-s","main"]` | the tmux client | the tmux server and its jobs — that is the point of tmux |

## ERRORS

| Code | Meaning | When | Handled |
|---|---|---|---|
| `SpawnError` | Spawn failed | `openpty`/`fork`/readiness within 5 s | View releases the slot and closes `4001`; the spawn reason goes to the ERROR log, since there is no output to show |
| `ERR-TERM-0001` | Read error | `OSError` other than `EIO` on the master | Log WARNING, treat as EOF, teardown |
| `ERR-TERM-0002` | Write error | `OSError` on `write(master)` | Treat as child gone; teardown |
| `ERR-TERM-0003` | Unreapable child | Still alive after `SIGKILL` + 1 s | Log ERROR, `done=True`; the view logs and releases, and no other thread touches the pid |
| `ERR-TERM-0004` | ioctl rejected | Resize on a closed fd | Log WARNING, ignore |
| `ERR-TERM-0005` | Output queue full | Should be unreachable: the watermark stops reads first | Log ERROR, teardown |

## CONCURRENCY

| Operation | Context | Rule |
|---|---|---|
| `start` | view | Blocks ≤ 5 s; no lock held |
| `feed`, `resize`, `request_stop` | view, sender, anyone | Lock-free via queue/event; never touch the fd |
| `next_output` | sender | Blocks ≤ 0.5 s; never touches the fd |
| supervisor work | supervisor | Sole fd owner; the only caller of `fork`, `ioctl`, `close`, `waitpid` |
| `wait` | view | Joins; must be called after `request_stop` |

Locking: one lock guards the output-bytes counter and nothing else. No lock is
ever held across `fork()`, `select()`, or a queue `put`.

## RESOURCES

Per session: 3 threads; 2 queues; ≤ 1 MiB input cap; ≤ 256 KiB output high
water; one fd; one child. Nothing static, nothing at import time.

## VERIFICATION

| Clause | Method | Test | Where |
|---|---|---|---|
| I1–I2 fd single owner, close once | host test with an injected fd wrapper that records callers | T-0030 | host |
| I3 `EIO` is EOF and still reaps | host test: child `sh -c 'exit 0'`; assert no `ECHILD` zombie | T-0031 | host |
| Bash target: teardown kills a running `sleep` job | host test: fork `/bin/bash -i`, feed `sleep 120\n`, request stop, assert the `sleep` pid gone | T-0032 | host + on deploy |
| SSH target: teardown kills `ssh` | host test against a local `sshd`, or `ssh -t` to `localhost` | T-0033 | host |
| tmux client killed, server survives | inspected on deploy | T-0034 | deployment |
| Resize ioctl and `SIGWINCH` | host test: child traps `SIGWINCH`, resizes, asserts receipt and `tcgetwinsize` | T-0035 | host |
| 4-byte UTF-8 split across two reads | host test: child emits a known sequence in two writes; assert the concatenation is byte-identical | T-0036 | host |
| 1 MiB paste | host test: feed 1 MiB, `cat` echoes it; assert byte count | T-0037 | host |
| Input cap overflow → `4003` reason | host test | T-0038 | host |
| Watermark: output stops, no drop | host test with a slow consumer | T-0039 | host |
| `ECHILD` is terminal (no second `waitpid`) | host test with a wrapper counting `waitpid` calls | T-0040 | host |
