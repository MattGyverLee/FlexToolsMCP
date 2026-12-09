# live-491: one gate chain; cert reuse in run_module / validate_only (#491, 2d3fc4f)

- run_mode: live
- project: Target (shared, non-empty; invariant = zero TEST_ headwords)
- date: 2026-12-09
- HEAD: 6fc23bceaea3e7b50f0902a203991cef405cb89f (docs-only on top of code commit 2d3fc4f)
- tests/live_status.json: N/A (flexlibs convention; absent in this repo)

## Live gate (P-A2, P-A3 and the two persistence tests)
Command: `FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target .venv/Scripts/python -m pytest -q -s -rA -m requires_flex tests/test_issue92_write_path_e2e.py`
Result: 4 passed, 0 skipped in 221.63s.
- PASSED test_setgloss_persists_across_close_and_reopen
- PASSED test_applysyncableproperties_persists_across_close_and_reopen
- PASSED test_validate_only_write_module_leaves_lcm_unchanged_across_reopen (P-A2)
- PASSED test_unguarded_write_is_rejected_and_leaves_lcm_unchanged (P-A3)

TEST_ counts: Target entries=0, TEST_-prefixed headwords=0 measured AFTER the run (ad hoc read-only probe, project.LexEntry.GetAll + GetHeadword). Pre-run count was not measured separately in this session; live-489 recorded 0/0 at its end and the e2e fixtures' own sweep/cleanup passed. Entry count is informational only.

## Exclusive-access probe (ad hoc, read-only; validate_only=True, write_enabled=True, confirmed=True, real API index, Target)
Script: scratchpad p491/probe491.py. Wrapper row ws.wrapper (`project.WritingSystems.SetFontName(ws,'Arial')` inside `if modifyAllowed:`); raw row ws.raw.container (`project.lp.AddToCurrentVernacularWritingSystems(None)` inside `if modifyAllowed:`). Both validate_only, so nothing executes.

New code (2d3fc4f, flextoolsmcp from primary src) vs pre-cert-reuse (dccf0ff, worktree arch-1b-5-vo-autofix src, read only):
- wrapper: status validated; verdict/access "free"; probed true; exclusive_access {required: true, blocking: false, operations: [WritingSystemOperations.SetFontName, key ws.wrapper, line 4, source wrapper, crashes_holder]}  -- identical in new and dccf0ff
- raw: status validated; verdict "free"; probed true; exclusive_access {required: true, blocking: false, operations: [project.lp.AddToCurrentVernacularWritingSystems, key ws.raw.container, line 3, source raw, crashes_holder]}  -- identical in new and dccf0ff
- project_lock keys identical: blocking, exclusive_access, lock_note, locked, probed, sharing_enabled, verdict. Diff of the two outputs: empty.
- Count probe after: entries=0 test=0 (both runs).

Write-enabled real run: not run: no residue-free write shape (WS Ensure needs a known-active tag; not guaranteed on shared Target).

## HONEST COVERAGE NOTE
FLEx was not holding Target, so the verdict was "free", not open_shared. The requires_exclusive_access REFUSAL branch was NOT exercised live. It is covered only by the mock tests in tests/test_exclusive_access_gate.py. What the live probe does show: detection (required/operations) and the reused cert produce the same exclusive_access block as the pre-#491 code for a wrapper row and a raw row.

## Cleanup
No writes performed by the probe. Post-probe Target: 0 entries, 0 TEST_.

## Result
[PASS]
