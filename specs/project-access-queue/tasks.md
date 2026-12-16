# project-access-queue: tasks

Design: [design.md](design.md). Refs #499. Reports go in `reviews/`.

## CP1. The primitive (cycles 1-2)

- [x] T001 `server/project_queue.py`: turn, ticket, holder record, async and sync
  acquire, release, cancel, status (D1, D5)
- [x] T002 Mutex check for both names, with abandoned handling; settle O2 (D4)
- [x] T003 Multi-process tests, real child processes
- [x] T004 Test isolation: `FLEXTOOLSMCP_QUEUE_DIR` set for the whole suite
- [x] T005 Domain ruling on O1 and on batch results across a yield
- [x] T006 Independent code review of the primitive (lex-qc, cycle 2)
- [x] T007 Fix its findings; add the D4 clear rule and the mutex wait
- [x] T008 Live probe: #500 reproduced; detach confirmed in both modes
- [x] T009 Domain check of detach and of the D4 clear rule
- [x] T083 On-disk spelling for mutex and section names, and for every opener (D1)
- [x] T084 See the section name on a live process; permanent live test (D4)
- [x] T085 Live: does a detached reader's close undo another process's writing-system
  edit? (D2)
- [x] T086 QC re-review of the fixed primitive
- [x] T091 Cycle 3 fixes: P2-a (failed second mutex check warns), P2-b and P2-e (fallback to
  the caller's name warns), P2-c (holder record write checked), `queue_status` second
  reading, remove the three old inheritance methods, tests that pass on broken code
- [x] T092 QC re-review of T091: fix first, two P1s (cycle 4)
- [x] T094 One required `open_name` for both LCM names (D1): no second lookup inside the wait
  or the clear rule, no `project_mutex` override; a first pass that finds both free is not a
  wait; `.bak` check ignores case; replace the vacuous stray-child test
- [ ] T095 QC re-review of T094

**Checkpoint: CP1 is approved when T094 is in and T095 finds no P0 or P1. No new live run: the
LCM names were seen live in T084 and T090. Nothing in the server uses the queue yet.**

## CP1b. Fix #500 (cycles 3-4)

- [x] T080 Read worker detaches, sharing ON only; docstring; mock tests; CHANGELOG
- [x] T087 "Project changed since it was opened" warning on runs. Separate commit; T080
  does not go to main without it
- [x] T082 Live gate with the real worker; QC and domain review, including filing during a
  batch
- [x] T088 Filing worker refuses when the active parser is not HermitCrab
- [x] T089 "Unknown" never recorded as "unchanged"; new warning text
- [x] T027 Commit-log guard: end the run at 50% (D2). Separate commit, can be dropped
- [x] T090 Live gate on the tree that would go to main: T088, T027, a custom field added
  during a batch, run_module with the API index loaded, the mutex name under another
  spelling
- [x] T093 QC and domain review of T088, T089, T027
- [x] T081 User decides whether it goes to main ahead of this branch: yes. They see the
  final list before the push

**Checkpoint: CP1b approved and proven to apply to origin/main (C:\tmp\paq-500-main, 9b10ee5).
Landing waits only for the user's answer to the final list. It blocks nothing below.**

## CP2. run_module and grammar scan (cycle 5)

Main with run-module-output-followup (#504) is already merged here.

Built in two steps: first everything outside execution.py (T010, T013 model, T019), then the
wiring. Does not edit the files #500 changes (`worker_real_backend.py`, `lcm_storer.py`,
`project_change.py`).

- [ ] T019 `server/project_turn.py`: turn plus mutex wait under one limit, `project_busy`
  detail, `queue` block, queue-error rule for reads and writes, "opened" marker, release (D3)
- [ ] T010 `run_script_async` can hand a turn to the runner, report its pid, and
  watch for the "opened" marker; options by ContextVar, signature unchanged
- [ ] T011 run_module takes the turn per D3; narrow edits in execution.py
- [ ] T012 `run_scan_module` takes the turn
- [ ] T018 Both runners open with `open_name` (D1, D4)
- [ ] T013 `project_busy`: detail model, golden, TOOL-CONTRACT row (49 -> 50);
  `queue_timeout_seconds`; `queue` result block; `validate_only` queue state
- [ ] T014 Progress messages while queued
- [ ] T015 Read runners: detach with T080's helper, sharing ON, "opened" marker, close
  watchdog once detached (D2-D4)
- [ ] T016 Tests: queue time excluded from `timeout_seconds`; cancel while queued;
  two server processes through `handle_run_module`, per the D2 proof table; a write that
  times out in the queue or mutex wait reports that nothing was written; `QueueError` for
  a read and for a write; a write-enabled script that certifies read-only keeps the turn
- [ ] T017 Live on Target and Sena 3: the D2 proof table, two servers at once
- [ ] T096 QC and domain review of CP2

**Checkpoint: CP2 approved, live gate green.**

## CP3. Parse workers (cycle 6)

- [ ] T020 `ready` before open; open failures answered per request (D6.1, D6.2)
- [ ] T021 Worker takes the turn until detached; `turn` messages; timeouts and the
  measurement bound exclude queued time; wait loop stays responsive (D6.3, D6.4)
- [ ] T022 Run stage `queued`, with the `stalled` notice (D1)
- [ ] T023 Detach with sharing OFF too, runners and workers; reopen a stale snapshot before a
  new run
- [ ] T028 #500 follow-ups, after main is merged here: log once per worker when the commit-log
  guard cannot read its values; wording of the CommitLogFilling message and of the warning for
  a single word checked during a batch
- [ ] T026 Register detached readers; let D4 clear when only they are attached
- [ ] T024 Amend `test_parse_no_edit_blocking.py` and the #223 tests
- [ ] T025 Live: during a batch, a read and an edit both get in, on Sena 3 and Target

**Checkpoint: CP3 approved, live gate green.**

## CP4. Filing (cycle 7)

- [ ] T030 Filing worker takes the turn (D2, D6.6)
- [ ] T031 Confirmed gate's short turn for probe and backup (D6.7)
- [ ] T034 Repeat the parser check at each filing gate pass (#500 follow-up); make the
  `test_filing_claims.py` refusal test fail without `preflight()`
- [ ] T032 No-deadlock test: run_module, try_word, parse_text and filing at once on
  one project, both sharing modes, two servers, with an overall time limit
- [ ] T033 Live filing on Target and a sandbox

**Checkpoint: CP4 approved, live gate green.**

## CP5. Close-out (cycle 8)

- [ ] T040 TOOL-CONTRACT.md, USAGE.md, SHARED-MODE.md, write_ladder.py docstring,
  CHANGELOG.md (old servers do not join)
- [ ] T041 Full mock suite, evals, `validate_integrity.py server`
- [ ] T042 Final live gate with FLEXLIBS_REQUIRE_LIVE=1; lex-qc, lex-domain,
  lex-author
- [ ] T043 AS-BUILT.md

## Own issues, not this feature (the user decides; nobody has filed them)

- The exclusive-access gate misses the singular `project.WritingSystem.Ensure` (design, #500).
- `test_parse_live_cp5.py` s11 fails on origin/main 144c844 as well.
