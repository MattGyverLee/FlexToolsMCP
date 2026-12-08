# Cycle 19: #489 (1b/5) validate_only predicts auto-fixes - lex-programmer report

Local commit: 8e21f36 on branch arch/1b-5-vo-autofix (NOT pushed, not merged). Worktree: .claude/worktrees/arch-1b-5-vo-autofix (based on origin/main 44a3a52). Mock only; no requires_flex, no FLEXLIBS_REQUIRE_LIVE.
Verified the worktree's src is what ran (flextoolsmcp.__file__ points into the worktree).

## Files
- src/.../handlers/execution.py: validate_only's request now uses the shared factory with auto_fix=True (was False); docstrings updated. `_effective_auto_fix` still decides (call arg > config; write runs never).
- src/.../preflight/__init__.py: the loop records the accepted fixes per trigger gate and hands `would_fix_notes` to the report.
- src/.../preflight/autofix.py: new pure `describe_fixes()` ("would auto-fix: line N [casting] 'a' -> 'b' (cast to X); ...").
- src/.../preflight/types.py: `PreflightReport.checks()` appends the note to the trigger gate's (passed) entry (copy; merged with an existing note with "; "). Casting fix -> `casting` entry; typo fix -> `invalid_api_chain` entry (also when triggered at unknown_method via the #306 deferral).
- tests/test_preflight_parity.py: the isolated test renamed `test_vo_predicts_auto_fixes__updated_by_489` (passed:true, note starts "would auto-fix:", names the fix, status validated); the casting-then-later-failure read-only pin now expects only `undefined_variables` failing; docstring names updated.
- tests/test_preflight_vo_autofix.py (new, 21 tests).

No session writes: the loop was already pure (updates are data, only run_module applies them via apply_session_updates). autofix.py logic and auto-fix scope are unchanged (only a describe function added), so a #488 QC change to the fix rules flows through without conflict, except if QC renames fix-record keys (describe_fixes reads kind/line/original/replacement/cast_interface/match_ratio).

## New tests and red demos
- verdict parity per fixture (casting, typo, casting_then_undefined, unfixable_casting, clean): VO status and first failing gate equal the real run's outcome (a).
- note names the fix, line included (b); later gates reported for the fixed code; `auto_fix=False` arg honoured by both callers.
- write runs unchanged: casting and typo, no note, same reject as the real run (d).
- changes-nothing: deep-copied SessionState snapshot before/after VO, parametrised read-only AND write, over 4 fixtures, plus asserts on discovered/auto_discovered/validated sets (c, #487 QC P2-4). Handler bookkeeping fields set before preflight on every call (current_code_sha256, current_code_size_bytes, project_name) are excluded and named in the test. A guard test shows the snapshot does detect a real run's auto-discovery grant.
- Red demo 1 (revert: auto_fix=False in `_handle_validate_only`): 9 failed (3 verdict parity, 3 note, later-gates, parity read-only pin, isolated #489 test).
- Red demo 2 (VO records a success signal on the session): 8 failed (all changes-nothing cases). Both reverted afterwards.

## Suite (not requires_flex; 346 test files in 16 chunks, one at a time)
preflight set + issue49 + tests/evals: 329 passed, 3 skipped (goldens unchanged, `git status tests/golden` clean).
Chunks: 482; 445+1 skipped; 244 + 1 known failure (test_find_examples_success_envelope); 242; 188; 95; 186; 361; 460; 193; 605; 730; 430; 790; 195; 391. Total 6037 passed, 3 skipped, 1 known failure. No other failures. Chunk 13 took 5:13 (run inside a background loop; alone it would be borderline against the 4 min watchdog, so split it further if rerun foreground); chunk 09 3:04.
Note: I accidentally started one unscoped full-suite run (empty chunk file); killed it (pids 46552/21924 started by me at 12:26) and ignored it. Other python/pytest processes on the machine (parse chunks, anaconda) were not mine and were left alone.

## Intended output drift
- validate_only read-only: casting / invalid_api_chain entries for a fixable problem go from passed:false to passed:true with a "would auto-fix: ..." note; overall status can flip validation_failed -> validated; later gates are reported for the patched code (so cert/cud_info-derived writeability describes the patched code too).
- Stricter recheck (ADR-0001 accepted): a fixable casting whose patched code fails the full casting decision stays a failure in VO, as in the real run (see the D1 test).
- No golden changed. The isolated #489 test and the one read-only multi-gate pin changed as the ticket intends.

## Deviations
- Trailer is `Claude Sonnet 5.5` (session attribution rule), not the Opus 5.5 named in the task (same as #488's commit).
- Commit message gives `closes #489`; per the instruction no push, so the close only fires after the lead merges and pushes.
- Note text lives in the report/gate entry, not a new response field; no TOOL-CONTRACT change needed (note is an existing key of checks[] entries), but the lead may want a one-line mention in USAGE/TOOL-CONTRACT if checks[] notes are documented (not checked).
- `_build_validate_only_checks` direct-call form (no request) still leaves auto_fix off; that is the #491 cleanup.

## Needs live P-A2 run
- The ticket's "live validate_only test passes" criterion: not run (mock-only brief). A live validate_only on Target with a fixable casting fixture should confirm the real index (not PinIndex) predicts the same fix run_module applies, and that the session/project is untouched.
- The real-index casting patterns (KNOWN_CASTING_PATTERNS) were only exercised via PinIndex here.
