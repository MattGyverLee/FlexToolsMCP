# run_module output follow-up (#498): reproductions before the fix

Base: `c74a89a`, branch `run-module-output-followup`. Date: 2026-12-15.

Method: real server over stdio, real mcp SDK client, real generated runner
script, fake `flexicon` whose `CloseProject()` appends to a file (so
`closes=1` means the project was closed, i.e. a write was committed).
Harness: `D:/tmp/rmof/repro.py` + `srv.py` (not in the repo).

| Case | Client saw | closes |
|---|---|---|
| plain write (control) | ok, structured | 1 |
| 1: `report.Info('done', object())` | error, `JSONDecodeError: Expecting value` | 1 |
| 2a: atexit print after the result | error, `JSONDecodeError: Extra data` | 1 |
| 2b: message containing the result marker | error, `JSONDecodeError: Expecting value` | 1 |
| 2c: multi-line message, marker on its own line | error, `JSONDecodeError: Expecting value` | 1 |
| 3: 5001-digit int via `report.Result` | `internal_error`, `UnboundLocalError: code_size_bytes` | 1 (read-only) |
| 4: `report.Result` nested 98 and 240 deep | bare `MCPError: Maximum serialization depth exceeded` | 1 |
| NaN/Inf in `report.Result` | ok; text has `NaN`/`Infinity`, structured has `null` | 1 (read-only) |
| fake USER_RESULT payload with an escaped lone surrogate | no answer; client timed out | 1 (read-only) |

No failing response carried `writes_committed`.

Finding 3 chain: `json.loads` of the user result raised plain `ValueError`
(int digit limit), which `except json.JSONDecodeError` does not catch; it fell
through to the generic `except`, which read the not-yet-assigned
`code_size_bytes`.

Separate bug seen on the way (not part of this work): on a write run,
`report.Result(...)` is rejected by preflight as `casting_issues_detected`
("Cast report to IScrCheckRun"). Write cases above used
`getattr(report, 'Result')` to get past it.

## Siblings, also reproduced (closes=1 each)

- `sys.exit(0)` after a write: `SystemExit` passes `except Exception`, the
  `finally` still commits, and no result marker is printed -> `NoResultMarker`.
- `report.Result(x)` followed by `report.Info(...)` or a second
  `report.Result(...)`: status ok, but `result_data` silently becomes a raw
  string holding the JSON plus the later output (docs say last wins).
- A script that raises after writing, including `report.Result` refusing an
  unserializable value: the close still commits, the error does not say so.
- A `ref` nested 240 or 900 deep, and `report.Result` nested 900 deep: the same
  bare `MCPError` as finding 4.

Found by reading only:

- Timeout: `run_script_async` discards stdout, so the commit state is unknown
  and the response does not say that either.
- `_build_scan_script` / `run_scan_module`: same print and parse pattern
  (read-only, first-party).

## Proposed design

1. New `server/handlers/runner_output.py` holds the parsing, so the
   `execution.py` diff stays small and out of the launch block (~4455-4475),
   which another agent owns.
2. A marker counts only when alone on its line; try occurrences last to first
   with `raw_decode`; accept the first dict with a `success` key. Text after
   the JSON is ignored. Catch `ValueError` and `RecursionError`. Same rule for
   USER_RESULT (last wins), keeping the raw-string fallback.
3. Runner: a non-JSON `ref` becomes its `repr` when it is reported (LCM objects
   are still alive then). The final dump has a fallback that cannot raise.
   Immediately after `CloseProject()` returns or fails, and BEFORE
   `FLExCleanup()`, print and flush a one-line commit status, so it survives a
   failed dump, trailing output, `sys.exit()` and a crash in cleanup.
4. Error responses on write-enabled runs carry `writes_committed`
   (true/false/null) and `next_steps`, reusing the #302 fields and
   `teardown_next_steps` wording. Includes the generic `except` and timeouts.
   Open question: what may a clean close claim when the script may have written
   nothing? `true` must not overclaim.
5. After parsing, normalise once: cap nesting depth (over-deep parts become JSON
   text), NaN/Inf to `null`, lone surrogates replaced. Text and
   `structuredContent` then stay the same object and a committed write stays a
   success. The adapter gets a backstop only: if the result cannot be
   serialized, send text only with `is_error=True` and log it.
6. `code_size_bytes` -> `_code_size_bytes` in the generic `except`.
