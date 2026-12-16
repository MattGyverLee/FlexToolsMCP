# Cycle 5, programmer A: T094 and everything outside execution.py (refs #499)

Commits (pushed to project-access-queue): b3a63a3 (T094), 1a689d6 (T019, T010, T013 outside
execution.py, T014, conftest).

## Signatures the wiring agent calls
- `project_queue.wait_for_lcm_mutexes(project, *, open_name, ...)` (and `_sync`),
  `project_mutex_clear_decision(project, *, open_name, ...)`: `open_name` required; no
  `project_mutex`/`stem`. First pass both free: `reason` None.
- `project_turn.acquire_project_turn(project, *, open_name, kind, op_id, write, max_wait,
  fwdata_path=None) -> ProjectTurn`; raises `ProjectBusy` (`.message`, `.detail`, `.reason`).
- `project_turn.resolve_queue_timeout(arg, write)`; `ProjectTurn`: `release()` (twice ok),
  `queue_block()`, `warnings`, `held`, `launch_scope()` / `launch_options()`.
- `subprocess_helpers`: `LaunchOptions`, `set_launch_options` / `reset_launch_options`;
  `run_script_async` signature unchanged.
- `project_turn.write_opened_marker(state, path=None)`: stdlib only, for the read runner
  (`detached`, else `attached`); env var `FLEXTOOLSMCP_OPENED_MARKER`.

```python
turn = await acquire_project_turn(proj, open_name=on, kind="run_module", op_id=op, write=w,
    max_wait=resolve_queue_timeout(args.get("queue_timeout_seconds"), w))  # except ProjectBusy as e:
try:                                                  # error_response("project_busy", e.message, **e.detail)
    warnings += turn.warnings                         # YOU add on_disk_project_stem_checked's warning
    with turn.launch_scope():
        res = await run_script_async(path, timeout_seconds)
    block = turn.queue_block()                        # add as result["queue"] when not None
finally:
    turn.release()
```

## Notes for the wiring
- `run_script_async` always releases the server's copy when it returns; the caller's `finally`
  is still required (fakes ignore the ContextVar). Runner pid goes into `holder.json`.
- Read runner: call `write_opened_marker("detached")` after detach succeeds, `"attached"`
  otherwise.
- Retry-loop exemption done in `session.record_failure_and_detect` (project_busy returns None).
- Still for execution.py: `validate_only` queue state, `queue` block on results,
  `writes_committed` never on project_busy, `open_name` from `on_disk_project_stem_checked`.

## Tests (C:\tmp\paq-venv-4131, -m "not requires_flex")
- tests/test_project_queue.py: 62 passed, exit 0.
- tests/test_project_turn.py: 32 passed, exit 0 (real children: inherit, marker, release, cancel).
- test_response_contract + test_parser_error_models + test_project_turn: 357 passed, exit 0.
- Full suite: exit 0 (run with -q -q, no count printed).
- validate_integrity.py server: OK.

## Departures
- `ProjectBusyDetail.reason` is Optional (a contract test builds each model from its code alone).
- Progress: `ProgressReporter.raise_floor` / `progress_floor`; `progress_heartbeat` starts from the floor.
- conftest: env `FLEXTOOLSMCP_LCM_MUTEX_CHECK=off` (inherited by children); fixture `real_lcm_mutexes` opts in.
- QueueError on a read: no turn and no mutex wait, warning only.
- The turn is held in the loop thread's RLock across the spawn await; other coroutines on the
  loop are not blocked from release (reentrant). Narrow window, close_fds stays True.
