# Cycle 13 live verification (1df777a #485, 3bc655b #486)

**Verdict: PASS** (no contention encountered)

| # | Step | Result |
|---|------|--------|
| 1 | Pre-check Target (read-only, handle_run_module write_enabled=False; script in scratchpad) | entry_count=252, TEST_ headwords: 0 |
| 2 | `FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target .venv/Scripts/python -m pytest -q -m requires_flex tests/test_issue92_write_path_e2e.py` | `4 passed in 293.07s` (0 skipped, no lock) |
| 3 | Post-check Target | entry_count=252, TEST_ headwords: 0 (invariant holds, no residue) |
| 4 | `.venv/Scripts/python -m pytest -q -m "not requires_flex"` | `5929 passed, 4 skipped, 121 deselected, 61 warnings, 43 subtests passed in 1232.17s`; 0 failed. Baseline 5831 passed -> +98 (new #485 goldens/parity tests). |
| 5 | `pytest -q tests/test_preflight_goldens.py tests/test_preflight_parity.py` x2 | `123 passed` both runs (9.93s, 9.76s); `git status --porcelain tests/golden` empty; REGEN var unset |
| 6 | `measure_preflight_timing.py` (informational) | CPU load before 90%, after 73% (mock suite running concurrently, so inflated). Run 1 medians: plain 44.1 ms (typo run shown), run 2: plain 47.6 ms, auto-fix casting 41.0 ms, typo 42.6 ms. Baseline: plain 31.6, casting 34.3, typo 31.8 ms. Ratios ~1.5x / 1.2x / 1.3x, under the 2x/3x limits even with load. Baseline file untouched. |
| 7 | `git status --porcelain src/flextoolsmcp/index` | empty |

Notes:
- Live run used real Target via handle_run_module; the e2e fixtures seed/delete their own TEST_seed_ entries and cleanup is confirmed by the zero-residue post-check.
- Did not read tests/live_status.json run_mode; liveness evidenced by 4 passed under FLEXLIBS_REQUIRE_LIVE=1 with zero skips plus the 252-entry read.
- Scratch script: scratchpad/v13/residue.py. No src/ or tests/ edits, no commits.
