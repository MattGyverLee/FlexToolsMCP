# live-488: run_module + shared-preflight auto-fix loop (#488, 3d74da3) -- write path live gate

- run_mode: live
- project: Target (FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target, FLEXLIBS_REQUIRE_LIVE=1)
- date: 2026-12-08
- HEAD: a4228109613cafd3207d98fa836121a194754aa9 (contains 3d74da3 and dccf0ff/#489)
- command: `FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target .venv\Scripts\python -m pytest -q -s -rA -m requires_flex tests/test_issue92_write_path_e2e.py`
- result: **4 passed in 201.79s, 0 skipped**
- tests/live_status.json: N/A (flexlibs convention; absent in this repo)

## Target invariant (read-only, handle_run_module write_enabled=False)
- before: entry_count 0, TEST_ headwords 0
- after:  entry_count 0, TEST_ headwords 0
- note: cycle 19 saw 252 entries; Target's content changed between sessions (shared project). The invariant (zero TEST_ headwords) holds before and after. Each test also printed `[E2E] entry_count before=0 after=0`.

## Per-test results (PASSED)
1. test_setgloss_persists_across_close_and_reopen -- PASSED
2. test_applysyncableproperties_persists_across_close_and_reopen -- PASSED
3. test_validate_only_write_module_leaves_lcm_unchanged_across_reopen -- PASSED
4. test_unguarded_write_is_rejected_and_leaves_lcm_unchanged -- PASSED

## PRE/POST values
The setgloss and applysyncableproperties tests do not print their values. The re-queried-from-LCM comparison is the assert in-test, after a fresh handle_run_module call (reopen), by seeded-entry GUID:
- setgloss: tests/test_issue92_write_path_e2e.py:416-423 -- read_data success, then `assert persisted_gloss == marker` (persisted_gloss parsed from the read-back run's `persisted_gloss=` message).
- applysyncableproperties: tests/test_issue92_write_path_e2e.py:521-533 -- `assert persisted_definition == marker` and `assert persisted_sciname == marker`.
- Teardown (:345-354): cleanup success, then guid_hits == 0 and marker_hits == 0 (seeded TEST_ entry absent).

Values printed by the run (-s):
- P-A2/#474 (validate_only): `[E2E-474] run_mode=live (project_lock probed against the real project)`; `pre_gloss='TEST_seed_5e0cfedc' post_gloss='TEST_seed_5e0cfedc'` -> UNCHANGED.
- P-A3 (unguarded write blocked): rejected with error_code unprotected_writes ("Found 3 unprotected mutation(s)"); `before='TEST_seed_41d3bd98' after_rejected='TEST_seed_41d3bd98' attempted='TEST_unguarded-b56eead3'` -> gloss UNCHANGED; control guarded write then read back `control_after_guarded_write='TEST_unguarded-b56eead3'` (the harness can see a real write).

## Cleanup
Seeded TEST_ entries deleted by GUID in each fixture teardown; absence asserted; post-run read-only count: 0 entries, 0 TEST_ headwords.

## Result
[PASS]
