# live-1b-p1: 1b review P1 fixes (#491, 8651794)

- run_mode: live
- project: Target (shared; invariant = zero TEST_ headwords)
- date: 2026-12-09
- HEAD: 74e77b804e7104fe5d6be2240ca9ac289991e17a (docs-only on top of code commit 8651794; ancestor check OK)
- tests/live_status.json: N/A (flexlibs convention; absent in this repo)

## Live gate
Command: `FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target .venv/Scripts/python -m pytest -q -s -rA -m requires_flex tests/test_issue92_write_path_e2e.py`
Attempts: 1st pre-count probe hit "Project 'Target' is currently locked by another process"; retried after 60 s and it was free. Gate itself ran once, first try.
Result: 4 passed, 0 skipped in 199.38s.
- PASSED test_setgloss_persists_across_close_and_reopen
- PASSED test_applysyncableproperties_persists_across_close_and_reopen
- PASSED test_validate_only_write_module_leaves_lcm_unchanged_across_reopen (P-A2)
- PASSED test_unguarded_write_is_rejected_and_leaves_lcm_unchanged (P-A3)

## TEST_ counts (read-only probe: handle_run_module over project.LexEntry.GetAll + GetHeadword)
- PRE-run: entries=252, TEST_ headwords=0
- POST-run (and after probes): entries=0, TEST_ headwords=0
- NOTE: the entry count (informational) fell 252 -> 0 across the window. The e2e cleanup/sweep only deletes TEST_-prefixed GUIDs, so this is not attributed to the gate; Target is shared and another session likely restored/cleaned it. Invariant (zero TEST_) holds before and after.

## validate_only probes (read-only; real API index, Target; scratch scripts outside repo)
Rows use validate_only=True, write_enabled=True, confirmed=True, skip_api_check=True (without skip_api_check the api_discovery_required gate fails because no discovery was done in the probe process; that is the probe, not the commit).
- ws.wrapper (`project.WritingSystems.SetFontName(ws,'Arial')` in `if modifyAllowed:`): status validated; project_lock verdict free, probed true, locked false, blocking false; exclusive_access {required true, operations [WritingSystemOperations.SetFontName, key ws.wrapper, line 4, source wrapper, crashes_holder], blocking false}. Matches live-491.md.
- ws.raw.container (`project.lp.AddToCurrentVernacularWritingSystems(None)`): status validated; verdict free; probed true; exclusive_access operations [project.lp.AddToCurrentVernacularWritingSystems, key ws.raw.container, line 3, source raw, crashes_holder]. Matches live-491.md.
- project_lock keys: blocking, exclusive_access, lock_note, locked, probed, sharing_enabled, verdict (identical to live-491).
- casting (`result = entry.HeadWord`, write_enabled=False): status validated; note: "would auto-fix: line 1 [casting] 'result = entry.HeadWord' -> 'ILexEntry(entry).HeadWord' (cast to ILexEntry) (read-only runs only; a write_enabled=True run is rejected until the source is edited)".
- typo (`n = len(list(project.LexEntrys.GetAll()))`): status validated; note: "would auto-fix: line 1 [typo] 'LexEntrys' -> 'LexEntry' (94% match) (read-only runs only; a write_enabled=True run is rejected until the source is edited)".
So the reworded auto-fix note is observed live.

## HONEST COVERAGE NOTE
FLEx was not holding Target (verdict free); the requires_exclusive_access REFUSAL branch was not exercised live (mock tests only). No write-enabled real run beyond the e2e gate's own seeded TEST_ writes. The probes were validate_only. The write_enabled=True rejection of auto-fix is asserted by the note text and mock tests, not by a live write run.

## Cleanup
Probes wrote nothing. Post-run Target: 0 entries, 0 TEST_.

## Result
[PASS]
