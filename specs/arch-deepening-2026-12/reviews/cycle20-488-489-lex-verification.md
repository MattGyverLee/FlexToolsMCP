# Verification Report -- cycle 20, #488 + #489

**Verdict:** [PASS]
**Live run:** yes | **run_mode:** live | **Project:** Target
**HEAD:** a4228109613cafd3207d98fa836121a194754aa9 (contains 3d74da3 and dccf0ff)
**Evidence:** specs/arch-deepening-2026-12/evidence/live-488.md, live-489.md
(tests/live_status.json: N/A, flexlibs convention, absent in this repo)

| # | Check | Observed | Status |
|---|-------|----------|--------|
| 1 | Live gate tests/test_issue92_write_path_e2e.py, FLEXLIBS_REQUIRE_LIVE=1, -m requires_flex | 4 passed, 0 skipped, 201.79 s | [PASS] |
| 2 | Target invariant | TEST_ headwords 0 before and after; entry_count 0 before and after (cycle 19 saw 252; shared project changed, informational) | [PASS] |
| 3 | P-A2/#474 validate_only zero mutation | gloss 'TEST_seed_5e0cfedc' pre and post | [PASS] |
| 4 | P-A3 unguarded write blocked | unprotected_writes; gloss unchanged 'TEST_seed_41d3bd98'; control guarded write visible | [PASS] |
| 5 | setgloss / applysyncableproperties persist across reopen | passed (values asserted in-test, not printed; assert lines cited in live-488.md) | [PASS] |
| 6 | #489 real-index probe, read-only | casting: vo note "would auto-fix ... ILexEntry(entry).HeadWord" = real run's applied code; typo: vo note 'LexEntrys' -> 'LexEntry' (94%) = real run's auto_fixes_applied; verdicts agree | [PASS] |
| 7 | Mock suite, 24 chunks, partition asserted disjoint and complete (347 files) | 6082 passed, 4 skipped, 1 failed (known tests/test_find_examples_success_envelope.py, chunk07) | [PASS] per bar |
| 8 | Goldens x2 (goldens, parity, module, autofix, vo_autofix, assistance_hints) | 251 passed, 251 passed; git status tests/golden + src/flextoolsmcp/index empty | [PASS] |

## Findings
1. The known failure reproduces ALONE and with its predecessor (test_exclusive_access_detect.py): 1 failed. It is the #491 test-isolation bug (cycle 19 passed it only because an earlier file in the chunk loaded the API index). No other failures.
2. Cycle 19 had 346 files / 6062 passed; now 347 files (adds test_preflight_vo_autofix.py) / 6082 passed.
3. Probe casting fixtures fail at runtime in a real run (undefined or None `entry`); that is synthetic-fixture runtime behaviour, after preflight passed with the identical rewrite.
4. Slowest chunk 3:35 (chunk05); 24 chunks kept every command under 4 min.
5. .gitignore left unstaged; untracked cycle20-489-lex-qc.md is not mine and was not committed.
