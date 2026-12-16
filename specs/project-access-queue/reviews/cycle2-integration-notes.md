# Integration with run-module-output-followup (main session, for cycle 3)

Checked against origin/run-module-output-followup at eb94046 (pushed, not on main).

- The launch block in execution.py is unchanged there, but handle_run_module sets
  `_runner_may_have_launched = True` just above it, after take_backup. From then on any
  exception on a write run is reported with `writes_committed: null` ("changes MAY have
  been saved").
- The turn (D3) is taken before the early access probe, well before that flag, so its
  `project_busy` is unaffected.
- The mutex wait (D4) runs before launching. If it is placed after the flag, a timeout
  there would wrongly say changes may have been saved. Either put it before take_backup,
  or return our own `project_busy` response / set the flag False before raising.
  `project_busy` always means nothing ran, so it must never carry
  `writes_committed: null`.
- The branch also changes teardown_recovery.py, response_models.py, TOOL-CONTRACT.md and
  CHANGELOG.md, which CP2 and CP5 edit too. The contract's error-code count may differ
  after a rebase.
- CP2 should add a test: a write that times out in the queue or the mutex wait reports
  that nothing was written.
