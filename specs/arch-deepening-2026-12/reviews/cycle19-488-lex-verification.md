# Cycle 19 verification: 3d74da3 (#488, 1b/4, run_module + auto-fix loop on the shared preflight module)

**Verdict: PASS.** HEAD 44a3a52, main == origin/main, no rebase/merge in progress. No src/ or tests/ edits; mutations were reverted with `git checkout`.
Machine load: ~49% CPU (the #489 worktree was running), so wall times are inflated vs cycle 18.

| # | Check | Result |
|---|-------|--------|
| 1 | Live gate: `FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target pytest -q -m requires_flex tests/test_issue92_write_path_e2e.py` (P-A3 blocked unguarded write, P-A2/#474 validate_only zero-mutation, setgloss and applysyncableproperties persistence across reopen) | **4 passed, 0 skipped, 202.95 s.** Target before: entry_count 252, TEST_ headwords 0. After: 252, TEST_ 0. Counted read-only via handle_run_module (write_enabled=False), same method as cycle 17. No leftover pytest processes before the run. |
| 2 | Full mock suite `-m "not requires_flex"`, 16 chunks, partition asserted disjoint and complete: **346 of 346** files (345 in tests/ + tests/evals/) | **6062 passed, 4 skipped, 0 failed.** Chunks (passed): parse0 184, parse1 201, parse2 309, parse3 312; issue0 464, issue1 285, issue2 161, issue3 534; rest0 536 (+3 skipped, evals), rest1 439, rest2 305, rest3 312, rest4 412, rest5 863 (+1 skipped), rest6 347, rest7 398. Slowest chunk 3:04. The known failure tests/test_find_examples_success_envelope.py did NOT fail in this partition (an earlier file in its chunk loaded the API index; consistent with the cycle 18 isolation diagnosis, still an open #491 item). Reconciliation with cycle 18 (6013 + 3 = 6016): this run adds the 45 evals passes the 345-file cycle 18 partition omitted (6061); the residual 1 is unexplained bookkeeping (cycle 18's own count was approximate), not a lost test. no order-dependent failures appeared, so no re-runs were needed. |
| 3 | Goldens + parity + module + autofix (+ assistance_hints) x2: tests/test_preflight_{goldens,parity,module,autofix,assistance_hints}.py | 230 passed, 230 passed. `git status --porcelain tests/golden src/flextoolsmcp/index` empty. tests/evals: **45 passed, 3 skipped.** |
| 4 | Timing: measure_preflight_timing.py, medians vs baseline 31.62 / 34.30 / 31.75 ms (plain / casting fix / typo fix) | Run A: 24.20 / 23.92 / 27.01 ms (0.77x / 0.70x / 0.85x). Run B: 22.85 / 23.30 / 24.43 ms (0.72x / 0.68x / 0.77x). (Two earlier invocations during setup showed typo samples ~31-34 ms, also within limits.) Limits 2x plain, 3x fix: met by a wide margin. Baseline file untouched. |
| 5 | Mutation spot-check (one production mutation in src/flextoolsmcp/server/preflight/gates.py each, restored with `git checkout -- <file>`) | see below |
| 6 | `git status --porcelain` after all mutations | ` M .gitignore` only (plus untracked cycle 19 reports from other agents, not touched) |

## Check 5 detail

| File | Mutation | Went red | Restored |
|------|----------|----------|----------|
| test_issue55_write_safety_ladder.py | `_gate_unprotected_writes`: cert hardcoded certified-readonly (ignores the patched `certify_script_readonly`) | `TestRung3ConfirmationEnforcement::test_guarded_index_only_mutation_still_refused_without_confirmed` (1 failed, 12 passed) | yes |
| test_issue306_unknown_method.py | `_gate_unknown_method`: detector result replaced by "no unknown" | `TestRunModule::test_rejects_with_unknown_method_not_unprotected_writes[direct]` (-x run) | yes |
| test_shared_mode_write_gate.py | `_gate_unprotected_writes`: cert hardcoded NOT certified (the stub that lets writes past preflight no longer lands) | `TestGateWiring::test_free_proceeds_with_no_advisory` (1 failed, 23 passed) | yes |
| test_issue82_writeability_reject_logging.py | `_gate_unprotected_writes`: cert hardcoded certified | `TestHandlerWiring::test_reject_calls_the_guarded_helper` (1 failed, 15 passed) | yes |
| test_nested_uow_gate.py | `_gate_nested_unit_of_work`: detector replaced by `has_nested_uow_risk: False` | 4 failed: `TestGateWiring::test_raw_uow_construct_refused_write_enabled`, `::test_helper_constructor_refused_write_enabled`, `TestModeConditionalMessage` x2 | yes |

After the last restore the 5 files together: 132 passed.

## Findings

1. No regressions. All 5 retargeted files are sensitive to the production gates they now exercise, so the `patch_preflight` retargeting did not silently neuter them (none stayed green under its mutation).
2. Sensitivity is narrow in some files: test_issue82 and test_issue55 each catch the cert mutation in only 1 test, and test_shared_mode_write_gate catches the opposite-direction mutation in 1 test. The retargeted stubs are effective, but only one assertion per file proves it. Informational, not a defect.
3. test_issue82 `TestHandlerWiring` still asserts by source-scanning `handle_run_module` text for `_log_writeability_reject(*rejection.writeability)` (plus the behavioural rejection check); the mutation went red via the behavioural half.
4. tests/test_find_examples_success_envelope.py: did not fail in this chunking; the test-isolation bug remains latent (scope in #491).
5. `tests/live_status.json` does not exist in this repo (the flexlibs convention); liveness is evidenced by the 4 passed / 0 skipped result under FLEXLIBS_REQUIRE_LIVE=1 plus the unchanged-Target counts, not by that file.
6. Chunk wall times ran up to 3:04 under load; partition of 16 chunks used instead of cycle 18's 12 to stay under the 4 minute cap.
