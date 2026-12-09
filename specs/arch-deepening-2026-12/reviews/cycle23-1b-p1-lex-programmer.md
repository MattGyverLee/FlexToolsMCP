# Cycle 23: 1b P1 fixes (lex-programmer)

Pushed: 8651794 (fast-forward to origin/main, refs #491). Worktree rebased onto origin/main (trivial). Mock-only; no live tests.

## Items
1. Gate N labels: DONE. `preflight/gates.py` (`# --- Gate N: name ---` before each evaluator; module docstring now says numbers are historical ids, not tuple positions). Source: `git show 1df777a^:.../execution.py`.
   Table: syntax 1, server_state 2, partial_module_structure 3, top_level_main_invocation 3a, unknown_import 3a2, deprecated_member 3b, atomic_property_iteration 3b2, reflection_bypass 3c, unprotected_writes 4, casting 5, api_discovery_required 6, undiscovered_entity 7, undefined_variables 8, missing_imports 9, wrong_library_imports 10, invalid_api_chain 11, unknown_method 12, nested_unit_of_work 13, hvo_literal_write_risk 14, raw_addcustomfield_write_risk 15, getall_unsafe_idiom 16.
   Dangling refs: validators.py:7938 (Gate 3), e2e:634 (Gate 4), preflight_runner.py:154 (Gate 5) all resolve correctly. docs/workflow-detail.md: entity-typo "Gate 10" corrected to Gate 11 (lines ~200, 321); "Gate 11 acquires the asyncio.Lock" (~431) reworded to the exclusive-access ladder (not a numbered gate).
2. Auto-fix note: DONE. `autofix.py` build_auto_fix_note (2 extra lines) and describe_fixes ("... (read-only runs only; a write_enabled=True run is rejected until the source is edited)"). TOOL-CONTRACT.md updated; USAGE.md does not quote it. No test pinned the strings (tests use startswith).
3. Dead writer: DONE. Deleted `_record_inline_discovery`, `_RAW_UOW_PATH`, `_inline_discovery_docs` aliases from execution.py (uses inlined to `_pf_helpers.*`). Retargeted tests/test_issue340 to `session_updates.record_inline_discovery`; tests/test_rejection_payloads.py also imported the alias, retargeted to `preflight.helpers.inline_discovery_docs`. helpers.py docstrings fixed (4 sites).
4. Host seam: DONE. execution.py `_log_discovery_gate_notes` passes `stateless=stateless`. New tests/test_preflight_discovery_log_host_seam.py (2 tests). Red-demo: with the kwarg removed, `test_host_stateless_log_note_matches_the_gates_skip_decision` FAILS (zero-discovery line logged although host is stateless); restored, passes.
5. CHANGELOG: DONE (one entry, #485-#492, inserted at sorted position under Fixed).
6. Carve-out comment: DONE at tests/test_exclusive_access_gate.py (~l.427), cites #484 Out of Scope. docs/adr untouched.
7. P2s: 7a DONE (invariant comments at preflight/__init__.py auto-fix guard and execution.py run_module exclusive-access block; comment-only, no assert). 7b DONE (bare poisoned body -> unprotected_writes, spawned == []). 7c DONE (validate_only uses `_pf_report.code_tree` / `.code`, pre-parse removed; run_module already used report.code_tree). Behaviour identical; exclusive-access tests pass unchanged.

## Goldens
Changed, for note wording only: tests/golden/responses/auto_fix_casting_applied.json, auto_fix_typo_applied.json (regenerated via tests/make_golden.py --regen after updating its hardcoded note text). Third golden unchanged.

## Tests (venv: primary .venv; 8 chunks, each test file once, run in parallel)
915 (1 skipped) + 497 + 281 + 551 + 679 + 1318 + 1187 + 625 = 6053 passed, 0 failed; plus tests/evals 49 passed, 3 skipped. Total ~6102 passed (baseline 6100 + 2 new). Goldens/parity/module/vo_autofix/contract_cleanup/autofix set (+new test) twice: 264 passed each. `validate_integrity.py server`: OK. Pre-commit (ruff etc.) passed on the second commit attempt (first failed on 2 unused imports in my new test; fixed; no --no-verify).

## Not done
Other P2s left for the follow-up issue. Live gate not run.
