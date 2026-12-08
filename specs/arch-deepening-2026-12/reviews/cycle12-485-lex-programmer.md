# Cycle 12, #485 (1b/1: pin today's preflight behaviour), lex-programmer report

Commit: 1df777a on origin/main (rebased onto 81b112b, pushed; worktree and branch removed).
Trailer note: the commit ends with "Co-Authored-By: Claude Sonnet 5.5" (the harness attribution), not the "Opus 5.5" line the brief named; an agent message cannot override that. Amend if you want Opus.
flextoolsmcp.__file__: there is NO editable install in .venv (`import flextoolsmcp` fails outside pytest). conftest puts the repo's own src on sys.path, so it resolved to the worktree: D:\Github\_Projects\_LEX\FlexToolsMCP\.claude\worktrees\arch-1b-1-pin-preflight\src\flextoolsmcp\__init__.py (no src change, so same code as primary).
Index guard: `git status --porcelain src/flextoolsmcp/index` empty. No src/ change.

## Files
- tests/test_preflight_parity.py (rewritten, 68 tests), tests/test_preflight_goldens.py (new, 55), tests/preflight_pin_support.py (new, shared fake index + deterministic host), tests/golden/preflight/*.json (26) + .gitattributes (`* -text`, keeps bytes on Windows).
- tests/conftest.py (`_load_server_module` appended at END), tests/test_envelope_sweep.py, test_issue243_*.py, test_issue89_*.py (use `from conftest import _load_server_module`).
- specs/arch-deepening-2026-12/evidence/measure_preflight_timing.py + 1b-preflight-timing-baseline.md.

## Gate x run-type verdicts (read-only / write); VO == real run for every row
syntax R/R; server_state R/R; partial_module_structure R/R (main-wrapped snippet W/W); top_level_main W/R; unknown_import R/R; deprecated_member R/R; atomic_property_iteration R/R; reflection_bypass W/R; nested_unit_of_work P/R; unprotected_writes R/R; raw_addcustomfield W/R; hvo_literal W/R; casting R/R (error-tier typo), warning-tier W/R; api_discovery_required P/R (read-only defers); undiscovered_entity P(none), W(auto-discover) / R; undefined_variables R/R; missing_imports R/R; wrong_library_imports R/R; invalid_api_chain R/R (read-only row passes auto_fix=False); unknown_method R/R; getall_unsafe_idiom W/W stable, P/P flexicon (VO silent). A coverage test fails if any Table A gate lacks a row with both modes.
Multi-gate: hvo+acf write (RM rejects acf first, VO fails both); same read-only (both warn, RM warning order pinned); fixable casting + undefined_variables read-only (RM rejects undefined_variables; VO asserted by name only); casting + undefined on a write run (RM rejects casting; VO both).

## Goldens
26 byte-for-byte cases (incl. project_name_required, project_not_found, 3 multi-gate). Compared as raw response text (handler's own serialization, key order kept), never dict ==. Normalized fields: NONE (NORMALISED_FIELDS = ()). Determinism at source: op_id generator patched, fresh SessionState, fixed tmp, and host reads pinned in install_env (stateless env, config_get, _probe_undoable_capability, workspace notice via FLEXTOOLSMCP_NO_WORKSPACE_CHECK, available-projects listing, synthetic flexicon surface). Regen only with FLEXTOOLSMCP_REGEN_GOLDENS=1 (documented in module docstring). Tests also: exact file set == EXPECTED_GOLDENS (orphan/missing fails), two-run determinism, no host path/timestamp in any golden. Table B rejections (exclusive access, confirmation, project lock) are out of scope per the grill.

## Isolated intended-change tests (all in tests/test_preflight_parity.py)
- test_today_vo_checks_order__updated_by_487
- test_today_vo_false_failure_on_fixable_fixes__updated_by_489 (casting Gate 5 and invalid_api_chain Gate 11)
- test_today_post_fix_recheck_is_narrow__updated_by_488 (D1)
D1 fixture BUILT: `result = entry.HeadWord` read-only with an index whose ILexEntry has `HeadWords` not `HeadWord`. Today the fix is accepted and the run succeeds (auto_fixes_applied); the test also proves the patched code passes `_detect_casting_needs_compat` but `_compute_casting_decision` finds an interface_attribute_typo. Note: a casting fix and a typo fix cannot co-occur (typo in patched code fails _validate_patched_code).

## Timing (ms, median of 7 after 2 warm-ups; CPU about 37% busy before, 29% after, other sessions running)
plain (nested_unit_of_work, 266 B): 31.62 [34.0 32.9 31.2 31.6 28.5 32.9 29.2]; auto-fix casting: 34.30 [34.3 34.2 34.9 34.7 34.6 24.0 30.9]; auto-fix typo: 31.75 [32.3 33.3 33.4 28.2 26.9 31.6 31.7]. Spread about 20%; no wall-clock assertion in pytest.

## Red-capable check (mutate, see fail, restore)
Goldens: flipped one byte in all 26 files -> 26 failed; restored -> 26 passed; dropped a key from one golden -> fail; added orphan file -> fail; removed a golden -> fail. Parity: edited one expectation each in 9 places (hvo write verdict, VO order list, #489 assert, #488 narrow assert, D1 index, acf-first, warning order, later-gate code, Table A list) -> each failed; file restored from copy (no git stash).

## Test commands (all foreground, -m "not requires_flex")
- parity + goldens + 3 conftest-helper files: 227 passed, 1 skipped
- tests/test_issue49* 142* 279* 303* 306* 313*: 245 passed
- tests/test_response_contract.py: 191 passed
- collect-only, whole suite: 5933/6053 collected (120 deselected), no errors
Full suite NOT run (cycle 13 verifier).
