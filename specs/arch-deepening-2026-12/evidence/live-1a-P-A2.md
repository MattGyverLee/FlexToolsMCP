# live-1a-P-A2: validate_only on a writing module leaves the LCM unchanged (#474)

- run_mode: live
- project: Target (FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target, FLEXLIBS_REQUIRE_LIVE=1)
- date: 2026-12-03
- test: tests/test_issue92_write_path_e2e.py::test_validate_only_write_module_leaves_lcm_unchanged_across_reopen

Method: Target holds 0 lexical entries, so the test seeds one disposable
TEST_474_ entry + sense (tracked by GUID; Hvo is NOT stable across reopen),
reads the gloss (pre-state), runs handle_run_module(validate_only=True,
write_enabled=True) on a module that SetGloss-es that sense, reopens (fresh
run_module call) and re-queries, then deletes the TEST_ entry in `finally`.

- pre  (read from LCM):          'TEST_474_pre_26840e0d'
- post (re-queried after reopen): 'TEST_474_pre_26840e0d'   -> UNCHANGED
- cleanup: TEST_ entry deleted; Target entry count re-queried = 0 (as found).

pytest (-k validate_only): `1 passed, 2 deselected`.
Full file: `2 failed, 1 passed` -- the two PRE-EXISTING tests
(test_setgloss_..., test_applysyncableproperties_...) fail with
IndexError (entries[0]) because Target has zero lexical entries; this is an
environment precondition of those tests (they require >=1 entry with a sense),
not a regression.

## T010.6b follow-up (commit 6ac1be0, refs #474)
- Red: 2 failed, 1 passed in 43.44s (IndexError entries[0], empty Target)
- Green: 3 passed in 77.58s (FLEXLIBS_REQUIRE_LIVE=1, Target)
- Target lexical-entry count: before 0, after 0 (TEST_ entries 0)
