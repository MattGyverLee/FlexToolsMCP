# project-access-queue: tasks

Design: [design.md](design.md). Refs #499. Reports go in `reviews/`.

## CP1. The primitive (cycle 1)

- [ ] T001 `server/project_queue.py`: turn, ticket, holder record, async and sync
  acquire, release, cancel, status (D1, D5)
- [ ] T002 Mutex check for both names, with abandoned handling; settle O2 (D4)
- [ ] T003 Multi-process tests, real child processes: two processes serialised;
  FIFO; killed waiter's ticket goes; killed holder frees the turn; server killed
  while its runner lives keeps the turn until the runner exits; cancelled waiter
  goes and the next moves up; frozen head is skipped; queue failure falls through
- [ ] T004 Test isolation: `FLEXTOOLSMCP_QUEUE_DIR` set for the whole suite
- [ ] T005 Domain ruling on O1 and on batch results across a yield

**Checkpoint: CP1 approved. Nothing in the server uses the queue yet.**

## CP2. run_module and grammar scan (cycle 2)

- [ ] T010 `run_script_async` can hand a turn to the runner and report its pid
- [ ] T011 run_module takes the turn per D3; narrow edits in execution.py
- [ ] T012 `run_scan_module` takes the turn
- [ ] T013 `project_busy`: detail model, golden, TOOL-CONTRACT row (49 -> 50);
  `queue_timeout_seconds`; `queue` result block; `validate_only` queue state
- [ ] T014 Progress messages while queued
- [ ] T015 Close watchdog for read-only runners (D4)
- [ ] T016 Tests: queue time excluded from `timeout_seconds`; cancel while queued;
  two server processes through `handle_run_module`
- [ ] T017 Live on Target and Sena 3: two servers at once, read and write

**Checkpoint: CP2 approved, live gate green.**

## CP3. Parse workers (cycle 3)

- [ ] T020 `ready` before open; open failures answered per request (D6.1, D6.2)
- [ ] T021 Worker takes the turn; `turn` messages; timeouts and the measurement
  bound exclude queued time; wait loop stays responsive (D6.3, D6.4)
- [ ] T022 Run stage `queued`
- [ ] T023 Sharing ON: open and close only. Sharing OFF: slices and yields, recorded
- [ ] T024 Amend `test_parse_no_edit_blocking.py` and the #223 tests
- [ ] T025 Live: batch on Sena 3 lets a run_module in; batch on Target does not
  block an edit

**Checkpoint: CP3 approved, live gate green.**

## CP4. Filing (cycle 4)

- [ ] T030 Filing worker takes the turn (D2, D6.6)
- [ ] T031 Confirmed gate's short turn for probe and backup (D6.7)
- [ ] T032 No-deadlock test: run_module, try_word, parse_text and filing at once on
  one project, both sharing modes, two servers, with an overall time limit
- [ ] T033 Live filing on Target and a sandbox

**Checkpoint: CP4 approved, live gate green.**

## CP5. Close-out (cycle 5)

- [ ] T040 TOOL-CONTRACT.md, USAGE.md, SHARED-MODE.md, write_ladder.py docstring,
  CHANGELOG.md (old servers do not join)
- [ ] T041 Full mock suite, evals, `validate_integrity.py server`
- [ ] T042 Final live gate with FLEXLIBS_REQUIRE_LIVE=1; lex-qc, lex-domain,
  lex-author
- [ ] T043 User's answer on D-U1 recorded; AS-BUILT.md
