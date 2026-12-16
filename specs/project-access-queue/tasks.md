# project-access-queue: tasks

Design: [design.md](design.md). Refs #499. Reports go in `reviews/`.

## CP1. The primitive (cycles 1-2)

- [x] T001 `server/project_queue.py`: turn, ticket, holder record, async and sync
  acquire, release, cancel, status (D1, D5)
- [x] T002 Mutex check for both names, with abandoned handling; settle O2 (D4)
- [x] T003 Multi-process tests, real child processes
- [x] T004 Test isolation: `FLEXTOOLSMCP_QUEUE_DIR` set for the whole suite
- [x] T005 Domain ruling on O1 and on batch results across a yield
- [ ] T006 Independent code review of the primitive (lex-qc)
- [ ] T007 Fix its P0/P1 findings; add the D4 clear rule and the polling wrapper
- [ ] T008 Live probe, sandbox copies only: reproduce #500, measure the idle-save
  timer, prove or disprove detach in both sharing modes (D2)
- [ ] T009 Domain check of detach and of the D4 clear rule

**Checkpoint: CP1 approved, and D2 confirmed or on its fallback. Nothing in the
server uses the queue yet.**

## CP1b. Fix #500 (cycle 3, only if T008 reproduces it)

- [ ] T080 Detach in the read worker's `open()`; correct the "Nothing can be lost"
  docstring; regression test; live gate. One commit that applies cleanly to main.
- [ ] T081 User decides whether it goes to main ahead of this branch

## CP2. run_module and grammar scan (cycle 3)

- [ ] T010 `run_script_async` can hand a turn to the runner, report its pid, and
  watch for the "opened" marker
- [ ] T011 run_module takes the turn per D3; narrow edits in execution.py
- [ ] T012 `run_scan_module` takes the turn
- [ ] T013 `project_busy`: detail model, golden, TOOL-CONTRACT row (49 -> 50);
  `queue_timeout_seconds`; `queue` result block; `validate_only` queue state
- [ ] T014 Progress messages while queued
- [ ] T015 Read runners: detach, "opened" marker, close watchdog (D2-D4)
- [ ] T016 Tests: queue time excluded from `timeout_seconds`; cancel while queued;
  two server processes through `handle_run_module`, per the D2 proof table
- [ ] T017 Live on Target and Sena 3: the D2 proof table, two servers at once

**Checkpoint: CP2 approved, live gate green.**

## CP3. Parse workers (cycle 4)

- [ ] T020 `ready` before open; open failures answered per request (D6.1, D6.2)
- [ ] T021 Worker takes the turn until detached; `turn` messages; timeouts and the
  measurement bound exclude queued time; wait loop stays responsive (D6.3, D6.4)
- [ ] T022 Run stage `queued`
- [ ] T023 Reopen a stale snapshot before a new run; record "project changed during
  the run"
- [ ] T024 Amend `test_parse_no_edit_blocking.py` and the #223 tests
- [ ] T025 Live: during a batch, a read and an edit both get in, on Sena 3 and Target

**Checkpoint: CP3 approved, live gate green.**

## CP4. Filing (cycle 5)

- [ ] T030 Filing worker takes the turn (D2, D6.6)
- [ ] T031 Confirmed gate's short turn for probe and backup (D6.7)
- [ ] T032 No-deadlock test: run_module, try_word, parse_text and filing at once on
  one project, both sharing modes, two servers, with an overall time limit
- [ ] T033 Live filing on Target and a sandbox

**Checkpoint: CP4 approved, live gate green.**

## CP5. Close-out (cycle 6)

- [ ] T040 TOOL-CONTRACT.md, USAGE.md, SHARED-MODE.md, write_ladder.py docstring,
  CHANGELOG.md (old servers do not join)
- [ ] T041 Full mock suite, evals, `validate_integrity.py server`
- [ ] T042 Final live gate with FLEXLIBS_REQUIRE_LIVE=1; lex-qc, lex-domain,
  lex-author
- [ ] T043 AS-BUILT.md
