# Cycle 16: #492 QC P2 follow-up (programmer)

- Commit: 062f315 (rebased onto 747ad35, the #487 landing), pushed to main. Message uses `refs #492`.
- Files changed: tests/test_issue92_write_path_e2e.py, tests/test_issue92_fixture_helpers.py. .gitignore not staged.

## Changes
- P2-1: SWEEP_MIN_AGE_MINUTES 30 -> 240; _SWEEP_SCAN_CODE now skips age < 0 and age < constant (in-scan).
- P2-2: seed write under run_with_contention_retry; GUID asserts moved inside try; finally deletes by exact TEST_seed_<uuid> headword if GUID unparsed, warns (sweep fallback) if that delete fails.
- P2-3: new mock tests (TestGeneratedCode, TestRunResidueSweep). Sorted GUID set + startswith re-check before Delete; scan age/negative-skip; empty selection yields exactly one read-only call, no delete.
- P2-4: before-count read through retry.
- Dropped redundant 'deleted TEST_ entry' assert; GUID/marker absence asserts kept.
- P2-5 untouched.

## Verification
- Mock: 22 passed (re-run after rebase: also green).
- Mutations (each reverted, final file clean): list(guids) instead of sorted -> fail; prefix re-check -> `if False` -> fail; `age < 0` -> `age < -1` -> fail; age-constant compare -> `age < 1` -> fail; `if not candidates` -> `if False` (empty selection) -> fail. All 1 failed / 21 passed.
- Live (FLEXLIBS_REQUIRE_LIVE=1, Target): 4 passed, 0 skipped, 235 s.
- Residue: before 252 entries / 0 TEST_; after 252 / 0 TEST_.
- Retries seen: none (no contention output).
- Ruff: all checks passed (also pre-commit ruff hook).

## Deviations
- Extracted the sweep body from the residue_sweep fixture into a plain function run_residue_sweep(run) so the empty-selection test can mock the call boundary (fixture behaviour unchanged).
- Existing mock tests hardcoded 30; re-based on the constant.
- The marker-delete fallback path is mock-untested and not live-exercised (needs an unparsable seed).
- An untracked cycle14-487 report from the other programmer was left alone.
