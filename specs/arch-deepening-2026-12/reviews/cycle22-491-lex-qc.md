# QC #491 contract step, criterion 2
The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

# QC Report: #491 (1b/7 contract cleanup), cycle 22

**Score: 82/100. Verdict: CONDITIONAL.**
**Criterion 2: NOT MET as written.** It is met for every detector and the host, but two unreported global-read patches remain on the handler module.
Live evidence and the full suite were not judged here. This review is a static read of the worktree.

## Pattern-audit and live gates
- Pattern audit: N/A here. This is a refactor and the work is #491 itself.
- Live-LCM evidence: this change touches `execution.py`, which is the write path. The report is mock-only, so the gate stays open until the live P-A3 and validate_only artifact exists. It is verified separately and I am not judging it.

## P0
None.

## P1
- **P1-1: unreported global-read patches on `execution_mod`.** `tests/test_exclusive_access_gate.py:427-428` patches `_read_active_writing_systems` and `_peer_schema_guard_available`.
  - The first reads `.fwdata`. The second probes flexicon capabilities (`execution.py:2339`, `:2382`, called from `_plan_conditional_for` at `:2402`).
  - Both are global reads that decide a gate outcome, the conditional exclusive-access plan.
  - The cycle-21 report's "Still patched" list omits them, so the claim "criterion 2 met" is overstated.
  - Fix: route them through `HostProbe` or an injectable seam like `_host_factory`. Alternatively, record an ADR carve-out saying exclusive-access snapshot reads are write-ladder plumbing, and list them.

## P2
- **P2-1: the exclusive-access gate chain is outside `preflight/`.**
  - `exclusive_access.detect_exclusive_only_operations` runs at `execution.py:2426` and `:4152`.
  - It is a second gate-like chain in the handler. This is likely deliberately the write ladder, but the ADR or issue should say so for criterion 1.
- **P2-2: tool_poisoning t4 now guards the poisoned body** (`tests/test_tool_poisoning_regression.py:751`). The bare poisoned recipe is no longer asserted anywhere.
  - Fix: add one assertion that the bare body is refused (`unprotected_writes`, `spawned == []`).
- **P2-3: issue303 raw-LCM row is asserted by membership** (`tests/test_issue303_module_structure_pingpong.py:289`). This is acceptable, but the real certifier's full list is no longer pinned.
- **P2-4: issue313 patches `helpers.detect_casting_needs_compat`** (`tests/test_issue313_atomic_iteration.py:147`) to reach a branch the report calls unreachable.
  - Either delete the dead defense-in-depth branch or keep it as a labelled unit test.
- **P2-5: the exclusive-cert reuse relies on an implicit invariant.** Auto-fix runs only when `not write_enabled` (`preflight/__init__.py:149`), and exclusivity is only evaluated when `write_enabled`. Add an assert or comment tying the two.

## Rulings

**A. Per-name classification on `execution_mod`**
- `get_api_index`: PLUMBING. It injects the index value, which the ADR keeps as a pass-through.
- `get_log_dir`: PLUMBING. It is only a log destination.
- `run_script_async`: PLUMBING. It fakes the subprocess boundary, which is post-gate.
- `get_project_write_lock`: PLUMBING. It is a write-ladder lock.
- `perform_pre_write_backup`: PLUMBING. It stubs the backup side effect.
- `_next_op_id`: PLUMBING. It makes the id deterministic.
- `session_state` (a fresh `SessionState()` injected): PLUMBING. It is an injected instance.
- `project_discovery.find_lock_file` and `resolve_or_explain`, and `project_access.probe_project_access`: PLUMBING with a caveat. They feed the write ladder and project resolution, not preflight gates. They are filesystem reads, though, so the same objection as P1-1 could apply. Rule consistently with P1-1.
- `setattr(execution_mod, "preflight", spy)` in `test_preflight_contract_cleanup.py`: PLUMBING, provided the spy delegates to the real entry point and only observes the request. I did not trace the spy body.
- Unreported by the programmer:
  - `_read_active_writing_systems` and `_peer_schema_guard_available`: GLOBAL READ. This violates criterion 2 (P1-1).
  - `_release_own_worker_or_refuse` (`test_exclusive_access_gate.py:207`): PLUMBING. It is worker and lock control flow.
  - `_available_projects_payload` (`test_preflight_goldens.py:147`): PLUMBING. It is response-payload content.
  - `test_issue163_casting_injection_retired.py`: not a patch, only `hasattr` checks.
- Fakes on the owning modules (`autofix`, `gates`, `helpers`) in direct `preflight()` unit tests are within the ticket. The ticket says "through the run_module handler", and these tests bypass the handler. The ADR line 41 seam is request plus `HostProbe`. They are still better replaced with real inputs where reachable (see P2-4).

**B. Weakened regressions**
- tool_poisoning t4: still guarded, and `spawned == []` plus `confirmation_required` are still asserted. The exact bare-body case lost coverage (P2-2).
- issue303: the real certifier now drives the test, which is stronger. Membership is slightly weaker than the old list assertion (P2-3).
- issue313: ordering and iterated-atomic behaviour are guarded by real-detector tests. The leftover compat patch covers only the dead branch (P2-4).
- issue306: detector spies became `auto_fixes_applied` response assertions, which is stronger and behavioural. The programmer's red demo showed 3 failures when the typo fixer was made inert.

**C. Write path**
- Reuse of `report.cert` is correct. Auto-fix only rewrites code on read-only runs, so on write runs `report.code` equals the original code.
- `run_module` reassigns `code`, `code_tree` and `cert` together from the report (`execution.py:3240-3243`), so `cert` describes the code that runs.
- When the unprotected_writes gate does not run (syntax failure), `cert` is `None`. The handler uses `cert or {}` and no matches follow because `code_tree` is `None`, so it is safe.
- The fragile spot is the implicit invariant in P2-5.

**D. Criterion 1**
- `validators.py` holds detector library functions that the gates call. It is not a second chain.
- The `preflight_runner.py` gate-to-code map is gone. It now uses `report.render_first_reject(...).error_code` (`tests/evals/preflight_runner.py:259`).
- `execution.py` has no preflight gate logic left. The post-run error classifiers at `execution.py:4686-4815` are not preflight gates.
- The only leftover is the exclusive-access chain (P2-1). Criterion 1 is met for preflight.

**E. #489 P2-1 to P2-4**
- P2-1: folded in correctly. `PreflightReport.checks()` adds the note only when the entry passed, and a red demo confirms it.
- P2-2: folded in correctly. The merge and combined casting-plus-typo tests exist, with the fix engine faked because real fixes cannot produce those states.
- P2-3: folded in correctly. The write-run `error_code` is pinned to VO's first failing gate, with a red demo.
- P2-4: folded in correctly. `docs/TOOL-CONTRACT.md` and `USAGE.md` are updated.

**Recommendation:** FIX ISSUES. Resolve P1-1 by seam or by a written carve-out, then re-run QC. #491 stays open until then.
