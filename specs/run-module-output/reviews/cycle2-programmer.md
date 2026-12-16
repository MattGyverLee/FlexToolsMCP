# Cycle 2 programmer report (run_module output follow-up)

Nothing committed, staged or stashed. Full diff (new files included): `specs/run-module-output/reviews/cycle2.diff`.
Outputs: `D:/tmp/rmo2/before.txt`, `before302.txt` (before), `final.txt` (after).

## Before and after, per item

Before (new tests, current code): `11 failed, 9 passed` in test_run_module_output.py (-k Cycle2) and `9 failed, 20 passed` in test_issue302 (new/updated tests). After: all pass.

1. JSON refs: before, `report.Info('x', {'a':1})` gave a repr string (2 tests failed). Now `_ro_report_ref` returns a JSON round-trip copy (dumped with indent=2, the final dump's encoder); mutation after the call does not leak; unserializable (also nested) becomes repr.
2. Messages: before, a non-str message or ref repr was cut at 2000 (2 failed). `_ro_safe_repr` now has no default limit; explicit limits stay only in `_ro_plain` (200) and the server's `_deep_part_as_text`.
3. Closed stdout: before, `sys.stdout.close()` and the TextIOWrapper-then-restore script lost the status line and result (5 failed). Now `_ro_init_private_stdout()` dups fd 1 (binary mode on Windows) and is called only in the runner's `__main__` block. `_ro_emit` flushes `sys.stdout` and `sys.__stdout__`, then `os.write`s to the dup; any failure falls back to the old path. A test proves import never calls `os.dup`; another forces `os.dup = None` and the fallback works.
4. Early normalise: one call right after `warnings`/`code` are set; the two late calls removed, the one in the generic except kept. The deep-ref tests PASSED before only because item 1's bug turned every non-scalar ref into a repr; they became live after item 1. Removing the early call makes all 3 fail (ablation run, `ablate.txt`). The lone-surrogate error test failed before: `Failed to save patterns: 'utf-8' codec can't encode character '\ud800'` (the file was opened for write first, so it was left truncated); now valid JSON.
5. #302: `classify_teardown_failure(..., script_started=True)`; `_script_started` passed from run_module. Write runs: not started = False; dispose = True; save, pre_close, unknown = None. The False wording says the script did not start, so nothing was written (message and next step). Updated test_issue302 pins; added script_started tests. The scan runner keeps the default (read-only).
6. Duplicate step: `apply_write_status` is skipped for `TeardownError` (its `writes_committed` is already set by setdefault and its steps start with the commit step). Test: one re-run step, none starting "MAY have been saved". It failed before.
7. Production env: `_child_env` now uses `child_process_env()` plus the fake package first on PYTHONPATH. Tests check the env is UTF-8 mode and the child imports flextoolsmcp from this checkout. Finding: cycle 1's "?" was NOT the message. Under production and plain env alike, the message reaches the server as `bad \ud800 text` in the JSON result and becomes U+FFFD (with the normalising warning); "?" appears only in the console echo `[INFO] bad ? text`. Test pins both. Not a failure before; no change needed.

## After (final batch)

Everything in the brief plus test_structured_output, test_envelope_sweep, test_preflight_{goldens,parity,module}, test_issue334, test_diagnostic_report_transport, test_issue80, all test_execution_*import_chaining, teardown_recovery import chaining, and the live file (deselected):

    848 passed, 1 skipped, 5 deselected in 87.94s   exit=0

`flextoolsmcp.__file__` resolves to the worktree (parent and child; a test checks the child).

## Docs

TOOL-CONTRACT: #302 row and the writes_committed rules and table rewritten for item 5 (autosave "can" save mid-run, not claimed observed); a success with `teardown_warning` carries `writes_committed`; a read-only TeardownError carries null; TeardownError exception to "step in front"; adapter backstop kept in "MCP result flags", the repeat in "Response normalising" replaced by a pointer. CHANGELOG: follow-up paragraph. No "closes #496".

## Live file

`tests/test_run_module_output_live.py` (requires_flex; imports `seeded_entry`, `residue_sweep`, `run_with_contention_retry`, `_find_marker`). Tests a-e as specified, each with `timeout_seconds=600`, gloss read back by GUID in a separate run. Test e uses an `autosave_gate` fixture listed before `seeded_entry`, so it skips before anything is seeded unless the project name starts with `CP4-Scratch-`; asserts `writes_committed is None` and prints `AUTOSAVE_PERSISTED=`. Collects (5 tests). Preflight: each script builder passed through `handle_run_module` with a stubbed runner (skip flags as the live runner sets them): 5 passed. Not run live. Unverified live: `project.SaveChanges()` exists (script d), `os._exit` outcome shape (test e).

## Files changed

`runner_output.py` (new), `execution.py` (init call, script_started, early normalise, TeardownError skip; launch block, run_script_async and TimeoutExpired untouched), `teardown_recovery.py`, `tests/test_run_module_output.py`, `tests/test_issue302_teardown_abandoned_mutex.py`, `tests/test_run_module_output_live.py` (new), `docs/TOOL-CONTRACT.md`, `CHANGELOG.md`.

## Not done / departures

- The scan runner's own final print is untouched; it does not use the private fd.
- The round-trip check in `_ro_report_ref` uses indent=2 so a ref that passes also dumps in the final result; a ref at the recursion edge falls back to repr.
- `runner_output.py` already contained a literal U+FFFD (from cycle 1); left as is.
