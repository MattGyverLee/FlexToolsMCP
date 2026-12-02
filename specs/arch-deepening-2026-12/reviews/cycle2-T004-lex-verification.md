# cycle2 T004 - live-gate inventory (static; NO live run; HEAD cdf1c83)

Delta `git log c1c751f..9b0ecd2 -- tests/` lists many unrelated commits (import-chaining, retry assistance, envelopes); `git log` restricted to test_issue92, test_issue130 and test_parse_live*.py returns NOTHING: none of the named suites changed in the delta.

## Per-suite
- tests/test_issue92_write_path_e2e.py: `pytestmark = requires_flex` (@ :55). Drives the REAL handler `execution_mod.handle_run_module` via asyncio.run (:139, :262, :173, :301), real project resolution (no monkeypatch, :107). Writes with write_enabled=True, then a SEPARATE read-back run_module (write_enabled False) asserts persistence. Two tests: `test_setgloss_persists_across_close_and_reopen @ :87`, `test_applysyncableproperties_persists_across_close_and_reopen @ :186`.
- tests/test_issue130_facade_receiver_write_gate.py: only `@pytest.mark.requires_flex` at :512 (`TestIssue130AgainstShippedIndex`). All other classes (TestIssue130LiveRepro @ :172, incl. `test_unprotected_writes_gate_fires @ :186`) are UNMARKED, static-analysis/preflight gate tests: no LCM open, no write, no reopen. "Live" in the name means the verbatim probe, not a live DB.
- tests/test_parse_live.py: `requires_flex` (:85). Drives parse runner/pool/handlers; read-only parse (no write). `test_scenario_1_... @ :323`, reload `@ :409`, `test_a_real_lexicon_produces_the_ok_outcome @ :1409`.
- tests/test_parse_live_cp3.py: `requires_flex` (:63). Scope/batch/kill/cancel; `test_t123_and_t125_identifiers_are_stable_across_sessions @ :349` does close+reopen but read-only.
- tests/test_parse_live_cp4.py: `requires_flex` (:57). Module docstring says "CP4 filing path", but the only tests collected are guard tests + `test_t081_the_eligibility_port_matches_the_loaded_grammar @ :207` and `test_t081_parity_holds_on_the_scale_project_too @ :222` (parity probe subprocess). NO test calls a filing handler or writes.
- tests/test_parse_live_cp5.py: `requires_flex` (:76). Handlers: handle_flextools_parse_sandbox (all actions), health, parse_status/log/diff (:486-505), parse_text (:1385). Sandbox is read-only by design (`test_s9_invalidation_sandbox_untouched @ :1022` hashes folder before/after). The only write is S9, opt-in via FLEXTOOLSMCP_CP5_LIVE_WRITE=1 to its own scratch copy (:28, :199) - skipped by default.

## Answers
1. YES. test_issue92 still drives a real run_module write (SetGloss, ApplySyncableProperties) with close/reopen read-back; untouched by the delta. Caveat: (:55) needs a resolvable real project; the file takes a project_name from a fixture/env - confirm it points at Target at run time.
2. FILING WRITE: none found. No live test calls a filing handler (grep for handle_*file*/filing handlers in tests: no hit); cp4 "filing" tests are parity/guard only.
3. SCAN run: none found live. Scan is only covered by non-live tests (e.g. test_issue133_pattern_scan_mask.py, requires_flex but pattern-mask, not a scan run). parse suites cover parse runs, not the "scan" of item 3.
4. validate_only live: none. test_issue49_validate_only.py is mock/preflight (tests @ :530, :570, :681); it has no requires_flex marker.
5. Gaps / proposed prerequisite tasks
 - G1 (Lane A, execution.py): add a live test driving handle_run_module with validate_only=True on Target (write_enabled script), asserting zero mutation after reopen; model on test_issue92 @ :87.
 - G2 (Lane A): item 1a/1b/2b claim test_issue130 as a live gate, but only :512 is requires_flex and none write; reclassify it as a static gate or add a live blocked-write test (unguarded SetLexemeForm on Target must leave value unchanged on reopen).
 - G3 (Lane B, api-server): add a live FILING write test (filing handler on target_sandbox, re-query after write, reopen). Currently nothing covers it; item 3 gate is unmet.
 - G4 (Lane B or C - decide): add a live SCAN-run test (item 3); name the scan entry point first.
 - G5 (Lane C, parse): cp4 has no filing live test despite its docstring; either add one or correct the gate list in CAMPAIGN.md. Enable/record the S9 opt-in (FLEXTOOLSMCP_CP5_LIVE_WRITE=1) if a parse write gate is wanted for items 4-6.
 - G6 (all): gate runs need FLEXLIBS_REQUIRE_LIVE=1 plus `-m requires_flex`; the repo's tests use requires_flex, not requires_live_project, so the verification-agent command's marker filter would select ZERO of these files. Fix gate command in CAMPAIGN.md.
Note: static only; collect-only not run (reading sufficed).
