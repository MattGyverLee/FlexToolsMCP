# Cycle 2: lex-qc review of project_queue.py

Saved by the main session from lex-qc's returned text (it cannot write files or run
commands). All findings are reasoned from the code at 9c78aa8; none was proved by
running.

**Verdict: approve after fixes.** P1.1-3 before anything in the server uses the queue.
P2.7 before write runs use handle inheritance.

## P1

1. `project_queue.py:594-617, 561-588, 759`. **False "busy".** A non-head waiter's
   probe, or `queue_status()`, opens turn.lock with share 0 for a moment. If the first
   waiter's try lands then, the sharing violation is read as "held".
   - had_to_wait=True, so `waited` is true though nothing was waited for.
   - With max_wait=0 it raises QueueTimeout(holder=stale record) on a free turn.
   - `queue_status()` likewise reports held=True.
   - Fix: on a sharing violation, retry about 3 times at 10-20 ms before calling it
     busy. Set had_to_wait only after a sustained busy. For max_wait=0, require 2
     consecutive busy reads.
   - Test: a probe loop in a thread; acquire(max_wait=0) 200 times on a free turn;
     expect 0 timeouts.
2. `:634-640, :561`. **Wrong fail-open.** Any exception after the wait began (listdir
   OSError, an AV file lock, access denied from `_native_open_turn`) returns a bypass
   handle. The caller then opens the project while another process holds the turn.
   Worst after a long wait, or after the turn was taken and dropped in `finally`.
   - Fix: bypass only if nothing was queued yet. Mid-wait, retry transient errors with
     a short budget, then raise. For write runs, fail closed.
   - Test: make `_native_list_tickets` raise on its 3rd call while a holder is alive;
     the handle must not be held=False.
3. `:318-336, :619-623`. **Stale holder.json.** The unlink after taking the turn
   swallows PermissionError (a reader has the file open), so the new holder looks like
   the old one until it writes. Stale records also persist after release, and a timeout
   names them when busy was false (see 1).
   - Fix: on unlink failure, write a placeholder with this handle's token. Attach the
     holder to a timeout only if the busy reading was sustained.

## P2

4. `:218-222, :280`. time_ns file names: if the clock goes backwards a newcomer jumps
   the queue. Fix: max(time_ns, highest listed prefix + 1). Test: monkeypatch
   time.time_ns to return less than an existing ticket's.
5. `:561-562`. If our own ticket is missing from the list, `ahead` falls back to 0 and
   the waiter becomes head. Treat it as a failure and recreate the ticket.
6. `:569-588`. free_since is not cleared when a waiter's position changes, so one
   promoted to ahead==1 can skip a healthy new head at once. Reset it on any change.
   With two frozen tickets the third waits for ever (the design allows this); with
   max_wait=None, warn at 60 s or let ahead 1 or 2 skip after twice the frozen limit.
7. `:418-445`. set_handle_inheritable(True) is process-wide until end_inheritance().
   Any other spawn in that window that inherits all handles (.NET Process.Start, or
   Popen with close_fds=False) keeps the turn while that child lives. release() between
   spawn_kwargs() and Popen can also pass a closed, reused handle number.
   - Fix: a context manager (`with h.inherit_for_spawn():`) that holds _lock and ends
     inheritance in a finally.
   - Test: spawn an unrelated inherit-all child while inheritable; show it keeps the turn.
8. `:699, :695`. If the loop closes mid-delivery, only `__del__` releases the handle.
   Release explicitly when call_soon_threadsafe raises RuntimeError.
   run_coroutine_threadsafe on a closed loop leaves an un-awaited coroutine.
9. `:405`. write_holder(**extra) can overwrite token and server_pid. Reserve them.

## The 10 points

1. Two holders at once: no. Share 0 is exclusive; an inherited handle is the same open file.
2. Yes to both: missed try, wrong "busy" at max_wait=0, false "waited" (P1.1).
3. Two frozen: the third is stuck. The clock is not reset for ever, but 4 busy probes
   clear it and collisions can cause that. A woken head waits behind the skipper: fine.
4. Not leaked: `_set_result` releases if the future was cancelled; loop-closed falls to
   `__del__` (P2.8). A second cancel is safe. Could not rule out a leak if the 5 s join
   times out.
5. Freed early: no. Kept by an unrelated inheriting child: yes (P2.7). Concurrent Python
   spawns are safe.
6. Can name the wrong process (P1.3). Deletion by the wrong process: not found.
7. Yes, wrong mid-wait or after the turn was taken (P1.2).
8. Yes, breaks FIFO (P2.4).
9. Does what it claims. If our handle is the last, the mutex disappears and the next
   check says "missing" instead of "abandoned"; rare.
10. Partly. No tests for: probe collision or max_wait=0 on a free turn; fail-open
    mid-wait; clock going backwards; two frozen tickets (line 377 has only one); cancel
    racing an acquire, or a closed loop; inheritance by an unrelated child;
    end_inheritance; stale holder.json after a failed unlink; update_holder;
    queue_status held versus free. conftest.py change: no issue.

## Attached by the main session

`tests/test_project_queue.py`, 3 runs at 6d4666c, pytest's own exit code: 0, 0, 0
(20 passed each, 45-62 s).

Note on P1.2: design D1 says a queue failure lets the run go ahead with a warning. The
finding narrows that to failures before queueing. Follow the finding, record it as a
departure, and lex-lead will confirm it in the cycle 3 synthesis.
