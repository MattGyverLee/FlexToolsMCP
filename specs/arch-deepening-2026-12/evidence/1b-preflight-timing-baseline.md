# 1b preflight timing baseline (ticket #485, before the refactor)

Baseline commit: origin/main 81b112b (no src/ change in #485). Recorded 2026-12-07.

## Limits this baseline serves (decisions D2)

- plain path: no more than 2x the plain median below.
- auto-fix path: no more than 3x the auto-fix median below (an accepted fix
  reruns every gate).

#488 reruns `specs/arch-deepening-2026-12/evidence/measure_preflight_timing.py`
and compares. No wall-clock assertion exists in the pytest suite.

## Method

- Seam: `handle_run_module` (flextools_run_module), module run faked
  (`run_script_async` stubbed), deterministic test host
  (`tests/preflight_pin_support.py::install_env`), fresh `SessionState` per run,
  read-only run (`write_enabled=False`), `skip_api_check=True`.
- Per figure: 2 warm-up runs, then 7 timed runs with `time.perf_counter`;
  the figure is the median of the 7. Raw samples are listed.
- "Largest fixture by code size": the script ranks every parity fixture whose
  read-only real run passes preflight and takes the largest by UTF-8 bytes. It
  is `nested_unit_of_work`, 266 bytes. The auto-fix fixtures are tiny
  (24 and 27 bytes): a casting fix and a typo fix cannot be combined in one run
  (the typo in the casting-patched code fails `_validate_patched_code`, so the
  casting fix is refused), so each is timed alone and the 3x limit applies to each.
- Interpreter: Python 3.12.7, Windows-11-10.0.26300. `flextoolsmcp` imported from
  the worktree `src/` (`.claude/worktrees/arch-1b-1-pin-preflight/src/flextoolsmcp`).

## Result (milliseconds)

| Run | Fixture | Bytes | Median | Raw samples (7) |
|---|---|---|---|---|
| plain | nested_unit_of_work | 266 | 31.62 | 34.0, 32.9, 31.2, 31.6, 28.5, 32.9, 29.2 |
| auto-fix (casting) | `result = entry.HeadWord` | 24 | 34.30 | 34.3, 34.2, 34.9, 34.7, 34.6, 24.0, 30.9 |
| auto-fix (typo) | `project.LexEntrys.GetAll()` | 27 | 31.75 | 32.3, 33.3, 33.4, 28.2, 26.9, 31.6, 31.7 |

Implied ceilings: plain 63.2 ms (2x), auto-fix casting 102.9 ms (3x),
auto-fix typo 95.3 ms (3x).

## Machine state

Not idle. Total CPU was about 37 percent before the run and about 29 percent
after (Get-Counter, single sample each); other sessions were active
(roughly seven python processes were running, including the parallel #486 work).
Sample spread is about 20 percent (24.0 to 34.9 ms), so treat a result inside
the 2x/3x ceilings as noise-tolerant and rerun the script on a quiet machine
before reading anything into a result near a limit.
