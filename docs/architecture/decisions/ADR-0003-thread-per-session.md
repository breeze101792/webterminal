# ADR-0003 — Three threads per session, one owner of the master fd

Status: accepted. Date: 2026-11-27.

## Decision

Each open terminal is served by three threads of our own plus flask-sock's
internal reader thread:

| Thread | Created by | Owns | Blocks on |
|---|---|---|---|
| view | the gunicorn gthread pool, one per request | the socket lifecycle and the slot | `ws.receive(timeout=1.0)` |
| supervisor | `TerminalSession.start()` | master fd, child pid, input queue, output queue, `waitpid` | `select` on the master, ≤ 200 ms |
| sender | `views.ws()` | the output queue consumer, the only data-frame writer | `queue.get(timeout=0.5)` |
| reader (library) | `simple_websocket.Base.__init__` | protocol pings, close frame | `sock.recv()` |

Only the supervisor reads, writes, resizes, or closes the master fd. Only the
view thread calls `sock.shutdown()` and `ws.close()`. Only the sender calls
`ws.send()` for **data and the closing frame**. The fork happens in the
supervisor thread.

The library's own reader thread may write a protocol-level pong or close on its
own initiative. That is a second writer on the socket, and it is accepted:
`wsproto` serialises each frame into one `send()` call, so frames cannot
interleave even if two threads write at once. The single-writer rule is about
**data frames**, where ordering matters. Anything that requires a locked
writer is out of scope for this design.

## Why three and not one

A single thread cannot both block on the PTY and block on the socket. The
apparent single-thread alternative, a non-blocking socket read inside a
`select` on the master, requires reaching into `simple_websocket`'s buffer and
lock; that is a private API and a worse failure mode than one extra thread.

Three threads are the minimum that keeps each blocking call owned by exactly
one party:

- The supervisor blocks in `select([master])`, so a PTY that is silent costs
  nothing and a resize can be applied between reads.
- The sender blocks on `queue.get`, so a slow browser never stops the
  supervisor from reaping a child.
- The view blocks on `ws.receive(1.0)`, which returns `None` on timeout and
  therefore gives every session-level decision (idle, stall, shutdown) a clock
  without an extra timer thread.

## Alternatives rejected

| Alternative | Why not |
|---|---|
| One thread, non-blocking everything, `selectors` over socket + PTY | Needs `simple_websocket` internals (its reader thread already owns `recv`), so two readers race the same buffer |
| A global asyncio loop with `loop.add_reader(master)` | Asyncio in the same process as `fork()`; also contradicts ADR-0001 |
| One thread per direction, no supervisor, fork in the view | The child's `PDEATHSIG` fires when the *thread that forked* exits, not the process. Gunicorn recycles pool threads, so a session would die when its request thread is reused |
| Two threads: view does everything, sender separate | The view would own the master fd and the socket; a stalled `ws.send` then also stops the reaper |

## Consequences that must be implemented

1. **No per-send socket timeout.** `ws.sock` is the same object the library's
   reader is blocked in `recv()` on. `settimeout()` makes the fd non-blocking
   and the reader raises `BlockingIOError`, which closes the connection.
   `dup()` is unsafe under TLS. The stall timeout is a watchdog on
   "bytes actually sent" plus `sock.shutdown(SHUT_RDWR)`, which is the only
   portable way to unblock a thread stuck in `send`.
2. **`ws.close()` does not close the fd** and does not stop the library reader
   thread; teardown must `shutdown()` the socket.
3. **`receive(timeout=...)` is real** in `simple-websocket` and returns `None`
   on timeout. An earlier draft assumed a timeout was impossible; that
   assumption was wrong and the idle timeout depends on the correct one.
4. **`PR_SET_PDEATHSIG` is thread-scoped in practice.** Fork in the supervisor,
   whose lifetime equals the session's.
5. **`killpg(child_pid)` does not reach an interactive shell's jobs.** Teardown
   signals `tcgetpgrp(master)` and the child's pgrp, then closes, then escalates
   (`architecture/modules/terminal.md` §Teardown).

## Cost

Per session: 3 threads of our own — the view (which comes from the gunicorn
pool, not from this count), the supervisor, and the sender — plus the library's
reader thread, about 3 × 8 MiB of virtual stack (resident far less), 256 KiB of
queue watermark, 1 MiB input cap. The process total is
`1 main + threads + 3 × max_sessions`, which is 25 at the defaults and is
unremarkable. The budget rule that keeps the UI serviceable is
`threads >= max_sessions + 8` (V12).
