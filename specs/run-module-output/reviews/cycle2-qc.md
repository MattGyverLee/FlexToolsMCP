# Cycle 2 QC review

(Written by lex-qc, which has no write tool; saved here by the main session.)

VERDICT: approve with follow-ups. The Gate 2 evidence file is a formal block
until it is moved (P1-1). No remaining path was found where a committed write
comes back as a failure without `writes_committed`, except P1-2 and P2-1. Tests
were not re-run by QC.

## Checked, no issue

- Check 1: `sys.exit` 0/None is completion (execution.py:3927), nonzero becomes
  a script error. Closed stdout: protocol lines go to the dup'd fd, with
  fallback. Failed close: classified (#302), commit line printed before the
  retry. Timeout: `None`. BaseException in the script: the `finally` still
  prints the commit line, and the server stamps the status from it.
- Check 2: no runner helper raises into the script. `Result()` still raises
  ValueError for unserializable or oversize data (documented behaviour).
- Check 3: importing `runner_output.py` has no side effects; `_ro_private_fd` is
  only set from the runner's `__main__` block.
- Check 4: `normalise_execution_result` runs once (execution.py:4604), right
  after `warnings`/`code` are set. An ordinary payload is the same object.
- Check 5: coverage is good; no test named that would pass anyway.
- Check 6: TOOL-CONTRACT.md and CHANGELOG.md match the code. The #496 section
  matches `admin.py:692` and `admin.py:1129`. Neither says "closes #496".
- Launch block: no hunks there. Nearest change is the timeout payload at 4546.

## Issues

**P1-1 (Gate 2).** No `specs/run-module-output/evidence/live-<task>.md`. The
live results are in `reviews/cycle2-verification.md`, which has no
`run_mode: live` line and no `tests/live_status.json` cross-check, and shows
only post-state and entry counts, not pre-state gloss values. Fix: write the
artifact at the required path with `run_mode: live`, the
`FLEXLIBS_REQUIRE_LIVE=1` command, pre and post gloss values read back by GUID,
and the cleanup confirmation.

**P1-2 (body lost).** `except Exception` at execution.py:5082-5114 builds a
fresh `_failure_payload`. If post-processing raises after a committed write, the
runner's `execution_result` is dropped: `result_data`, `messages`, `summary`,
`lcm_undoable_action_count`. Only `writes_committed` survives. The test at
test_run_module_output.py:451 asserts only the status. Fix: keep a reference to
`execution_result` as soon as it exists; on exception copy over `result_data`,
`messages`, `summary` and `exit_code`; assert `result_data`.

**P2-1.** `_runner_reached` is set only after the timeout check (4563). An
exception inside the timeout branch, or raised by `run_script_async` after the
child started, gives a write-run failure with no status. `except
subprocess.TimeoutExpired` (5061) carries none either; it looks unreachable.
Fix: set `_runner_reached = True` just after `result = ...`, and call
`apply_write_status(..., None)` in both handlers.

**P2-2.** `parse_commit_status` accepts any line-start
`===FLEXTOOLS_COMMIT_STATUS=== false` printed by a script. If the runner then
dies before its real line (`os._exit`), the fake `false` reads as "safe to
re-run". Fix: only trust a line that sits directly before the result marker, or
ignore commit lines before the last output boundary.

**P2-3.** execution.py:4574 uses a bare substring test for the result marker
while the parser requires line start, so a mid-line marker reports
JSONDecodeError instead of NoResultMarker. Text added after normalising
(`rewrite`, `help`) is not normalised again; the adapter backstop covers it.

**P2-4 (live evidence).** Not run live: the closed-stdout fix,
`script_started=False` returning `false`, and a clean-close `true` under the
fake harness. The autosave check used a 20 s sleep only. Check 4 saw a possible
`no_observable_effect` false positive on writing-system changes, outside this
change.
