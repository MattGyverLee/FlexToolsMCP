# Cycle 3 programmer report

Nothing committed, staged or stashed. This cycle only: `cycle3.diff` (before copies in `D:/tmp/rmo3/before/`). Outputs: `D:/tmp/rmo3/before_tests.txt`, `after_c3.txt`, `final.txt`, `extra.txt`. `flextoolsmcp.__file__` resolves to the worktree (parent and child).

## Per item (new tests: `-k Cycle3`, 17 tests)

Before (current code): `12 failed, 5 passed`. After: `17 passed`. The 5 that passed before are controls or already-true guards, not bent: the control body, a backup that raises (no status, already true), a fake line before a normal finish (real value, already true), a genuine open failure (false), a start-of-line marker without JSON (JSONDecodeError).

1. Body salvage. Before: the generic except built a fresh payload; `result_data`, `messages`, `summary`, undo count were lost (also when the failure logger or normaliser raised). Now `_execution_result_ref` is held at parse time and refreshed after normalising; the except builds the response first, then logs (guarded). New `salvage_execution_result` in runner_output.py copies the 11 keys one by one (normalise, serialise; a failing key is left out and named in one warning), the script's error goes to `raw_error`, the info cap is applied if it works, and a runner success gives "script completed ... server failed while processing its result". No status/success/error_code copied. Fallbacks: minimal payload, then plain TextContent.
2. Launch flag. Before: set after the timeout check; an exception from the heartbeat or the timeout branch gave no status (2 failed). Now `_runner_may_have_launched` is set after the take_backup block, before `if _backup_result is not None:`. A raising backup carries neither key.
3. Fake false. Before: a fake line plus `os._exit` gave false. Now `parse_commit_status` trusts false only with exactly one status line and a valid result block, else None.
4. Marker rule. Before: mid-line marker gave JSONDecodeError (run_module and scan). Now both use new `has_result_marker` (the parser's start-of-line rule).

## Docs and live file

TOOL-CONTRACT writes_committed section and CHANGELOG updated, including "autosave observed live, write survived a hard exit about 20 s later with no CloseProject". Live file: every test reads the gloss by GUID before the write, asserts it equals the seed, and prints the EVIDENCE line (`run_case`); tests f and g added. Not run live. Collects 7 tests; preflight for a-g (incl. f, g) with a stubbed runner: 7 passed (temp script outside the repo, deleted).

## Final batch

The same list as cycle 2 (brief files, structured_output, envelope_sweep, preflight_*, issue334, diagnostic_report_transport, issue80, execution/teardown import chaining, live file deselected):

    576 passed, 1 skipped, 7 deselected   exit=0

Extra: issue96, issue92 (non-live), execution/run_module/issue99/issue55 files: `60 passed, 4 deselected`.

## Not done / departures

- Cycle 2's batch said 848; my list matched by name gives 576, so the cycle-2 list had files I could not identify. Not widened.
- `except subprocess.TimeoutExpired` left alone as instructed (carries no status; not changed).
- Salvaged `error` -> `raw_error` also falls back to an existing `raw_error`.
