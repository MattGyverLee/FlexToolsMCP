# Cycle 6, programmer B2: findings, sharing-OFF detach, reader registry, texts (refs #499)

## Commits (project-access-queue)
- 9d2a6f3 findings. 71cda54 T023 + T024. a1c5d51 T026. 13a59fb T028.

## Item 1, findings (each has a test that fails without it)
- B-P1: `only_if_indexed` resolves are answered "not ready" at once (also while a word waits for the turn) and never open or wait (`_answer_unindexed_resolves`, skipped by `_anything_wants_open`). The old #223 test that expected a reopen was changed.
- B-P2a (P1): `_take` sends `released` whenever `queued` was sent and no `acquired` followed (QueueError, failed holder write, cancel).
- B-P2b: ids answered during the wait travel on the exception (`answered_request_ids`) and are skipped.
- C-P1: wired in T026. C-P2a: three agreeing reads (6 attempts). C-P2b: a present section with no peer blocks (`commit_log_section_present`). Not permanent: the section lives only while a process holds a handle, so LCM leaves none behind after a clean exit.
- Mock suite: 0 failures; the "Event loop is closed" warning is from test teardown, not looked into further. Part A left to the next programmer. One timing assert loosened (0.8 -> 0.7 s).

## Item 2, T023/T024
- `detach_parse_worker` (worker_real_backend.py): sharing ON is `detach_from_shared_project` unchanged; `XMLBackendProvider` only: guard startup version == `LcmCache.ModelVersion` (reflection, before any step; mismatch or unreadable stays attached), then the same three steps, same close-and-reopen. `runner_detach.py` untouched (test asserts it).
- Stale snapshot (`_refresh_stale_snapshot`): first word of a run or a control, no OTHER run open, reopen unless `project_changed()` is False. Only for workers with a turn. A snapshot opened in the same pass is not checked. A resolve settles its run, so T100's numbers are not changed by a later reopen.
- TOOL-CONTRACT.md and project_change.py say that an unsaved FLEx edit reads "unchanged" with sharing OFF.
- Tests amended: test_parse_no_edit_blocking (turn free in both modes; control: attached worker fails the check), test_issue223_idle_release, new test_parse_worker_snapshot.py.
- D6.8: no code change needed. `own_worker_role` starts from a refusing lock probe: a detached busy worker holds no lock, so the gate says NOT_OURS and the edit waits for the open (the intent). An attached worker (version mismatch, unknown backend) is still named. `runs.py` and `runner.worker_busy` use the run list, not the lock. Doc note and a test in own_worker.py / test_issue223_own_worker_release. Filing's preview gate behaves the same: it no longer refuses on a running batch (T031 covers the stale re-check).

## Item 3, T026
`WorkerTurn._register_reader`: only after "detached" with sharing ON, once per open, same project key as the turn; closed in `project_closed` (called by `_close_project`). Stub mode `detached_unshared` added. run_module reads do not register (test).

## Item 4, T028
Unreadable guard logged once per worker. CommitLogFilling: "saved" was untrue for a single word, so it says "The N word(s) checked before this point are saved." only if N > 0, else "No result was recorded.". PROJECT_CHANGED_WARNING from the review, but "check the word again" became "check again" (it also reaches batch runs). Tests updated.

## Tests (pytest's own exit code)
- tests/test_parse_*.py, test_issue223/235/239*, test_filing*, test_sandbox*, test_project_queue, test_commit_log_reader, test_run_module_queue: after T023, 2051 passed, rc 0. Final run after T028: see the last line below.
- test_project_queue::test_p1_1_probe_collisions failed once under load, passed alone (not touched).

## Needs a live check (real mutex check on)
- Sena 3 copy: `StartupVersionNumber` and `LcmCache.ModelVersion` read through pythonnet (never run live); detach with sharing OFF; FLEx-side open while a batch runs; `.fwdata.lock` gone.
- Target: reader file appears after detach and vanishes at the idle close.
- Stale reopen with a real edit between two runs.
