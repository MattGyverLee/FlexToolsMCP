# Cycle 6, programmer C: T026 and the `stalled` part of T022 (refs #499)

Commits: one code commit on project-access-queue (see `git log`: "feat(project-access-queue): read attached pids ..."), then this report.

## What the parse worker must call
- `project_queue.register_detached_reader(project, fwdata_path=None)`, AFTER it has detached, and keep the returned object until it exits (`close()` optional; the file also vanishes with the process). Use the same `project` and `fwdata_path` the turn used: the registry sits in that project's queue directory, so a different key means "not registered" (found in testing). Never raises; on failure `registered` is False and `warning` says why.
- `project_queue.registered_reader_pids(project, fwdata_path=...)` lists live ones.
- Nothing else: `project_mutex_clear_decision` and `wait_for_lcm_mutexes_*` use the registry by themselves. New result keys `attached_pids` (None = unreadable) and `blocking_pids`; new blocker `commit_log_attached_processes`. An unreadable section keeps `commit_log_section_present`.
- `commit_log_reader.read_commit_log_metadata(section_name)`: generations, master, peers (guid, pid, generation) or None.
- `stalled: True` appears in on_wait info; seconds via `FLEXTOOLSMCP_QUEUE_STALLED_SECONDS` or `STALLED_SECONDS` (60).

## Live comparison (disposable Sena 3 copy, sharing ON, deleted afterwards)
Two LCM processes (one attached, one detached through ProjectLockingService) reported the metadata by reflection; the reader decoded the section from a third process. Equal on every field and peer in all three states:
- both attached: pids 28520 and 39212, generations 0/0;
- after a third process edited and closed: CurrentGeneration 1, peer generations 1 and 0 (so non-zero values decode), log_length 8041;
- after the attached one closed: one peer left (39212), Master all zeros (field 7 absent), as reflection says.
The protobuf layout in the source matched the real bytes without change.

## Tests (pytest exit codes)
- tests/test_project_queue.py + tests/test_project_turn.py + tests/test_commit_log_reader.py: 136 passed, exit 0.
- tests/test_commit_log_reader_live.py (FLEXLIBS_REQUIRE_LIVE=1): 1 passed, exit 0.
- Covers: hand-built and malformed bytes, torn reads, registry across processes (including a killed reader), ticket/queue_status ignoring `.reader` files, the clear rule with real registry and liveness, `stalled` (fires; not with max_wait; not with one ticket ahead; not before the free time).

## Departures
- Only added to project_queue.py; the `stalled` change is a small edit inside `_acquire_blocking`'s progress callback.
- The wait functions do not take the new injectables (`metadata_reader`, `reader_pids`, `pid_alive`); only the decision does.
- Pid 0 or negative counts as alive. Two agreeing reads are required before bytes are trusted (the section is written under a mutex we do not take).
- "Stalled" is reported with the next progress callback (up to 5 s late). I did not touch the `queued` stage (rest of T022).
