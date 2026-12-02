# Cycle-2 T001: validate_only vs run_module gate drift (as of cdf1c83)

Anchors: `_build_validate_only_checks @ execution.py:2605`, `handle_run_module @ execution.py:3986`,
`_handle_validate_only @ execution.py:3067`, `_compute_casting_decision @ execution.py:2544`
(all `as of cdf1c83`; file = src/flextoolsmcp/server/handlers/execution.py). VO = validate_only, RM = run_module.
Enumerated from scratch by reading RM top to bottom, then VO.

## Table A: RM gates (production order) vs VO

| Gate | Detector | RM anchor | VO anchor | write_enabled | Severity | Verdict |
|---|---|---|---|---|---|---|
| project_name_required / resolve | (inline) | `handle_run_module @ :4100/:4123` | n/a | no | reject | by-design (argument validation; VO still gets project_name) |
| syntax_error | ast.parse | `@ :4194` | Gate 1 `@ :2638` | no | reject | parity (VO reports as check, stops AST gates) |
| server_state | validate_server_state | `@ :4215` | Gate 2 `@ :2654` | no | reject | parity |
| partial_module_structure | detect_partial_module_structure | `@ :4251` | Gate 3 `@ :2662` | no | reject; main-wrapped snippet = warn | parity (shared rejection builder) |
| top_level_main_invocation | detect_top_level_main_invocation | `@ :4287` | Gate 3a `@ :2697` | write=reject, read=warn | both | parity |
| unknown_import | detect_unknown_flexicon_imports | `@ :4318` | Gate 3a2 `@ :2717` | no | reject | parity |
| deprecated_member | detect_deprecated_members | `@ :4358` | Gate 3b `@ :2729` | no | reject | parity |
| atomic_property_iteration | detect_atomic_property_iteration | `@ :4386` | Gate 3b2 `@ :2745` | no | reject | parity |
| reflection_bypass | detect_reflection_bypass | `@ :4408` (reject `@ :4414`) | Gate 3c `@ :2760` | write=reject, read=warn | both | parity |
| nested_unit_of_work | detect_nested_unit_of_work | `@ :4464` (`if write_enabled` `@ :4463`) | MISSING | write only | reject | DRIFT (false pass) |
| unprotected_writes | detect_cud_operations + certify_script_readonly | `@ :4532-4536` | Gate 4 `@ :2789` | unconditional | reject | parity |
| raw_addcustomfield_write_risk | detect_raw_addcustomfield_risk | `@ :4593/:4594` | MISSING | write=reject, read=warn (`@ :5390`) | both | DRIFT (false pass on write) |
| hvo_literal_write_risk | detect_hvo_literal_args | `@ :4592/:4626` | MISSING | write=reject, read=warn (`@ :5377`) | both | DRIFT (false pass on write) |
| casting | `_compute_casting_decision` | `@ :4673` | Gate 5 `@ :2803` (call `@ :2812`) | read downgrades warning-tier | reject/warn | parity (shared pipeline) |
| api_discovery_required | session discovered_apis | `@ :4908` | Gates 6+7 `@ :2840` | write=reject; read defers to auto-discovery | reject | parity-by-report (VO is report-only, no session mutation; RM also inlines docs and records inline discovery) |
| undiscovered_entity | detect_undiscovered_entities | `@ :4979` | `@ :2877` | read auto-discovers (#47) | reject | by-design divergence: VO flags failed where RM read-only may auto-grant (see note) |
| undefined_variables | detect_undefined_variables | `@ :5126` | Gate 8 `@ :2887` | no | reject | parity |
| missing_imports | detect_missing_operations_imports | `@ :5147` | Gate 9 `@ :2898` | no | reject | parity |
| wrong_library_imports | detect_wrong_library_imports | `@ :5169` | Gate 10 `@ :2909` | no | reject | parity |
| invalid_api_chain | detect_invalid_project_chains (+defer wrapper) | `@ :5208` (wrapper `@ :5246`) | Gate 11 `@ :2920` | no | reject | parity (RM adds read-only auto_fix retry, by design) |
| unknown_method | detect_unknown_operations_methods | `@ :5274` | Gate 12 `@ :2933` | no | reject | parity |
| getall_unsafe_idiom | detect_getall_unsafe_idiom | `@ :5319` (warning `@ :5368`) | MISSING | no; silent in flexicon mode | warn only | DRIFT (advisory omitted; low severity) |

Note on undiscovered_entity: the undiscovered-entity row is a read-only-run divergence I did not diff line by line
(RM read-only path at `@ :4983` auto-discovers; VO at `@ :2877` reports failure). Flag for T-impl to confirm.

## Table B: post-preflight RM behaviour with no VO check (reverse direction)

| Item | RM anchor | VO equivalent | Verdict |
|---|---|---|---|
| exclusive-access gate (requires_exclusive_access) | `@ :6169-6306` | `_exclusive_access_report @ :3045` -> project_lock.exclusive_access | by-design (report, not act) |
| project lock / access probe | `@ :6201` | `_handle_validate_only @ :3115-3170` | by-design (read-only probe) |
| confirmation_required, subprocess, peer-schema guard | `@ :6310+` | none | by-design (execution) |
| casting auto-fix, typo auto-fix (read-only) | `@ :4750`, `@ :5212` | none | by-design (mutation of code) |
| runtime error classifiers | `@ :6715+` | none | by-design (post-run) |

No gate exists in VO that RM lacks. VO has no extra rejects.

## Coupling and counts
- `# --- Gate N ---` labels live only in VO (`@ :2638-2933`); docstring `@ :2619-2627` says they are positional names shared with
  tests/evals/preflight_runner.py. RM has no such labels.
- `tests/evals/preflight_runner.py` (comments "Gate 0..12", lines ~290-490) is a THIRD mirror: it imports
  `_compute_casting_decision` and already runs `detect_getall_unsafe_idiom` (advisory, lines 485-492). It does NOT mirror
  reflection_bypass, nested_unit_of_work, hvo_literal, or addcustomfield. So shared-gate work touches this runner too.
- Other `_build_validate_only_checks` callers (tests): test_issue49_validate_only, test_issue142, test_issue279, test_issue303,
  test_issue306_unknown_method, test_issue306_chain_followups, test_issue313.
- `certify_script_readonly` per call. RM happy path: 1 (`@ :4533`); extra +1 on partial-module reject (`@ :4254`),
  +1 per auto-fix validation (`@ :3717`, read-only), +1 on write runs for the exclusive re-cert (`@ :6180`, final code).
  VO: 1 (Gate 4 `@ :2791`) +1 on partial reject (`@ :2669`) +1 on write runs in `_exclusive_access_report @ :3059`.
  Result: both compute it 1x on the plain path, up to 3x on write runs; not shared via a cache.

## Verdicts
(a) 1a is still real. Exact drift set: nested_unit_of_work (write-only reject), hvo_literal_write_risk (write reject, read warn),
raw_addcustomfield_write_risk (write reject, read warn), getall_unsafe_idiom (advisory). Same four as cycle 1; no fifth found.
Read-only RM passes all but the two warn-tier ones silently, so VO false-passes only on write_enabled=True for the three hard blocks.
(b) No delta PR fixed or added any of the four to VO. #380 (b3880f2) did touch the VO path: `_handle_validate_only @ :3094-3112`
passes `provenance_assessment`, and Gates 6+7 `@ :2858-2872` emit `existing_source_revocation` (S-P1-3) -- VO already mirrors that
change, so it is not new drift. No other PR in the 92-commit delta (ImportError chaining #407-#456, #373, #396, #399/#400/#422)
adds a gate.
(c) Yes. `_compute_casting_decision @ :2544` is still the shared pipeline used by RM `@ :4673`, VO `@ :2812`, and
preflight_runner.py `@ :409`. It remains the precedent for 1b. Caveat: it shares only one gate's inputs; a general shared
gate-runner must handle the write_enabled/read-only severity split (and RM's reject-vs-warn consumers), which this
precedent does not.
