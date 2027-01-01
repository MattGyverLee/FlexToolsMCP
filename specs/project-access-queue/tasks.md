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
- [x] T095 QC re-review of T094: CP1 closes (cycle 5)

**Checkpoint: CP1 APPROVED (cycle 5).**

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

- [x] T019 `server/project_turn.py`: turn plus mutex wait under one limit, `project_busy`
  detail, `queue` block, queue-error rule for reads and writes, "opened" marker, release (D3)
- [x] T010 `run_script_async` can hand a turn to the runner, report its pid, and
  watch for the "opened" marker; options by ContextVar, signature unchanged
- [x] T011 run_module takes the turn per D3; narrow edits in execution.py
- [x] T012 `run_scan_module` takes the turn
- [x] T018 Both runners open with `open_name` (D1, D4)
- [x] T013 `project_busy`: detail model, golden, TOOL-CONTRACT row (49 -> 50);
  `queue_timeout_seconds`; `queue` result block; `validate_only` queue state
- [x] T014 Progress messages while queued
- [x] T015 Read runners: detach with T080's helper, sharing ON, "opened" marker, close
  watchdog once detached (D2-D4)
- [x] T016 Tests: queue time excluded from `timeout_seconds`; cancel while queued;
  two server processes through `handle_run_module`, per the D2 proof table; a write that
  times out in the queue or mutex wait reports that nothing was written; `QueueError` for
  a read and for a write; a write-enabled script that certifies read-only keeps the turn
- [x] T017 Live on Target and Sena 3: the D2 proof table, two servers at once
- [x] T096 QC and domain review of CP2

- [ ] T097 A detached run_module or scan read says when the project changed after it was opened
  (D2 promised it; CP2 missed it)
- [ ] T098 QC P2s: a write refused by `TurnReleasedError` says nothing was launched or written;
  one serialiser; a test that the embedded detach code is complete
- [ ] T099 Wording for a linguist; FieldWorks told apart from anything else where the lock file
  names it (D5)

**Checkpoint: CP2 live gate green, no P0 or P1 (cycle 5). It closes when T097-T099 are in,
reviewed, and T097 is seen live. CP3 does not wait for that.**

## CP3. Parse workers (cycle 6)

- [x] T101 Merge 9b10ee5 here so that a later merge of main is conflict-free (design, #500).
  Changed no file

- [ ] T020 `ready` before open; open failures answered per request (D6.1, D6.2)
- [ ] T021 Worker takes the turn until detached; `turn` messages; timeouts and the
  measurement bound exclude queued time; wait loop stays responsive (D6.3, D6.4)
- [ ] T022 Run stage `queued`, with the `stalled` notice (D1, D5)
- [ ] T100 A restricted word is parsed on the open that resolved it (D2). By reading, main has the
  same fault with a gap of milliseconds; the queue makes it minutes
- [ ] T023 Parse workers detach with sharing OFF too; runners never do (D2). Reopen a stale
  snapshot before a new run
- [ ] T028 #500 follow-ups (no longer wait for main): log once per worker when the commit-log
  guard cannot read its values; wording of the CommitLogFilling message and of the warning for
  a single word checked during a batch
- [ ] T026 Read the attached pids from the section; register detached parse workers; let D4 clear
  when only they, or dead processes, are attached
- [ ] T024 Amend `test_parse_no_edit_blocking.py` and the #223 tests
- [ ] T025 Live gate: during a batch, a read and an edit both get in, both sharing modes; plus
  the CP2 gaps: `lcm_mutex` busy, queued read progress, the abandoned-mutex clear, three servers
- [ ] T102 QC and domain review of CP3

**Checkpoint: CP3 approved, live gate green.**

## CP4. Filing (cycle 7)

- [x] T030 Filing worker takes the turn (D2, D6.6)
- [x] T031 Confirmed gate's short turn for probe and backup; its re-check on a fresh open, now that
  a batch can hold an old snapshot in both sharing modes (D6.7)
- [x] T034 Repeat the parser check at each filing gate pass (#500 follow-up); make the
  `test_filing_claims.py` refusal test fail without `preflight()`
- [x] T032 No-deadlock test: run_module, try_word, parse_text and filing at once on
  one project, both sharing modes, two servers, with an overall time limit
- [ ] T033 Live filing on Target and a sandbox (person-only; tracked with #515 T042
  live gate -- not automatable from agents or CI without live FieldWorks)

**Checkpoint: CP4 mock/offline gate green (PR #974, `tests/test_filing_queue.py`). Live
filing (T033) is the human tail before this checkpoint closes.**

## CP5. Close-out (cycle 8)

- [ ] T040 TOOL-CONTRACT.md, USAGE.md, SHARED-MODE.md, write_ladder.py docstring,
  CHANGELOG.md (old servers do not join)
- [ ] T041 Full mock suite, evals, `validate_integrity.py server`
- [ ] T042 Final live gate with FLEXLIBS_REQUIRE_LIVE=1; lex-qc, lex-domain,
  lex-author
- [ ] T043 AS-BUILT.md
- [ ] T044 By hand, by the user: a real FieldWorks window open on a disposable copy while a script
  and a parse run. No agent starts FieldWorks: it could join the user's running one

Accepted as not tested: projects larger than Sena 3, the 60 s close limit on the grammar-scan
runner (same code as run_module's), kills at the exact instant of open or close (D3).

## Own issues, not this feature (the user decides; nobody has filed them)

- The exclusive-access gate misses the singular `project.WritingSystem.Ensure` (design, #500).
- `test_parse_live_cp5.py` s11 fails on origin/main 144c844 as well.
