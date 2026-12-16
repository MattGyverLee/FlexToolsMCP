# Cycle 6, programmer B1: parse workers use the queue (T020, T021)

## Commits (all on project-access-queue, refs #499)
- 17bf6fd T020: the worker is ready before it opens its project.
- cdeefd3 T021: the worker takes its turn around the open.
- c531547 T021 fix: the measurement's open waits like a run; caller-level tests.

## T020
- `worker_main` no longer opens before `ready`. `ParseWorker.run()` has one open point at the top of the loop (`_open_if_wanted`); the three old call sites are guarded too (`_open_or_fail`).
- An open failure answers every waiting request once (words, resolves, parked controls), closes the half-open backend, and the worker lives and retries on the next request.
- The wire error carries `open_failed` and `fatal`. The client rebuilds it as `WorkerStartupError` ("Parse worker for 'X' did not start: Failed to open project ..."), as before. `runner._is_word_error` is False for `run_fatal` or `WorkerStartupError`, so a batch ends at once.
- `try_word` now passes a `WorkerError` from the restriction resolve through. Shape of the plain try_word and measurement failure is unchanged (startup failures were already recorded as a run failure at `starting`).

## T021
- New `worker_turn.py` (`WorkerTurn`, `_Probe`). `ParseWorker(turn=...)` is given only by `worker_main` for the real read backend, and for the stub when `FLEXTOOLSMCP_STUB_TURN` is set. FilingWorker, sandbox and the default stub take none.
- Order: acquire turn, write holder (kind "parse", first run id), LCM mutex wait with `open_name` = project name, open, detach, then keep or release by `backend.turn_facts()` (`detached`, `shared`): detached or shared releases; attached and unshared (or unknown) keeps it until `_close_project` (idle, and teardown).
- `turn` message: `{type, state: queued|acquired|released, run_ids, ahead, holder, reason, waited_seconds, stalled}`. `queued` only while really waiting, about every 5 s; `stalled` copied from the queue's info, False if absent. The client routes it to itself (`last_turn`, `turn_listener`, `turn_queued`, `queued_seconds()`) and to every run listener.
- Responsiveness: `acquire_turn_sync` and `wait_for_lcm_mutexes_sync` get a `_Probe` as `cancel_event`. Its `wait(t)` sleeps in 50 ms slices and each slice answers cancelled words (and `_drain_cancellations`), expires parked controls with `project_busy` after 300 s, and sets stop on shutdown, stdin-closed, or nobody wanting the project. Shutdown stops only a wait already under way.
- Client timeouts use `_await_answer` (queued time excluded, for `_request` and `resolve_morphs`). Measurement: the parameter read is sent `wait: "run"`, timeout None; the clock starts after it; `_wait_out_queue` extends the bound by the time the first word spent queued; `elapsed_seconds` excludes it. A busy or fatal open ends the measurement.

## Tests (pytest's own exit codes)
- New: `tests/test_parse_worker_open_failure.py` (15), `tests/test_parse_worker_turn.py` (32, real child processes).
- tests/test_parse_*.py, test_issue223/235/239*, test_filing*, test_sandbox*: 1857 passed, exit 0 (after the last commit).
- test_run_module_queue, test_parser_no_xcore, test_project_turn, test_project_queue, test_rejection_payloads, test_shared_mode_lock_diagnosis and the parse worker files: 399 passed, exit 0.
- test_parse_no_edit_blocking.py unchanged and passing.

## Departures and caveats
- `holder.server_pid` is the worker's pid (`write_holder` fixes it).
- `reason` is the queue reason on `queued`, the release cause on `released` (opened, closed, open_failed).
- `waited_seconds` on `queued` restarts at 0 in the mutex phase.
- The 300 s control limit counts from the start of the wait, not arrival.
- A `resolve` with `only_if_indexed` is still answered after an open (it is not answered "not ready" without one).
- The first measurement word still reopens after the idle close (true since #223); queued time is excluded, the reopen is charged.
- Stub hooks are env vars: `FLEXTOOLSMCP_STUB_TURN`, `FLEXTOOLSMCP_STUB_OPEN_SECONDS`, `FLEXTOOLSMCP_STUB_OPEN_ERROR`.
- Queue keys: `project_key` for the name and the on-disk stem agree for Target and Sena 3 in every case spelling (read-only check).

## Needs a live check (real mutex check on)
- `_RealBackend` with `WorkerTurn` has no coverage: Target (sharing ON) should release after detach; Sena 3 (sharing OFF) should keep the turn until close, and a `run_module` read should wait for it.
