# Cycle 2: programmer fixes to project_queue.py

Files: `src/flextoolsmcp/server/project_queue.py`, `tests/test_project_queue.py`.
Nothing in the server imports the queue. Every fix below has a test that fails on the
old code (checked by running the new tests against HEAD's module).

## Findings
- P1.1 false busy: `_try_open_turn` retries a sharing violation 3x at 10-20 ms. A
  head must read busy twice in a row before a timeout; the holder is attached only on
  a sustained busy. `queue_status` uses the same retry. Tests: probe loop, 200 x
  max_wait=0 (0 timeouts, 0 false "waited"); status 300 x.
- P1.2 fail-open: after a ticket exists, transient errors are retried (5 in a row),
  then `QueueError` (new, public) is raised. Bypass only before queueing. Tests:
  persistent and one-off failure on `_native_list_tickets`.
- P1.3 stale holder.json: `_clear_stale_holder` retries the unlink, then writes a
  placeholder with this handle's token. Test: reader holds the file open.
- P2.4 clock backwards (`_new_ticket_name`), P2.5 missing own ticket (recreate the
  ticket, never become head), P2.6 `free_since` reset on any position change,
  P2.7 `TurnHandle.inherit_for_spawn()` (context manager; lock held, ends in
  `finally`; `spawn_kwargs`/`end_inheritance` kept), P2.8 undeliverable handle
  released explicitly and coroutine closed on a closed loop (shared
  `_run_blocking_async`), P2.9 `token`/`server_pid` reserved in write_holder and
  update_holder. All tested.

## New functions
- `project_mutex_clear_decision(project, *, fwdata_path=None, section_check=None,
  lock_holder_state=None) -> dict` (`may_clear`, `blockers`, `fwdata_exists`,
  `fwdata_missing_with_bak`, `commit_log_section[_present]`, `lock_holder`).
- `wait_for_lcm_mutexes_sync(project, *, fwdata_path, max_wait, on_wait, cancel_event,
  poll_interval=0.5, project_mutex, machine_mutex, mutex_checker, section_check,
  lock_holder_state) -> {waited_seconds, cleared, warnings, reason}` and async
  `wait_for_lcm_mutexes(...)` (no cancel_event; cancel the task). Timeout is a
  `QueueTimeout` with reason `lcm_mutex` plus `mutex`, `state`, `blockers`.
- `commit_log_section_name(project)`, `_section_present(name)` (OpenFileMappingW,
  FILE_MAP_READ, read-only).

## D4 rule and the section name
The section check replaces the FieldWorks process check (lex-domain f). Name
`<Project>_CommitLogMetadata` is confirmed from LCM source
(SharedXMLBackendProvider.cs:256-282: `ProjectId.Name + "_CommitLogMetadata"` passed
unchanged to `MemoryMappedFile.CreateOrOpen`). I did NOT observe it on a live
process (no disposable copy started), so the Windows mapping of that name rests on
.NET behaviour, not a run. If the lead wants that proof, keep the FW-process check as
well. Unreadable section, unreadable lock file, or a lock holder alive all block. A
present section blocks even for our own readers (lead to rule).

## Tests
test_project_queue.py x5: exit 0 each (47 passed). test_async_locking.py: exit 0.
test_envelope_sweep.py: exit 0 (no false alarm seen). Made-up names and fake
checks only; the section check was exercised on a made-up section I created.

## Departures
- P1.2 narrows design D1 (queue failure no longer always proceeds); per the note,
  lex-lead to confirm.
- Holder record is NOT removed on release(): an inherited runner may still hold the
  turn and its record is needed.

## Not done
- P2.6 warning/skip for max_wait=None behind two frozen tickets.
- No caller applies `QueueError` to write vs read runs (nothing uses the queue yet).
- Section name not observed live.
