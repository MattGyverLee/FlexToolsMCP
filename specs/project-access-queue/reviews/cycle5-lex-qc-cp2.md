# Cycle 5, lex-qc: run_module and scan wiring, CP2 (refs #499)

Read-only review at eab953b, no tests run. Saved by the main session from the returned text,
reformatted only. One finding is wrong: see the note at the end.

**Verdict: APPROVE.** P0: none. P1: none. Nothing here reopens CP1.

1. CP1 P2s: all handled. P2-1: one `launch_scope` with an if/else, and `launch_options` refuses a
   second write launch (execution.py:4667-4683, project_turn.py:294). P2-2: `apply_write_status`
   leaves project_busy alone (test :142). Part 1 item 4: tests :253, :274. P2-3 (a QueueError read
   skips the mutex wait) still needs a line in AS-BUILT.
2. Turn before probe and backup: proved. Turn at execution.py:4322-4347; probe :4351; backup
   :4640; `_runner_may_have_launched` :4649. project_busy goes through `busy_response`, with no
   `writes_committed` and no assistance. An unconfirmed mutating write skips the wait.
3. write_enabled, not needs_lock: proved. Detach and watchdog sit behind `if not WRITE_ENABLED`
   (:3808) and `_rd_detached` (:4115).
4. Release on every return: proved. After the launch (:4685), impl `finally` (:5317), wrapper
   (:3070). The scan releases in a `finally`. Cancellation test :494.
5. Names: proved. Probe, backup and write lock use `project_name`; OpenProject and the mutex wait
   use `open_name` (:4205, :4235, :4325).
6. Read runner: mostly proved. Marker written after the detach or reopen outcome; a reopen failure
   leaves `fp=None` and an "attached" marker. Exit code 3 is stored only as `exit_code` (:4751),
   or `returncode` in the scan (:5898); `success` is untouched. The result is emitted before
   `_os._exit(3)`, under the lock. `_maybe_refresh_from_disk` is a no-op for reads.
7. `queue`: proved. Added in `_with_queue_block`; results that did not wait are unchanged. The scan
   adds it in two places, acceptable.
8. Locks while waiting: proved. The turn is taken before the in-process write lock, and no other
   turn caller takes `get_project_write_lock`.
10. Size of the execution.py edits: acceptable. The wrapper/impl split is the only structural change.

## P2

1. **TurnReleasedError is dishonest** (proved by reading, unreachable today).
   `_runner_may_have_launched` is set at execution.py:4649, before `launch_scope` raises at :4667.
   The generic `except` (:5238-5273) then returns "Subprocess execution error" with
   `writes_committed` null and "may have been saved", although nothing ran. Fix: catch
   `TurnReleasedError` first and say nothing was launched or written, or set the flag inside the
   scope. Add a test.
2. **`_with_queue_block` re-serialises** (:3050-3055, proved). Formatting differs from
   `json_response` for runs that waited. Harmless. Fix: reuse the same serialiser.
3. **Tests that pass on broken code.**
   - :733 greps the source text; the generated-runner test :1089 does the real check.
   - "Nothing asserts that project_busy has no writes_committed." **WRONG, see note.**
   - No TurnReleasedError test.
   - `test_a_read_run_gets_a_marker` (:423) checks only the mocked options.
4. **Rename detection in runner_detach.py.**
   - A missing `_WORKER_FUNCTIONS` name raises RuntimeError at `build_detach_source` (:155): loud.
   - A new helper dependency inside a worker function would be a NameError, swallowed as outcome
     "error", so the runner would never detach. The FakeProject tests (:585) run the real embedded
     text and would catch it. Suspected.
   - A normal wheel works. Zipped or .pyc-only installs fail, loudly.
   - Fix: a test that `exec` of the block defines every `_WORKER_FUNCTIONS` name and that a detach
     on a fake shared cache returns "detached".

Needs a live check: real detach, the watchdog on a real hang, `open_name` against LCM's mutex.

## Main session's note

P2-3, second bullet, is wrong. `no_writes_committed` (tests/test_run_module_queue.py:132-137)
checks the top level and the nested `error`, and `assert_nothing_ran` (:193-199) calls it for the
timed-out writes. Nothing to do.
