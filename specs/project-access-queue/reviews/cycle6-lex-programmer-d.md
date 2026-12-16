# Cycle 6, programmer D: stopped early (refs #499)

Stopped on the coordinator's order. Done: item 0 and part of item 1.

## Commits (project-access-queue)
- 57425b6 item 0.
- Item 1 commit (wording and A-P2): the last commit before this report.

## Item 0 (ea095d6, abandoned mutex)
- Real bug: raw_error is "Failed to open project 'X': " + str(e), and str(e) of a .NET exception can carry the stack. LcmFileLockedException is thrown from inside StartupInternal, so a project open in FieldWorks could be called "abandoned". Fixed: only AbandonedMutexException / "abandoned mutex" match. Test with a locked error plus StartupInternal/GlobalMutex.Init frames: gives project_locked.
- Hint no longer says to stop python.exe processes; it says run again, look at flextools_health verbose and flextools_parse_status, close the session that owns the process, do not stop processes yourself.
- abandoned_project_mutex was not modelled: added AbandonedProjectMutexDetail, TOOL-CONTRACT row, golden fixture, count 51.
- Cleared-mutex warnings in project_turn do not repeat the queue's (the queue gives none on clearing).
- lcm_mutex_health_snapshot: check_mutexes(allow_clear=False) only; a short-lived thread ends owning it so Windows re-marks it abandoned; it never clears or holds.

## Item 1 done
- Domain wording: ProjectBusy takes `caller`. Texts say "Your script / grammar check / parse did not ..." per caller; "Try again in a minute" only for script, grammar check, filing, and never when a parse holds; parse holder gets "A parse run is using this project. flextools_parse_status ...; flextools_parse_cancel ..."; "request" is gone; progress reads "Waiting for another script or parse run ... (N ahead of you)". queue_timeout_seconds hint only for run_module (the worker's busy no longer offers it).
- A-P2 FieldWorks claim softened (the lock file names who has the project open, not who holds the mutex); machine-mutex text no longer says the holder is opening/closing.
- A-P2 _runner_may_have_launched is now set right before run_script_async, inside launch_scope.
- Tests updated: test_project_turn.py (44 pass), test_run_module_queue.py busy tests.

## Left of item 1 (not started)
A-P1a, A-P1b, A-P1c (tests in tests/test_run_module_queue.py ~1150-1330: run the real embedded read_commit_state against a fake cache; FAKE_GENERATION in the fake flexicon and check the runner's stdout; ast-check embedded globals), T-P2a (R run_until="W start"), T-P2b (2 s after ticket), p1_1_probe_collisions timing (not examined).

## Not started
T022 (queued stage), T100, full suite, validate_integrity.

## Notes
- The first run of the four queue test files (before the test edits) had 9 failures, all the old wording; fixed. test_project_queue.py and test_parse_worker_turn.py had none.
- Running tests rewrites src/flextoolsmcp/index/liblcm files in the tree; I reverted them with git checkout, never committed.
- T100: worker_loop already settles a resolve's run (B2), so the open id idea fits in worker open / `resolved`.
