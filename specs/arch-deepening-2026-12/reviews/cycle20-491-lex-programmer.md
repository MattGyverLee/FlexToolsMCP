# Cycle 20 - #491 (1b/7 contract cleanup) - lex-programmer report

Worktree: `.claude/worktrees/arch-1b-7-contract-cleanup`, branch `arch/1b-7-contract-cleanup`, based on origin/main a422810.
Local commit: **870372b** (refs #491, NOT pushed). Mock only (`-m "not requires_flex"`), no live LCM, primary checkout untouched except this report.
`flextoolsmcp.__file__` confirmed to resolve into the worktree (interpreter: primary `.venv`).

## Files
src: `handlers/execution.py`, `preflight/helpers.py` (docstrings), `preflight/ports.py` (docstring).
tests: `preflight_pin_support.py`, `evals/preflight_runner.py`, `evals/test_corpus.py`, 4 new `evals/corpus/*.yaml`, new `test_preflight_contract_cleanup.py`, `test_preflight_module.py`, `test_preflight_goldens.py`, `test_issue82_writeability_reject_logging.py`, `test_find_examples_success_envelope.py`, plus ~30 test files retargeted (imports/patches).

## Scope items
### A. Ticket core - DONE (with the exceptions in "Deferred")
- Deleted from execution.py: the `_pf_helpers`/`_pf_autofix` alias block, the autofix re-exports, `_compute_casting_decision`, `_detect_casting_needs_compat`, `_defer_chain_method_issues_to_unknown_method` (def-only, not on the list, same category), `_probe_undoable_capability`, and the now-unused detector/validate_server_state/is_stateless imports.
- `_preflight_env` now builds a plain `LiveHost()` (reads `validators.validate_server_state`, `ports.probe_undoable_capability`, `kernel.is_stateless_client_mode`), not execution.py's names.
- `_log_discovery_gate_notes` is NOT dead (called in run_module): kept; its stateless read now comes from `env.host.stateless_mode()` (a `stateless=` parameter).
- `_build_validate_only_checks(request, *, api_idx, session_state_obj)`: kwargs/direct form deleted (it left auto_fix off). Tests use `validate_only_checks(...)` in preflight_pin_support, which goes through `_build_preflight_request` with `auto_fix=False` by default so tests about other gates are not shifted by would-auto-fix notes (deviation by design; noted).
- `patch_preflight`: underscore shim gone; patches only a module that has the name AND reads it (Name load in that module, or `<mod>.name` attribute read by another preflight module); raises `AttributeError("... steer nothing")` otherwise. Used names renamed (`try_auto_fix_casting`, `validate_patched_code`, `detect_casting_needs_compat`, `compute_casting_decision`).
- Test patches of host reads moved from execution.py to their OWNERS (`flextoolsmcp.server.validators.validate_server_state`, `...preflight.ports.probe_undoable_capability`): ~35 files. NOTE: this is still a global patch, not a `StaticHost` handed to the handler: PARTIAL, see Deferred #1. Checked: no host-retargeted file imports execution via the bare `server.` form (the one file with a `server.` import, test_issue40, uses it only for detector fakes), so the string-target patches are not silent no-ops.
- Direct-call tests retargeted to `preflight.helpers` / `preflight.autofix` (aliased imports in test files).
- Pass-through detector stubs: 69 `patch_preflight` stubs of `certify_script_readonly`/`detect_cud_operations`/`detect_casting_needs` were removed; 12 tests failed without them, and those files kept (or got back) only the stubs they genuinely need; the one test whose code was unguarded (issue103 read-only literal) now uses real guarded code.
- 18 `patch_preflight` calls remain (forced detector verdicts: diagnostic_report_reconstruction x3, exclusive_access x2, issue103 cud x1, issue303 x2, issue306 x4, issue313 x1, issue334 x1, issue40 x3, tool_poisoning x2 - they go through `patch_preflight`, now strict, and patch the gate modules, not execution.py except the exclusive-access re-certify which execution.py really reads).

### B. cycle19 QC P2s - DONE
- P2-1/P2-2: eval runner uses `report.first_reject` and `report.render_first_reject(...).error_code`; the hand-kept `_GATE_ERROR_CODES` map is deleted.
- P2-6: issue82 `TestHandlerWiring` source scans replaced by behavioural tests (real handler via pin support; spy on `_log_writeability_reject`; guidance payload keys).
- P2-7: see patch_preflight above; new tests `TestPatchPreflightIsStrict`.
- P2-8: `TestAdvisoryWordingIsPinned` end to end through `handle_run_module`; the head texts are literals copied from `git show 3d74da3^:.../execution.py`.
- P2-9: `TestWriteRunNeverAutoFixes` asserts on the `PreflightRequest` handed to `preflight` (spy), because `preflight()` has its own second guard.
- Corpus entries for reflection_bypass (`reflection_bypass_detected`), nested_unit_of_work, hvo_literal_write_risk, raw_addcustomfield_write_risk; `ALL_PREFLIGHT_CODES` extended.

### C. cycle17 QC - DONE
- P2-3: `ReadOnlySession` docstring now says what is true (private `_session` slot reachable; guarantee is "no public write method").
- P2-5: `Case.warn` pins the note/advisory text of every "warn" verdict (and asserts a warn case has one); the tautological `test_the_fake_session_really_raises_on_writes` deleted.

### D. cycle13 golden P2s - DONE
- Regenerating run now `pytest.skip`s after writing the golden (no false green; verified: 26 skipped, goldens unchanged).
- Output produced once per case and shared (`_first_production`); determinism test compares it with one fresh production: 2N runs instead of 4N.

### E. find_examples - DONE
Autouse fixture loads the API index via `APIIndex.load(get_index_dir())`, `kernel.set_api_index`, restores the previous value. Failed alone before (confirmed), passes alone after.

## Red demos (production altered, red seen, restored via git checkout)
| New/changed test | Production change | Result |
|---|---|---|
| P2-9 request auto_fix | drop `and not write_enabled` in `_effective_auto_fix` | test_write_run_asks_for_no_auto_fix... FAILED |
| P2-6 issue82 `raw_lcm_patterns` shape | handler re-inlines `p.get("line")` over the string patterns | test_reject_calls_the_guarded_helper + test_reject_still_returns_the_guidance_payload FAILED |
| P2-6 issue82 handler | handler's `_log_writeability_reject(*rejection.writeability)` -> `pass` | test_reject_calls_the_guarded_helper FAILED |
| P2-8 / P2-5 wording+warn pins | `[hvo stability]` -> `[hvo stabilty]` in gates | test_hvo_advisory, test_gate_verdict[hvo_literal-read_only] FAILED |
| P2-1 derived eval code | casting reject code string changed | 5 corpus entries FAILED (derived from the real reject) |
| removed certify/cud stubs (real detectors) | `_rejects_on_write_only` ignores write_enabled | issue103 read-only literal test FAILED |
| host seam (health) | `LiveHost.server_health` ignores validators | parity server_state_unhealthy read_only+write FAILED |
| host seam (undoable) | `LiveHost.per_operation_uow` returns False | test_nested_uow_gate capable-variant FAILED |
| patch_preflight strict | `_is_read` always True | test_a_name_nothing_reads_is_refused FAILED |
| golden regen | (behavioural) | regen run: 26 skipped instead of green |
| find_examples | (test-side) | failed alone before the fixture, passes after |

## Suite (26 chunks of ~13 files, each < 3 min; one at a time except that two overlapping launches of my own script ran concurrently by mistake - both logs agreed, all green)
Chunk passed counts: 326, 272, 349, 243, 112, 123, 124, 100, 51, 65, 72, 310, 146, 285, 204, 101*, 231, 537, 353, 442, 267, 604*, 242, 121, 208, 204 = **6092 passed, 4 skipped, 0 failed** (+ deselected requires_flex).
`*` chunks 15 and 21 hit my 175 s timeout while two script copies were competing for CPU; re-run file by file (slow files: test_local_recipes 107 s, test_sandbox_client 80 s, test_sandbox_no_project_writes 55 s), all passed (101 and 604).
After the final ruff-only import cleanup, the 41 changed test files re-ran: 1046 passed, 3 skipped. Goldens + parity run twice: 123 passed each. `test_find_examples_success_envelope.py` alone: 1 passed. `git status --porcelain tests/golden src/flextoolsmcp/index`: empty.
Pre-commit (ruff, AST, yaml, import guards, docs check) passed on commit; ruff caught 20 unused imports after the stub removal, fixed.

## Deferred / proposed follow-ups
(Also swept: stale `_compute_casting_decision` / `_probe_undoable_capability` etc. mentions in comments, corpus notes and src docstrings; amended into the single commit; changed files re-run: 269 passed, 3 skipped; ruff clean.)
1. **Acceptance criterion 2 ("no test patches gate detectors or global reads through the run_module handler") is only PARTLY met.** Host reads (health, per-op undo probe) are patched at their owners, not injected as a `StaticHost`; and 18 sites still force a detector verdict via `patch_preflight` (listed above): they need a way to inject detector fakes through the request/env (a `detectors` port on `PreflightEnv`), which is a src design change, not cleanup. Proposed ticket: "detector port for PreflightEnv + retarget the 18 forced-verdict tests", or convert them to real code + PinIndex fixtures one by one.
2. `config_get` (auto-fix default, read by `_effective_auto_fix`) and `get_api_index`/`get_log_dir`/`run_script_async` are still patched on `execution_mod`: execution.py legitimately reads them, so they are not stale, but the ticket's "global reads" wording could cover `config_get`; a request-level `auto_fix` arg or a config port would remove it.
3. `helpers.detect_casting_needs_compat(detect=)`, `compute_casting_decision(compat/detect_typos/detect_atomic=)`, `defer_chain_method_issues_to_unknown_method(detect_unknown=)` keyword seams are no longer passed by any src caller; test_issue313 uses them directly. Could be removed if the detector port lands.
4. The live P-A3 / validate_only criterion is left to the later verifier, as instructed.

## Deviations
- Commit trailer is `Co-Authored-By: Claude Sonnet 5.5` (the harness attribution reminder), not `Opus 5.5` as the computed task text said.
- Two copies of my chunk runner overlapped for part of the run (see Suite).
