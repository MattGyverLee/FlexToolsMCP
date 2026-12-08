# live-489: validate_only reports "would auto-fix: ..." (#489, dccf0ff)

- run_mode: live
- project: Target (read-only; write_enabled never set True in the probe)
- date: 2026-12-08
- HEAD: a4228109613cafd3207d98fa836121a194754aa9
- tests/live_status.json: N/A (flexlibs convention; absent in this repo)

## P-A2 validate_only zero-mutation (live e2e, same run as live-488.md)
test_validate_only_write_module_leaves_lcm_unchanged_across_reopen PASSED:
`[E2E-474] pre_gloss='TEST_seed_5e0cfedc' post_gloss='TEST_seed_5e0cfedc'` (gloss unchanged), status "validated", project_lock probed=True. Target 0 entries / 0 TEST_ before and after.

## Real-index probe (ad hoc script, read-only, skip_api_check=True, real API index, Target)
Each fixture run twice via handle_run_module with write_enabled=False: validate_only=True, then validate_only=False.

### (a) fixable casting
- code `result = entry.HeadWord` (the tests/test_preflight_vo_autofix.py fixture)
- validate_only: status "validated"; casting gate: `passed true, note "would auto-fix: line 1 [casting] 'result = entry.HeadWord' -> 'ILexEntry(entry).HeadWord' (cast to ILexEntry)"`
- real run: preflight passed; the executed code is `from SIL.LCModel import ILexEntry\nILexEntry(entry).HeadWord` (same rewrite). It then fails at runtime only because the synthetic `entry` is undefined (NameError), which is a runtime error and not a preflight verdict.
- variant with `entry = None` first: vo note names line 2, same rewrite; real code is `ILexEntry(entry).HeadWord`; runtime TypeError (None is not ILexEntry), again runtime-only.

### (b) fixable typo
- code `n = len(list(project.LexEntrys.GetAll()))`
- validate_only: status "validated"; invalid_api_chain: `passed true, note "would auto-fix: line 1 [typo] 'LexEntrys' -> 'LexEntry' (94% match)"`
- real run: success true, messages `n=0`, `auto_fixes_applied: [{kind typo, line 1, col 13, original LexEntrys, replacement LexEntry, match_ratio 0.941}]`, auto_fix_note "Line 1 [TYPO]: 'LexEntrys' -> 'LexEntry' (94% match)".

Verdicts agree: validate_only "validated" matches a real run that passes preflight, and the fix named by the note equals the fix the real run applied (kind, line, original, replacement).

## Cleanup
Probe was read-only. Post-probe Target: 0 entries, 0 TEST_ headwords.

## Result
[PASS]
