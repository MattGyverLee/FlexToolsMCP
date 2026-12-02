# cycle2 T006a - Lane A re-scope (#2b envelope-single, #3 runner-module), as of cdf1c83

Delta c1c751f..9b0ecd2: ~60 commits, nearly all P2 import-chain fixes, retry-assistance hints, and envelope
stamping on non-execution handlers (#381-#403 catalog/api/admin/telemetry/session tools). #373 (3121c8c) landed
mcp 2.x structured output. No commit touched OpenProject/ui= in the runners; #159 and #144 predate the pre-sync scope.

## #2b envelope-single: SCOPE CHANGED (partly overtaken, core still REAL)
- Evidence: ~12 other handlers now stamp the tool-response envelope themselves (#382/#389/#391/#401/#402/#390...),
  so the "handlers return data/typed failure" migration is half-adopted per-handler, not centrally. call_tool still
  re-parses JSON text twice: json.loads @ src/flextoolsmcp/server.py:1197 (_session_note injection) and :1214
  (err_code logging), plus :934. => central single-stamp still not done.
- Anchors:
  - call_tool @ src/flextoolsmcp/server.py:1015 (file 1646 lines)
  - _finalize_run_module_response @ src/flextoolsmcp/server/handlers/execution.py:218 ; call sites :6148, :6545,
    :7036, :7044, :7058, :7082
  - error_response( real call sites in execution.py: 28 (30 grep hits minus 2 docstring/comment mentions at :1333, :1339):
    :2453 :3968 :4100 :4123 :4194 :4228 :4265 :4297 :4338 :4368 :4395 :4423 :4520 :4551 :4603 :4635 :4833 :4948
    :5112 :5135 :5156 :5191 :5257 :5302 :6300 :6368 :6453 (plus a dual-envelope hand-build near :6677)
  - json.loads of RESULT_JSON in execution.py: :6561-6570 (run_module), :7518-7527 (scan)
- Caveat: now must reconcile with the #373 structured-output path and the per-handler stamping already shipped.

## #3 runner-module: STILL REAL (one sub-item partly done)
- Runner template: `runner_script = '''` @ execution.py:5446 .. closing `'''` @ :6109 (~664 lines; was ~5297-5986,
  shifted +149/+123). `def run_module()` @ :5641, `_maybe_refresh_from_disk` @ :5624, RESULT_JSON print @ :6107,
  template .format() assembly @ :6117-6128.
- Scan template: `_build_scan_script` @ :7132; `body = '''` @ :7165; `def run_scan()` @ :7237;
  `_maybe_refresh_from_disk` (duplicate) @ :7222; RESULT_JSON print @ :7390; parse side :7518-7552.
- Project-open sites (all four runners):
  1. run_module template: ui= capability probe ~:5653-5700, #159 TypeError fallback :5706-5767, OpenProject @ :5760 (ui=) / :5767 (no ui=); undoable probe comments :4444-4452
  2. scan template: probe :7264-7282, OpenProject @ :7298 (ui=) / :7310 (fallback)
  3. filing worker: project.OpenProject @ src/flextoolsmcp/server/filing/worker_filing.py:403, uses filing_ui_kwargs @ :99 (own helper, per-operation mode, no undoable arg)
  4. parse worker: headless_ui_kwargs @ src/flextoolsmcp/server/parse/worker_real_backend.py:36; OpenProject @ :243 (ui=) / :255 (fallback) with a second inline `inspect.signature` probe at :234 duplicating the helper at :75
  => FOUR distinct open implementations (two already helper-ized but separately). No shared module yet; SCOPE UNCHANGED.
- Test files faking RESULT_JSON: 28 under tests/ (grep -l FLEXTOOLS_RESULT_JSON; pre-sync said ~26): test_curated_deprecations,
  test_diagnostic_report_transport, test_exclusive_access_gate, test_issue103/147/159/164/277/302/305/307/310/313/335/340/40/49/55/70/96/99,
  test_local_recipe_capture, test_nested_uow_gate, test_progress_notifications, test_sandbox_invalidation,
  test_shared_mode_write_gate, test_tool_poisoning_regression, test_write_ladder_extraction.
  run_script_async seam: imported @ execution.py:39/:42, called @ :6519, :6526 (run_module); scan runner uses it too (~:7115 doc).
- Note: #6524719/#0f57b78 (spawn_module_async env, sys.path propagation to run_module/worker children) touched subprocess_helpers;
  runner-module import path (child needs importable package on sys.path) benefits, but verify.

## Revised file lease list
Lane A write set:
- src/flextoolsmcp/server/handlers/execution.py (sole owner; hot-file, 7683 lines)
- src/flextoolsmcp/server.py (call_tool envelope stamp; :934, :1015, :1197, :1214)
- new: src/flextoolsmcp/runner/ (importable runner module; name TBD)
- src/flextoolsmcp/server/filing/worker_filing.py (open helper swap)
- src/flextoolsmcp/server/parse/worker_real_backend.py (open helper swap)
- src/flextoolsmcp/server/subprocess_helpers.py (if runner is launched as `-m`)
- new tests fake-runner adapter + the 28 test files above (migrate incrementally)
- tests touching #159: test_issue159_openproject_ui_kwarg.py must be rewritten (it asserts on template strings)
Contention flag: server/handlers/*.py other handlers were edited by the envelope fixes; check Lane B leases for response_utils.py.
