# Cycle 1 programmer report: run_module output follow-up (#498)

Nothing committed or pushed. Full outputs: `D:/tmp/rmo/before.txt` (before), `D:/tmp/rmo/final.txt` (after).

## Tests

BEFORE (first 52 tests of `tests/test_run_module_output.py`, src unedited except the new, still unused `runner_output.py`): 38 failed, 14 passed. Representative lines:

    test_1_non_json_ref ...: AssertionError: Failed to parse result JSON: Expecting value
    test_2a_output_after_the_result: Failed to parse result JSON: Extra data: line 18 column 1
    test_2b / test_2c (marker in a message): Failed to parse result JSON: Expecting value
    test_3b_huge_integer_in_fake_user_result_payload:
        ValueError: Exceeds the limit (4300 digits) ... -> UnboundLocalError: code_size_bytes (execution.py:5021)
    test_4_deeply_nested_user_result[98|240]: no normalising warning (payload sent as is)
    test_nan_and_infinity...: text contains "a": NaN, "b": Infinity
    test_lone_surrogate_in_a_fake_user_result_payload: UnicodeEncodeError: '\ud800' ... surrogates not allowed
    test_sys_exit_*: No result marker found in output (NoResultMarker)
    test_script_raising_after_writing / sys_exit(3) / timeout: KeyError 'writes_committed'
    test_server_post_processing_exception...: failure payload without writes_committed
    TestCommitStatusLine (10 tests): no status line

Not reproduced (passed before): lone surrogate in a `report.Info` message through the real runner (the runner's stdout `errors="replace"` already turns it into `?`); the #302 TeardownError values and steps; the control write; "no success payload carries error_code". Finding 3 via real `report.Result(10**5000)`: the runner itself refuses (dumps hits the 4300-digit limit), a failure without `writes_committed`; the `UnboundLocalError` reproduces only through a fake USER_RESULT payload (3b). Caveat: DepthCap, parser-unit and `runner_output` tests passed "before" only because `runner_output.py` already existed; they are not reproductions. Finding 4's "before" failure was my new `warnings` assertion, not the SDK error; the SDK failure is in repro-before.md.

AFTER (final run, everything in the brief plus `test_diagnostic_report_transport`, `test_issue80_graceful_redirect`, `test_preflight_goldens`, scan/project-discovery/progress users of `run_scan_module`):

    658 passed in 1342.67s (0:22:22)   exit=0

## Files changed

- NEW `src/flextoolsmcp/server/handlers/runner_output.py`: embedded runner part (safe repr/ref, `_ro_emit` via `sys.__stdout__`, status line, `_ro_dump_result` with 5 fallbacks, size-cap helper) then server part (parsers, `apply_write_status`, `normalise_payload`).
- `execution.py`: import ~62-74; init ~3071; SimpleReporter ~3466-3566; run_module state/SystemExit/finally/`__main__` ~3598-4090; template ~4113-4123; timeout branch ~4542-4554; parsing ~4559-4587; failure branch ~5030-5045; success return ~5045; generic except ~5084-5105; scan parsing ~5528-5550. Launch block untouched (`git diff -U0` hunks all outside it; the status parse sits below the timeout branch).
- `server.py`: `_wire_safe` backstop in `make_call_tool_handler` (docstring updated).
- `response_models.py`: `RunModuleSuccess.status` no longer admits "error" (users checked: tool_output_validation, test_response_contract, test_tool_output_model_validation, test_diagnostic_report_transport, test_issue80; none needed it).
- `docs/TOOL-CONTRACT.md`, `CHANGELOG.md`; new `tests/test_run_module_output.py`.

## Depth cap

`MAX_PAYLOAD_DEPTH = 64`. Probe (`CallToolResult.model_dump(by_alias, mode="json", exclude_none)`, as `mcp/server/runner.py` does) fails with `ValueError: Maximum serialization depth exceeded` at 98 nested levels under `result_data` (about 100 including the result root). 64 leaves about 34 levels for the wrapper and the keys above it. The JSON-RPC wrapper was not measured separately (the probe failed in the first dump); `_sdk_serialize` in the tests also pushes the result through `JSONRPCResponse.model_dump_json` at the cap, and tests cover the boundary (cap kept, cap+1 becomes text, 900 deep).

## Goldens changed

None. No golden changed; no text bytes changed for success payloads that need no normalising.

## Departures and notes

- Per the coordinator correction: UndoableActionCount is read AFTER `_maybe_refresh_from_disk()`; `_script_started` is set right before `exec(MODULE_CODE)`. Test: refresh drops the count to 0 -> null.
- Status line is printed for write runs only; a read-only run prints none.
- Runner protocol lines go through `sys.__stdout__` and are prefixed with a newline so a marker is always at a line start; the user's `report.Result` output now also goes this way and is ASCII-escaped (the 1 MB cap still measures UTF-8 bytes; tested with 250k CJK characters).
- The adapter backstop replaces surrogates with `?`; the normaliser uses U+FFFD.
- A write failure whose server-side exception happens before the runner returned carries no `writes_committed` (not "reached the subprocess").
- `parse_runner_result` requires a `success` key; the scan path uses it too (scan tests pass).
- Docs: besides the new sections, the "MCP result flags" section now describes the backstop, and the #496 paragraph is its own section (verified with `gh issue view 496`: tests pin `session_initialized`, USAGE.md documents `partial`). No "closes #496".

## Cheap extras

- Done: no success payload carries `error_code`; `RunModuleSuccess.status` narrowed; #496 paragraph.
- Partial: structured-output tests for discovery redirect, auto-fixes, auto-discovery, diagnostic_report, update_notice, `_assistance` use synthetic shapes built from the producing code (not captured handler payloads); `_assistance` only lands on failure payloads in real life.

## Not done

- Scan runner's own final `print(json.dumps(..., ensure_ascii=False))` and `report.Result` are not hardened (server-side parsing only).
- Timeout branch of `except subprocess.TimeoutExpired` and `run_script_async` left alone as instructed.
- The write-run `report.Result` casting-preflight bug is untouched (tests use `getattr(report, 'Result')`).
