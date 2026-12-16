# run-module-output: as built

**Status:** Retired 2026-12-16. Merged to main as `144c844` (PR #504, 2026-12-15, "never report a saved write as a plain failure"). Follow-up to #498; closed #496. No spec, plan or tasks.md: this was an issue-driven crew cycle (3 cycles; lex-qc and lex-lead approved).
**Full docs:** [specs/_archive/run-module-output/](../_archive/run-module-output/) ([reproductions](../_archive/run-module-output/evidence/repro-before.md), [live evidence](../_archive/run-module-output/evidence/live-run-module-output.md), reviews). Not read by default.
**Pinned here:** none (only a docstring citation in `tests/test_run_module_output.py`).
**User docs:** `docs/TOOL-CONTRACT.md`, "`writes_committed` on every failed write run" and "`TeardownError` on `run_module`".

## The problem
`flextools_run_module` could save a write and then report a plain error, or lose the response, because its output could not be serialized or parsed. A caller told "error" may run the write again and duplicate data. Triggers included a non-JSON `ref`, output printed after the result, a marker inside a message, very deep nesting, `sys.exit(0)`, and an exception after the write.

## What shipped
- A completed run stays a success when only its output is awkward. Odd refs become their `repr`; NaN/Infinity become null; lone surrogates are replaced; nesting deeper than 64 levels becomes JSON text.
- Every failed write run that may have launched says whether changes were saved (`writes_committed`), with a matching first entry in `next_steps`.
- `sys.exit(0)` is a success. The last `report.Result` wins, whatever is printed after it.
- If the server fails while processing a result, the response keeps the runner's messages, result data and other output.
- A script that closes or replaces `sys.stdout` no longer loses its result.

## Public contracts (checked against main `05628fe`)
- `writes_committed` on failures of write-enabled runs: `true` = saved; `null` = may have been saved; `false` = the script never started. A plain success and a read-only failure do not carry it. Exceptions: a read-only `TeardownError` carries null, and a success with `teardown_warning` carries the #302 value.
- `project_busy` never carries it, not even as null: nothing was launched (added later by #499, in `apply_write_status`).
- Runner stdout protocol, each marker at the start of a line: `===FLEXTOOLS_USER_RESULT===`, `===FLEXTOOLS_COMMIT_STATUS=== true|false|null`, `===FLEXTOOLS_RESULT_JSON===`.

## Where it lives
- `server/handlers/runner_output.py`, stdlib only. Everything above `_ro_load_source` is embedded in the generated runner; everything below it is server-side parsing, `apply_write_status`, `normalise_payload` and `salvage_execution_result`.
- `server/handlers/execution.py`: the runner template, and `_runner_may_have_launched`, set just before the launch.
- `server/handlers/teardown_recovery.py`: the #302 classification. A failed save or a failure before the close is now null, not false.
- `server.py`: backstop. A result that cannot be serialized is sent as text with `is_error=True`.

## Key decisions
- **Claim `true` only with proof:** clean close, `HeadlessLcmUI` injected, and `UndoableActionCount` above 0. The count is read after `RefreshFromDisk`, which can revert unsaved work. A count of 0 is null, because LCM does not count some writes (writing systems, custom-field definitions).
- **`false` only when the script never started.** liblcm can autosave mid-run. Seen live: a write survived `os._exit` about 20 s later with no `CloseProject`.
- **Do not trust a lone `false` line.** A script can print one, so the server also requires exactly one status line and a valid result block.
- **The commit line is printed right after `CloseProject()`**, before cleanup, so it survives a later crash.
- **Protocol lines use a private copy of stdout**, made only in the runner's `__main__` block. The server imports the same module, and its stdout is the MCP channel.

## Gotchas and limits
- A timeout discards the runner's stdout, so its status is always null.
- The fake-flexicon tests cannot produce `true`; only the live tests do.
- A script that prints a fake `false` line and a fake result block, then hard-exits, still reads as `false`. Accepted.

## Evidence
- Tests: `tests/test_run_module_output.py`; live: `tests/test_run_module_output_live.py` (`requires_flex`).
- Live on disposable Sena 3 copies: 7/7 endings and 4/4 #92 write-path tests. Repeated with the same results on pyflexicon 4.13.1 before the merge (that log was not kept).
- **Not tested live:** a save conflict while FLEx has the project open, and a script that never starts.

## Follow-ups
- Open: #503 (scan runner still uses a plain final print), #517 (last fallback response omits the write status; dead `TimeoutExpired` block).
- Fixed since: #501 (`report.Result` rejected on write runs), #502 (`effect_check` called a writing-system change a no-op).
- No issue yet: the live save-conflict test. #515 plans a check with a real FieldWorks window and could cover it.
