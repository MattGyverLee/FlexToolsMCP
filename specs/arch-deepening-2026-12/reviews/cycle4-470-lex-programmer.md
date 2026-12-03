# cycle4 #470 lex-programmer report

Status: DONE. Commit 775ecbc (pushed to origin/main, rebased once over a concurrent push). closes #470.

## Harness (tests/test_preflight_parity.py)
- Seam: handle_run_module. Each Row runs write_enabled False/True, each as validate_only=True and as a real run; run_script_async faked in execution_mod namespace; session_state sets reset before every run.
- Normalisation: VO checks[] passed False=reject, passed True + note/advisory=warn, else pass. Real run: error_code == row gate code = reject (a different error_code fails the test: one gate per fixture); Row.real_warning_tag found in the response = warn.
- Add a row: append Row(id, code, gate, {False: verdict, True: verdict}, real_error_code=?, real_warning_tag=?) to ROWS.
- Seeds: clean_module, wrong_library_imports, top_level_main_invocation (read-only warn / write reject, matches #279), nested_unit_of_work (read-only pass / write reject).

## Red (fix removed, execution.py reset to HEAD)
2 failed, 6 passed: nested_unit_of_work-read_only and -write both
"AssertionError: validate-only reported no 'nested_unit_of_work' gate: [... unknown_method ...]".
(Write run: real run rejected, VO was a false pass.)

## Green
Gate 13 added after Gate 12 (write-only hard reject via detect_nested_unit_of_work). Parity file 8 passed. Named VO callers (issue49, 142, 279, 303, 306 x2, 313) + parity: 145 passed.
test_issue49 gate-order list and len==17 assertion updated to include nested_unit_of_work / 18 (expected consequence of an appended gate).

## Mock suite
Full run (before the issue49 count edit): 2 failed (those two issue49 count tests, then fixed), 5707 passed, 3 skipped. Not re-run in full after the edit; targeted re-run green.

## Index guard
`git status --porcelain src/flextoolsmcp/index` clean after every pytest run and after commit/push.
Untracked reports of other lanes left alone.
