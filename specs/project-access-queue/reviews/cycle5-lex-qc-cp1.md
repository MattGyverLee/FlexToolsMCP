# Cycle 5, lex-qc: T095 (does CP1 close?) and project_turn (refs #499)

Read-only review at e79d50f; no tests run by the reviewer. Saved by the main session
from the reviewer's returned text, reformatted only.

## Part 1 (T095): CP1 CLOSES

1. Proved. `open_name` is a required keyword-only argument on both wait functions and on
   `project_mutex_clear_decision` (project_queue.py:1234, 1436, 1472). `project_mutex` and `stem`
   are gone. The mutex name (:1343) and the section name (:1263) both come from `open_name`. The
   only lookups left, `on_disk_project_stem*`, are not called inside the wait or the decision.
2. Proved. A mutex busy under the exact `open_name` is reported busy (:1367-1370). Test :1225
   checks that the disk-case name is never probed.
3. Proved. The clear happens only through the decision (:1372-1377), which blocks on a present or
   unknown section, an alive or unknown lock holder, and a missing .fwdata (:1268-1299).
4. Acceptable, with one wiring condition. `open_name` is chosen by the opener, execution.py, so
   project_turn.py cannot compute the warning itself. Nothing enforces that execution.py adds it.
   Add a wiring test that a stem-unconfirmed project returns the warning in the result. P2, not a
   CP1 finding.
5. Proved by reading the tests (:1206, :1225, :1237, :1250). The old stem lookup or
   `project_mutex` override would fail all of them.

## Part 2: READY TO WIRE (P2 items go into the wiring tasks)

Items 1, 3, 4, 5, 6 pass on a read of the code. Item 2 passes with one P2.

- Item 1, release on every path: `acquire_project_turn` releases on any exception, including
  CancelledError (project_turn.py:376-378). `run_script_async` releases in a finally
  (subprocess_helpers.py:224-229). A failed launch is caught and returns a dict.
  `TurnHandle.release` is idempotent under its lock (project_queue.py:606).
- Item 2, inheritance: a write inherits only through `inherit_for_spawn`; a read gets only the
  marker (:256-280). A read whose marker never appears keeps the turn until
  `process.communicate()` returns.
- Spawn-await lock: no deadlock, no event-loop block. The lock is per handle, so two projects
  never share one. A foreign thread calling `release()` waits for the spawn, which does not
  depend on that thread.
- Item 3, ContextVar leak: set and reset are token-paired in `launch_scope` (:262-270). Without
  it, opts is None and the old path runs unchanged.
- Item 4: the mutex wait gets the remaining time (:356). A QueueError on a write raises
  ProjectBusy; on a read it adds a warning and goes ahead.
- Item 5: `ProjectBusy.detail` never carries `writes_committed` (:173-187); the response model
  forbids it.
- Item 6: conftest sets FLEXTOOLSMCP_LCM_MUTEX_CHECK=off (:63) and project_turn honours it. This
  protection works only through project_turn; direct project_queue calls in tests all pass a fake
  `mutex_checker`, except the real-mutex tests on unique names.

## Findings

P0: none. P1: none.

P2, all suspected, none proved:
1. subprocess_helpers.py:221-229. `run_script_async` releases the turn after every call, so a
   second call inside the same `launch_scope` (retry or fallback) sees a released turn and a write
   child does not inherit it. Fix: one call per scope in execution.py, or clear the ContextVar
   after use.
2. handlers/runner_output.py:444-455. The generic "stamp writes_committed on a failed write"
   helper could stamp project_busy once it is wired. Fix: exempt project_busy, and add a test.
3. project_turn.py:343-347. A read that hits a QueueError skips the mutex wait. Accepted as a
   departure; state it in AS-BUILT.
4. project_queue.py:571-595. The handle is inheritable across the spawn await, so an inherit-all
   spawn on another task could keep it. Narrow window; the docstring already says to keep the
   block to the spawn.
