# Cycle 5, programmer B: wiring run_module and the grammar scan (refs #499)

Commits on project-access-queue: 7eecbe8 (P2-1, P2-2, `busy_response`), 0e48455
(`runner_detach.py`), 2f6a9bf (execution.py, grammar_health.py, tests).
execution.py: +250 / -19.

## What a caller sees
- Turn or mutex wait times out: `project_busy` (reason `project_turn`, `lcm_mutex`, `queue_error`),
  message says nothing was executed and nothing was written. No `writes_committed` (top level or
  nested), no assistance, logged like other refusals. Carries `queue`. Spelling warning in `warnings`.
- Run that waited (success, failure, Timeout, refusal): `queue {waited_seconds, ahead_at_start, reason}`,
  added once, in the `handle_run_module` wrapper. No wait: unchanged.
- Unconfirmed mutating write: no wait, `confirmation_required`. validate_only: `queue_status`, no wait.
- QueueError: read goes ahead with a warning; write is `project_busy` (`queue_error`).
- Scan: `run_scan_module` returns `error_type ProjectBusy` + `project_busy`; grammar_health returns
  `project_busy` (limit 300 s), `queue`/`warnings` only when present.
- Read runners (sharing ON): detach after open, marker `detached`/`attached`; `unlock_failed` closes and
  reopens once; detached close runs under a 60 s watchdog that emits the result, flushes, exits 3.
  Write runners: no detach, no watchdog.

## P2 items
P2-1: the two `run_script_async` calls are if/else, one scope; `launch_options` now raises
`TurnReleasedError` for a write whose turn was released. P2-2: `apply_write_status` returns
project_busy untouched. Part 1 item 4: test that an unconfirmed spelling is in the run result.
P2-3 (a QueueError read skips the mutex wait) is for AS-BUILT. P2-4: no other children.

## Tests (C:\tmp\paq-venv-4131, -m "not requires_flex")
- tests/test_run_module_queue.py: 50 passed, exit 0 (3 repeats clean). Covers every T016 bullet, five
  two-process cases, the embedded detach code on a fake cache, and the real runners against fake
  flexicon/clr/SIL (detach order, reopen, hung close keeps result and markers).
- Full mock suite, no extra -q: 6454 passed, 4 skipped, 130 deselected, exit code in
  /c/tmp/paq-b-full.exit read as 0 (801 s).
- validate_integrity.py server: OK.

## Departures
- `handle_run_module` is now a wrapper over `_handle_run_module_impl(args, queue_box)`.
- Worker functions are cut out of worker_real_backend.py with `ast`, not `inspect.getsource`: importing
  that module in the server pulls in worker code. lcm_storer and write_opened_marker use inspect.
- `error_response(..., **detail)` raises on the duplicate `error_code`; use `project_turn.busy_response`.
- ProjectBusy messages now say "nothing was written".
- No runner warning for `unknown_backend` (fakes and unreadable backends would add noise).
- Embedded helpers name their project `fp`: older tests search the script for `project.CloseProject()`.
- Scan failures through grammar_health also carry `queue`.

## Needs a live check
Real detach in both runners (`FLExProject.project` is the LcmCache; `clr`/SIL imports resolve in the
runner), the 60 s watchdog on a real hang, write-turn inheritance through the venv launcher, the
`open_name` spelling against LCM's mutex, sharing OFF reads keeping the turn until exit (CP3).
