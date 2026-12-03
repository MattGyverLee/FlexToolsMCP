# cycle4-473 programmer report (#473) -- DONE, sha 1fd3c0f (pushed)

**Shared predicate.** New pure helper `_plan_read_only_auto_discovery(undiscovered, session_state, api_idx) -> (qualifying, still_undiscovered)` in execution.py (next to `_resolve_for_auto_discovery`). The real run's read-only branch now calls it and then does its own recording/redirect; VO calls it and records nothing. In-place edit of the Gates 6+7 block; no new gate label.

**Notes (VO, read-only only; write runs still fail, no note):**
- none undiscovered: `passed:true`, no note
- all resolvable: `passed:true`, "read-only run; the real run would auto-discover X and run (issue #47) -- validate-only records nothing"
- some unresolved: `passed:false`, issues=[remaining], "read-only run; the real run would redirect to discovery for X rather than run your code (issue #80)"

**Tests** (tests/test_preflight_parity.py): rows undiscovered_none / _auto_discoverable / _unresolved_redirect, each read-only and write (Row gained `discovery_entities`; fake index; one seeded unrelated discovery so write reaches the per-entity gate; `real_verdict` treats `discovery_redirect` + `executed:false` as reject). Plus a session-snapshot (discovered/validated/auto/summary, JSON) before==after test for VO on both modes, and a notes-wording test.

**Red (before fix):** `FAILED ...[undiscovered_auto_discoverable-read_only]` -- VO check `passed` False while real run warns/auto-discovers (`assert (False or False)`). Other 5 new rows were already green.
**Green:** parity + issue47 + issue49 files: 78 passed.

**Existing test updated:** `test_issue49_validate_only.py::test_discovery_gates_report_but_do_not_mark_discovered` encoded the false failure (asserted `validation_failed`, passed False for an auto-discoverable POSOperations). Now asserts passed True + note naming POSOperations; its side-effect-free assertions are kept.

**Mock suite:** full run 1 failed (that test), 5730 passed, 3 skipped; after the fix the three touched files pass (78). Full suite not re-run (about 14 min).

**Index guard:** `git status --porcelain src/flextoolsmcp/index` empty after every pytest run and after commit/push; nothing staged but the 3 files.
