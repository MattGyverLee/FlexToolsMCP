# Cycle 2 live verification (run_module output follow-up)

Copy: CP4-Scratch-rmo-12152117 (from Sena 3). flextoolsmcp.__file__ = worktree src (parent and child process confirmed).
Env: PYTHONPATH=<worktree>/src, FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=CP4-Scratch-rmo-12152117, FLEXLIBS_REQUIRE_LIVE=1.
Interpreter: D:/Github/_Projects/_LEX/FlexToolsMCP/.venv/Scripts/python. Programmer report: no unfinished items.

## Check 1: PASS  (pytest -v -s -m requires_flex tests/test_run_module_output_live.py; exit 0, 5 passed, 0 skipped, run twice)
Second run used a throwaway pytest plugin (D:/tmp/rmof/spyd/spy.py, no repo edit) that printed each response.
| test | success | writes_committed | next_steps[0] | disk gloss (separate run, by GUID) |
|---|---|---|---|---|
| a non-JSON refs | True (status ok) | None (absent on success) | none | cp2-7c72e263e1 = written |
| b write then raise | False | True | "The changes made before the failure WERE saved... Do NOT re-run this script unchanged..." | cp2-6acc143f51 = written |
| c sys.exit(0) | True | None | none | cp2-dcd26f3370 = written |
| d SaveChanges then raise | False | True | same WERE saved text | cp2-bd4af1cca1 = written |
| e os._exit(3) after sleep | False ("No result marker found") | None | "Changes made before the failure MAY have been saved..." | cp2-67e40bc7a0 = written |
Expected = asserted by the tests; observed matches. project.SaveChanges() exists (d passed). Entry count 1462 before/after each test.

## Check 2: PASS (information)
AUTOSAVE_PERSISTED=True in both runs. The write survived os._exit(3) after a 20 s sleep with no CloseProject, so liblcm saved mid-run. The response correctly said null / "MAY have been saved". I did not repeat with a longer sleep (not needed: True). Caveat: 20 s sleep only; shorter windows untested.

## Check 3: PASS
pytest -v -m requires_flex tests/test_issue92_write_path_e2e.py: 4 passed in 213 s, exit 0, no skips.

## Check 4: information only
- Writing-system setting (WritingSystems.SetFontSize en 12 -> 13; read back 13.0): lcm_undoable_action_count = 0. The run raised effect_check verdict "no_observable_effect" although the setting changed: the WS store is not on the LCM undo stack. Possible false-positive advisory (not part of this change).
- Existing custom field (sense "Parsing Note", LexiconSetFieldText; read back 'cp2-undo-probe'): lcm_undoable_action_count = 3, no effect_check.
Both runs success=True, writes_committed absent. First cf attempt was rejected by preflight (casting) and fixed with an ILexEntry cast; no write happened.

## Check 5: PASS (with one explained null)
repro.py + srv.py read: srv.py inserts the worktree src/ first on sys.path, and the child gets PYTHONPATH with the fake flexicon plus child_process_env(); runner imports the worktree. Rerun: exit 0, output D:/tmp/rmof/after2.txt. closes=1 on every row (as before).
Compared with repro-before.md:
- 1 obj ref, 2a atexit, 2b/2c marker in message: error JSONDecodeError -> ok, structured (ref is the repr for the object).
- 3 hugeint: internal_error -> ok, result_data int as text.
- 4 deep 98/240/900 and deep refs: bare MCPError -> ok, warning "nesting deeper than 64 levels rendered as JSON text".
- NaN/Inf: text/structured mismatch -> ok, both null, warning. Lone surrogate: client timeout -> ok, U+FFFD, warning.
- sys.exit(0): NoResultMarker -> ok. Result then Info / twice: last Result wins (was raw string).
- raise after write / unserializable Result: still status error, closes=1, now carries writes_committed = null (before: absent) but NO next_steps shown in my row output. Reason: the fake flexicon has no HeadlessLcmUI injection and no real undo count, so a clean close is "unknown" by design (_ro_clean_close_status). Live (checks 1b, 1d) gives True. So the fake harness does not show True; the live tests do.
- Surrogate in message: kept as ok with U+FFFD (before: error).

## Clean-up: PASS
make_disposable.py --delete CP4-Scratch-rmo-12152117 -> "Deleted", exit 0; folder under C:\ProgramData\SIL\FieldWorks\Projects confirmed gone.
Sena 3.fwdata before and after: 56116281 bytes, 2026-12-08 11:14:42.7016623 -0600 (identical). git status unchanged (no source edits; only scratch files in D:/tmp/rmof).

## Commands
make_disposable.py --from "Sena 3" --as CP4-Scratch-rmo-12152117
python -m pytest -v -s -m requires_flex tests/test_run_module_output_live.py   (x2, 2nd with -p spy)
python -m pytest -v -rs -m requires_flex tests/test_issue92_write_path_e2e.py
python D:/tmp/rmof/undo.py discover | run cf.py | run ws.py
python D:/tmp/rmof/repro.py
make_disposable.py --delete CP4-Scratch-rmo-12152117
