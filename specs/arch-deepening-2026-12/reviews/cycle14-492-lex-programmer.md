# Cycle 14 - #492 programmer report

Commit: 9d2a031 (pushed to origin/main; .gitignore not staged). Live run used HEAD 252c2a4 plus the uncommitted working-tree edits of the two files (no rebase between run and commit; #487 had not pushed).

Files: tests/test_issue92_write_path_e2e.py (edited), tests/test_issue92_fixture_helpers.py (new, mock, not requires_flex).

DateCreated: confirmed in src/flextoolsmcp/index/liblcm/liblcm_api_v11.0.0.json, entity ILexEntry, property DateCreated, type DateTime. Also confirmed live by a read-only run on Target: age=81.3 min for entry 0.

Design
- is_contention(result): error_code / error.code in {project_locked, held_by_other}, or held_by_other in verdict/project_lock/holder_pid. Success is never contention.
- run_with_contention_retry: one attempt, then retries after 15/30/60 s only while contention; other errors return at once. Used for cleanup, the absence check, and the sweep.
- Teardown: absence read-only run asserts guid_hits == 0 and marker_hits == 0 (headword containing this run's TEST_seed_<hex>). Counts printed as informational. No count assertion. Teardown asserts stay outside `finally`.
- Sweep: session-scoped fixture residue_sweep, requested by seeded_entry. Read-only scan returns guid/headword/age_minutes (age computed in-module via System.DateTime.Now - DateCreated). Pure select_sweep_deletions (prefix TEST_seed_ AND age >= 30). Write run by GUID only if non-empty (also re-checks the prefix in-module). Logs each deleted GUID and headword. Any failure only warns.
- Docstrings updated (fixture and module header).

Red demos (expectations altered, then restored; 17 pass afterwards): age boundary, non-contention classifier, retry-bound list, fresh-seed ignored, non-TEST ignored, TEST_ but not TEST_seed_ ignored: all went red (3 + 2 + 1 failures across three runs). Mock run: 19 passed (helpers + write_path_gate). No live residue created.

Live: `FLEXLIBS_REQUIRE_LIVE=1 ... -m requires_flex tests/test_issue92_write_path_e2e.py -s` gave 4 passed, 0 skipped (288 s).
- Pre-check Target: 252 entries, 0 TEST_ headwords. Post-check: 252 entries, 0 TEST_ headwords.
- Sweep log: `[E2E-SWEEP] nothing eligible (0 TEST_seed_ entries seen, none >= 30 min old)`.
- Per-test informational counts: 252 -> 252.
- Contention: none met. Two other python.exe processes were present at the start (not mine; left alone).

Deviations / caveats
- The sweep's age and delete path was not exercised live with real residue (none existed, and none was created). The age expression was verified separately by the read-only check above; the selection rule is covered by mock tests.
- DateCreated is compared with DateTime.Now (local); LCM stamps with local time, which the 81 min reading is consistent with, but this was not cross-checked.
- Teardown classification of the cleanup result also asserts the "deleted TEST_ entry" message, as before.
