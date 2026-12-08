# Cycle 14: #487 (1b/3) shared preflight module - lex-programmer report

Commit: 747ad35 on main (rebased over 9d2a031/#492 and docs commits; pushed). Worktree and branch removed.
flextoolsmcp.__file__ under pytest: `...\.claude\worktrees\arch-1b-3-preflight-module\src\flextoolsmcp\__init__.py` (inside the worktree).

## Layout
`server/preflight/`: `ports.py` (SessionView Protocol + ReadOnlySession adapter; HostProbe with server_health / per_operation_uow / stateless_mode; LiveHost with late-bound overrides, StaticHost), `types.py` (PreflightRequest, PreflightEnv, GateOutcome with lazy cached check(), PreflightReport), `gates.py` (one evaluator per gate in `GATES`; write/read rule once in `_rejects_on_write_only` + `_casting_rejects`), `helpers.py` (pure helpers moved out of execution.py), `__init__.py` (`preflight(request, env)`; syntax failure is the only early stop).
execution.py: `_build_validate_only_checks` is now a thin wrapper (preflight -> `report.checks()`, `writeability()`); moved helpers are re-bound under the old names; the three detector-patched helpers (`_detect_casting_needs_compat`, `_compute_casting_decision`, `_defer_chain_...`) are wrappers passing execution's own detector names, so run_module's patch points are unchanged. kernel.py: `stateless=` kwarg on the two discovery-skip functions.

## checks[] order / tests updated
New order = run_module production order (nested_unit_of_work, unprotected_writes, raw_acf, hvo, casting move ahead of discovery...). Updated: `test_preflight_parity.py::test_today_vo_checks_order__updated_by_487`, `test_issue49_validate_only.py::test_all_green_script_all_gates_pass`. Positional `checks[0]` (test_issue49:247, syntax) still holds, unchanged.
VO test patch targets moved execution_mod -> `preflight.gates`/`helpers`: test_issue49 (detect_casting_needs x2 -> helpers; detect_undefined_variables, certify_script_readonly x2, detect_cud_operations -> gates; agreement env patches both), test_issue303 (certify_script_readonly).
`_build_validate_only_checks` dropped `code_tree`/`syntax_error`; call sites edited in 49, 142, 279, 303, 306 x2, 313.

## Goldens
None regenerated (no validate_only goldens exist; run_module goldens byte-identical). Env var never set.

## QC P2s
(a) Multi-gate pin: all 4 multi-gate tests pin `passed` for every gate (order-independent dict). Pre-change green on unchanged src: `4 passed, 64 deselected` (-k multi_gate); still green after. (b) Shared fixtures (_NL, _HEADER, modules, _FakeIndex) moved to `preflight_pin_support.py`; goldens import from there.

## Red demos (each restored)
Verdict table (hvo read-only warn->pass), gate order swap, syntax-stop expectation, every-gate-runs order, parity pin (casting=True) all failed as expected. "Changes nothing": a gate mutating the index, and one calling a session write, both failed `test_preflight_changes_nothing` / live-view test.

## Test counts (non-flex, foreground parts)
a-h 1281 (+1 skip); i[^s] 15; issue1* 358; issue2* 93; part aa 612; ab 409; ac 883; ad 933; ae 928; af 496 (+3 skip). Total 6008 passed, 0 failed (baseline 5929; new seam tests +74 and the rest). Post-ruff-fix and post-rebase targeted reruns green (537; 252).
Editor flag at test_preflight_module.py:423 is typing only (class `__setattr__` raises first; test passes); added `# type: ignore`.

## Deviations for QC
- Chunk a-h and issue[1-2] chunks overran 10 min / were auto-backgrounded (machine load; a-h wall clock was bogus after a suspend); reran in smaller parts. Part ac (parse tests) ran 8:52, ae 10:56 under load.
- Deferred to #488: ADR per-outcome run_module rejection `render(op_id, session_summary)`; `request.auto_fix` absent; `HostProbe.per_operation_uow` exists but no gate calls it.
- Hvo/acf read-only notes lost `[:5]` cap; getall note prefixes each issue's suggestion.
- No `alias_dual_path_modules` call in preflight modules (stateless; kernel/session are the stateful ones that use it).
- Pre-commit ruff caught 5 unused imports; fixed.
- Optional timing script not run.
