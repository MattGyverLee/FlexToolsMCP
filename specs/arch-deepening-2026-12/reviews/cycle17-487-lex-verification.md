# Cycle 17 live verification (747ad35 #487, 062f315 #492 P2 follow-up)

**Verdict: PASS** (one pre-existing, unrelated mock failure noted below)

| # | Step | Result |
|---|------|--------|
| 0 | Import path | Bare `.venv python -c "import flextoolsmcp"` -> ModuleNotFoundError (package is not pip-installed in the venv; nothing resolves to any worktree). Under pytest, tests/conftest.py inserts `<checkout>/src` (relative to conftest), so it resolves to D:/Github/_Projects/_LEX/FlexToolsMCP/src/flextoolsmcp/__init__.py (verified with the same sys.path insert). `pip install -e .` NOT run (not needed; before = after). Worktree for #487 gone; issue-118 and issue-96 are not on any import path. |
| 1 | Pre-check Target (handle_run_module, write_enabled=False) | entry_count=252, TEST_ headwords 0 |
| 2 | `FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target pytest -q -m requires_flex tests/test_issue92_write_path_e2e.py` | 4 passed in 213.36s, 0 skipped, no contention/retry output |
| 3 | Post-check Target | entry_count=252, TEST_ headwords 0 (no residue) |
| 4 | Mock suite `-m "not requires_flex"`, 344 test_*.py files partitioned into 12 chunks (parse x4 round-robin, issue1/2/3/4, issue-other, rest x3); partition asserted complete and disjoint (344 of 344) | 6013 passed, 1 failed, 1 skipped (chunk sums: 201+358+93+302+309+312+182+125+1139+1252+1143+568; failed one counted separately). Chunks ran 3 lanes in parallel, each under ~5.5 min. |
| 4b | The 1 failure: tests/test_find_examples_success_envelope.py::test_find_examples_success_stamps_contract_and_status (status 'error' != 'ok') | Fails when run alone (not order-dependent) AND fails identically at 747ad35~1 (pre-#487 worktree, since removed). Pre-existing, unrelated to #487/#492. Needs a separate issue. |
| 5 | `pytest -q test_preflight_goldens test_preflight_parity test_preflight_module` x2 | 197 passed, 197 passed; `git status --porcelain tests/golden` empty; no regen env var set |
| 6 | measure_preflight_timing.py (informational) | Run 2 medians: plain 41.6 ms (1.31x of 31.62), auto-fix casting 33.7 ms (0.98x of 34.30), typo 35.1 ms (1.10x of 31.75); run 1 typo 37.5 ms. Within 2x/3x limits. CPU load not measured (no wmic); machine otherwise idle. Baseline file untouched. |
| 7 | `git status --porcelain` | ` M .gitignore` plus an untracked cycle17-487-lex-qc.md written by another agent (not staged by this run) |

Notes: live e2e exercised the real Target via handle_run_module (P-A2 validate_only path); zero-residue post-check confirms cleanup. No src/tests edits.
