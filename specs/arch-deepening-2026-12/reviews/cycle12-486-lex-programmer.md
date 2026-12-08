# cycle 12 #486 (1b/2) lex-programmer report

Commit: 3bc655b (rebased onto #485's push; first local SHA a0cbc1c). Pushed to origin/main, no force.

## Files changed (tests only; nothing under src/)
- tests/conftest.py: public `require_scratch_project()` + `SCRATCH_PROJECT_ENV`, inserted right after `require_live_clr`.
- tests/test_issue92_write_path_e2e.py: P-A3 test, P2s.
- tests/test_issue92_write_path_gate.py: drives conftest helper (no e2e imports); still proves fail-under-REQUIRE_LIVE / skip-without.

## Gate and error_code
- Gate 4 `unprotected_writes` in execution.py (`certify_script_readonly` -> `get_unprotected_write_guidance`); error_code exactly `"unprotected_writes"`.
- Evidence: real handle_run_module response on Target: status error, error_code unprotected_writes,
  "Found 3 unprotected mutation(s). Code cannot run until protected.", mutations_found [LexSenseOperations.SetGloss(), Set*(), project.*.Set/Update()].
- Module: write_enabled=True, confirmed=True, an UNGUARDED `project.Senses.SetGloss(s, new, ws)` on the seeded sense. Representative because it is the
  documented hazard (raw setter on a write run, no `if modifyAllowed:`), and the rejection happens pre-flight so nothing executes.

## Before / after / control (Target, seeded sense gloss, by GUID, separate reopens)
- before = TEST_seed_520630ca; after rejected run = TEST_seed_520630ca (unchanged, non-empty, != attempted);
  attempted = TEST_unguarded-4b789c50; control (guarded write, reopen) = TEST_unguarded-4b789c50.
- Entry count: Target has 252 entries (NOT 0 as the brief assumed). Fixture asserts before == after around every seed+cleanup
  (252 -> 252 in clean runs; the green final run printed 253 -> 253, see incident).

## Live runs
- Positive (REQUIRE_LIVE=1, SCRATCH=Target): final run 4 passed, 0 failed, 0 skipped (setgloss, applysyncable, validate_only, P-A3).
- Negative (REQUIRE_LIVE=1, env var unset): 4 errors in 4.5 s (pytest.fail in fixture), 0 skipped. Gate mock test also covers skip-without-flag.

## Findings and deviations
- `project.Object(guid)` returns an UNCAST ICmObject: GetSyncableProperties returned {} and applysyncable failed. lookup_lines now casts:
  `ILexEntry(project.Object(..))`, `ILexSense(project.Object(..))` (import inside lookup_lines). Matches admin.py guidance.
- `run_mode` is not a field of the validate_only response (only appears as a label in the 1a evidence file). The #474 test now asserts
  `status == "validated"` and `project_lock.probed is True` (live probe of the real project) and prints `run_mode=live`. QC may want to confirm this reading.
- Teardown: cleanup + after-count still run in `finally`; all asserts moved after it. Doubled prefix fixed (seed headword = seed_gloss).

## Incident (contention on Target)
- Other agents' python processes (PIDs not mine; some flexicon workspace pytest) held Target at times: "project_locked / held_by_other" in two runs.
  One run's cleanup was refused, leaving one TEST_seed_d032f430 entry (count 253). I found it by read, deleted it with a guarded script
  (TEST_seed_ prefix only), and Target is back to 252. The last green run happened while that leftover existed (253 -> 253). No other Target changes.
- Teardown asserts a failed cleanup loudly but cannot retry; lex-verification should check Target count == 252 and no `TEST_seed_` headwords.

## Mock checks
- test_issue92_write_path_gate.py + e2e under `not requires_flex`: 2 passed, 4 deselected (re-run after rebase, same).
- Grep for `_missing`/`seeded_entry`/e2e importers: only e2e, gate and (untouched) cp4/cp5 own copies are affected; no other file imports moved helpers.
- `--collect-only -q -m "not requires_flex"`: 5837/5958 collected (121 deselected), no collection errors.

## Index guard
`git status --porcelain src/flextoolsmcp/index`: empty.

## Final git status
` M .gitignore` (user's, untouched) and `?? specs/.../cycle12-485-lex-programmer.md` (#485's report, not mine). Autostash restored cleanly. My report file is uncommitted.
