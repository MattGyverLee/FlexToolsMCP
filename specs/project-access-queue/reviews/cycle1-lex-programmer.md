# Cycle 1: lex-programmer (T001-T004)

## Public API (`server/project_queue.py`)
- `acquire_turn_sync(project, *, fwdata_path, max_wait, on_wait, cancel_event)` and
  `await acquire_turn(...)`. `max_wait` 0 = no wait, None = unlimited. Raises
  `QueueTimeout` (`.detail`: reason, holder, waited_seconds, ahead, max_wait_seconds).
  Async cancel drops the ticket (daemon thread; event loop not blocked).
- `TurnHandle`: `release()` (idempotent), `write_holder()`, `update_holder()`,
  `inheritable_handle()`, `spawn_kwargs()` (STARTUPINFO handle_list), `end_inheritance()`,
  `others_waiting()`, `queue_info()`, `held/degraded/warning/waited_seconds`.
- `queue_status(project)` (read-only), `others_waiting(project)`.
- `check_mutexes(names, allow_clear=False)` / `check_mutexes_async`: free, busy, abandoned,
  abandoned_cleared, missing, error.
- Queue failure or `FLEXTOOLSMCP_PROJECT_QUEUE=off` returns `degraded=True, held=False`.

## Tests (venv python, PYTHONPATH=worktree src; pytest's own exit code)
- `tests/test_project_queue.py`, 20 tests, 5 runs: exit 0 each (final code).
- `tests/test_async_locking.py` + `tests/test_envelope_sweep.py`: exit 0, 104 passed, 1 skipped.
- A re-run after the session restart failed once (frozen-head test): a real bug, two non-head waiters' momentary probes collided and reset the frozen-head clock. Fixed (busy must persist 4 polls). Then 5 runs after the fix: exit 0 each (20 passed); others exit 0 (104 passed, 1 skipped).
- All T003 cases covered. An earlier run failed on a test-design race (fixed; then 5 clean runs).
- T004: `conftest.py` sets `FLEXTOOLSMCP_QUEUE_DIR` (temp dir) for the whole suite.

## O2 answer
`SharedXMLBackendProvider.MutexName = ProjectId.Name + "_Mutex"`;
`SimpleProjectId.Name = Path.GetFileNameWithoutExtension(Path)` (the .fwdata stem).
`GlobalMutex` (SIL.Threading, SIL.Core FileVersion 18.0.0.55027, FW 9 folder) adds no prefix
and no escaping. Probe through the real class with a made-up name
`paq o2 Sena 3 <e-acute s-caron> xxxxxx_Mutex`: `OpenMutexW` found the bare name and
`Local\<name>`; `Global\<name>` gave error 2; spaces and non-ASCII kept as-is. So it is
SESSION-local: a process in another Windows session cannot see it. Callers pass the bare
name. No real project was opened.

## Departures / notes
- Abandoned mutex without permission is not untouched: a throwaway thread acquires it, then
  ends owning it so Windows re-marks it abandoned (tests confirm the state afterwards). A
  waiter would see a brief owned window. `NtQueryMutant` could avoid this; not done.
- Frozen head: only the NEXT ticket may skip (ahead == 1). Test-only knob
  `FLEXTOOLSMCP_QUEUE_FROZEN_HEAD_SECONDS`.
- Status is a momentary open-and-close probe of `turn.lock`. The holder record is cleared when
  the next holder takes the turn, not on release (an orphan runner stays nameable). It holds a
  `token`.
- Child test helper loads project_queue.py by file path (package import takes ~25 s here), so
  children key projects by name only. POSIX path written, untested.
- Venv launcher: `proc.pid` is the launcher; tests use real pids and process-tree kills.
- Commit attribution: the accurate line (Sonnet 5.5), not the brief's Opus 5.5.

## Not done
T005 (domain ruling, see cycle1-lex-domain.md); a polling wrapper for D4 (only the check
exists); live check of the real SIL mutex (not needed).
