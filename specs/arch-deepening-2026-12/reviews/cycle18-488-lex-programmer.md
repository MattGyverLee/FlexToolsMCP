# Cycle 18: #488 (1b/4) run_module on the shared preflight module - lex-programmer report

Commit: 3d74da3 on main (refs #488). origin/main had nothing new, so no rebase was needed. Goldens, parity, module, autofix and tests/evals re-run green after commit.

## Files
src: handlers/execution.py; preflight/{__init__,gates,helpers,types}.py; new preflight/autofix.py, session_updates.py. Docs: ADR-0001 (P2-6). Tests: new tests/test_preflight_autofix.py (30); tests/preflight_pin_support.py (patch_preflight, stop_before_execution); 29 existing test files retargeted from execution_mod to the preflight modules.

## D1 fixture
tests/test_preflight_parity.py (not a golden) renamed `test_post_fix_recheck_is_the_full_decision__d1_updated_by_488`. Reason: the recheck is now the full casting decision, so the run is rejected at casting on the typo the cast exposed instead of running. Same-gate rejection carries no auto-fix note. No golden changed (`git status tests/golden` empty).

## New tests (preflight() seam, plus 2 handler-level)
Update rule (data only, up to first reject, grants survive a later reject, casting-warn signal, redirect grant); switches (off by default, never on write runs); acceptance (unprotected-write typo declined, failed validation declined); limits (one casting, one typo, typo-then-casting, casting-then-typo); recheck from gate 1; earlier-gate note, later-gate and same-gate no note; handler test validates the note against RejectionEnvelope. Red demos: removing the first-reject cut and the `done` limits failed the tests (limits hung, as an unbounded loop would). Also rewrote source-scan tests in issue80/issue82 as behavioural tests, and issue313 (casting is now consulted, but atomic wins).

## Intended output drift
- D1 stricter recheck (above).
- validate_only read-only hvo/AddCustomField notes now use run_module's paragraph (P2-2); getall note unchanged.
- cert/cud_info (and so is_mutating_script) come from the patched code after a read-only fix.
- `auto_fix_note` on a rejection at a gate earlier than an accepted fix.
- session.summary() is called on every reject.
- checks[] unchanged; validate_only keeps auto_fix off (#489).

## Suite (not requires_flex, 12 chunks, partition asserted to cover 345 of 345 files)
parse0 184; parse1 201; parse2 309; parse3 312; issue1 356; issue2 93; issue3 568 (2 issue313 failures fixed after the run); issue4 125; issue-other 302; rest0 1233 + 1 known failure (test_find_examples_success_envelope); rest1 885 + 1 skipped; rest2 1445. Total 6013 passed, 1 skipped, 1 known failure, plus 3 tests added afterwards (re-run green). Count caveat: per-file collection of every modified test file is identical to HEAD, so no tests were lost; the 6013 figure is not a like-for-like match with cycle 17 because the file set grew by 30 tests. rest chunks ran 4:22-6:42 (3 background lanes).

## Timing (baseline 31.62 / 34.30 / 31.75 ms; limits 2x plain, 3x fix)
Runs, plain / casting-fix / typo-fix: 1.14 / 1.05 / 1.09; 1.30 / 1.15 / 1.26; 1.05 / 1.04 / 1.33; one noisy first run had casting 1.41. All within limits.

## Live (Target, FLEXLIBS_REQUIRE_LIVE=1)
No pytest leftovers (python processes were pyright and muse). Pre: entry_count 252, TEST_ headwords 0. `test_issue92_write_path_e2e.py`: 4 passed, 0 skipped (194.8 s). Post: entry_count 252, TEST_ 0.

## Deviations from #488
- Typo fix is also tried when the first reject is unknown_method and the chain gate has raw issues (the #306 deferral hands method typos to unknown_method; they were auto-fixed before). Needed by two existing tests.
- Syntax errors are still answered before the Start block (early parse), not through the gate render.
- `_build_validate_only_checks` keeps its kwargs form (optional `request=`) until #491; old private names stay re-exported from execution.py.
- Same-gate rejection after a fix carries no note (literal "earlier gate").
- Trailer is `Claude Sonnet 5.5` (session attribution rule), not the Opus 5.5 named in the task.
