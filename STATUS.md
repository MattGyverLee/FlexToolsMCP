# Project Status

### UPDATE 2026-12-09 -- arch-deepening cycle 25 synthesized: 1b preflight-module APPROVED (T040 done; #484 and #485-#492 closed); next pickup = user-approved follow-ups #496, #481, #483 -- `in_progress`

- **1b approved.** Every write-path gate is green. Live 4/0 on Target in
  cycles 17-24, mock suite at 0 failures, QC 93/100 with no P0/P1, author
  8.5/10, and the domain P1 is fixed. lex-programmer stood in for
  lex-synthesis, which has no write tools. cc45b27 put
  `specs/arch-deepening-2026-12/AS-BUILT-1b.md` on origin/main. The
  deferred P2s are in #497 (needs-triage, 30 kept, 20 dropped as already
  fixed). #491 is closed. lex-lead closed spec #484 with a link to the
  AS-BUILT.
- **Target 252 -> 0 is explained.** Another workspace's gramtrans workflow
  restored Target from `Target 2026-07-06 0218.fwbackup` at 11:43:39, which
  falls inside the cycle 24 window (`Target/.gramtrans-035-restore.json`).
  This campaign did not cause it.
  - The 4/0 pass stands: the fixtures read back by GUID after reopen, so a
    restore can only cause a failure, never a false pass.
  - The cycle 24 post-run TEST_ count is confounded. The cleanup invariant
    rests on cycles 14-22, and the fixtures have not changed since 062f315.
  - Recorded in AS-BUILT-1b and in the CAMPAIGN.md Live-test assumptions,
    which gain a new bullet on mid-window restores.
- **Triage applied.** #481 and #483 are ready-for-agent, now tasks T201 and
  T202. #496 (TOOL-CONTRACT docs) is T200 and fast-path eligible.
  - #494 (needs-triage) stays separate from #481.
  - #495 (pytest-randomly) is the user's decision.
- **Still needs the user:** item 7 `/to-spec` + `/to-tickets` (T050), and
  the grills for items 5, 8, 6, 3, 9, 2b.
- **Next pickup:** T200-T202 in tasks.md "Follow-ups". These are off the
  write path, so the gates are the mock suite and lex-qc.

### UPDATE 2026-12-09 -- arch-deepening cycle 24 synthesized: 1b P1 fixes verified live PASS and QC delta PASS 93/100; cycle 25 = AS-BUILT-1b, follow-up issue and #491 close -- `in_progress`

- **Verification PASS** (8651794): live gate 4 passed / 0 skipped on
  Target with FLEXLIBS_REQUIRE_LIVE=1, 0 `TEST_` headwords before and
  after; mock 6053 passed / 1 skipped / 0 failed; evals 49 passed; goldens
  clean twice. Report:
  `specs/arch-deepening-2026-12/reviews/cycle24-1b-lex-verification.md`.
- **QC delta PASS 93/100**, no P0/P1. All 5 review P1s are met and the #491
  carve-out is accepted. Report:
  `specs/arch-deepening-2026-12/reviews/cycle24-1b-lex-qc.md`.
- **Synthesis not done.** lex-synthesis has no Write, Bash or `gh`, so
  the AS-BUILT and the follow-up issue were not written. Cycle 25 gives
  that work to lex-programmer (docs and `gh` only, no src change, so no
  live gate).
- **Next pickup:** check that AS-BUILT-1b.md is on origin/main, the
  follow-up issue exists and #491 is closed. Then mark T040 done and hand
  off at the 1b approval.

### UPDATE 2026-12-09 -- arch-deepening cycle 23 synthesized: the 1b review P1s are fixed and pushed (8651794, refs #491); cycle 24 = live verification + QC delta, then lex-synthesis (AS-BUILT + follow-up issue) -- `in_progress`

- **8651794 on origin/main.** It restores the `Gate N:` labels in
  `preflight/gates.py` and fixes the gate numbers in
  `docs/workflow-detail.md`. The auto-fix note now says write runs are
  rejected, and two goldens were regenerated for that wording only. It
  deletes the dead `_record_inline_discovery` copy and its aliases, passes
  `stateless=` to the discovery log (with a red-demo test), adds a CHANGELOG
  entry for 1b and adds the carve-out test comment. Mock: 6053 passed, 0
  failed in 8 chunks; evals 49 passed. Report:
  `specs/arch-deepening-2026-12/reviews/cycle23-1b-p1-lex-programmer.md`.
- **Live gate still owed.** The commit edits `handlers/execution.py`, so
  cycle 24 runs the live gate on Target with FLEXLIBS_REQUIRE_LIVE=1. The
  find_examples known-failure allowance has expired, so the suite bar is
  now 0 failures.
- **Cycle 24:** lex-verification and a lex-qc delta (a closed checklist of
  the 5 P1s, plus accept or reject on the #491 carve-out) run in parallel.
  After both, lex-synthesis writes
  `specs/arch-deepening-2026-12/AS-BUILT-1b.md` and files one needs-triage
  follow-up issue for the deferred P2s.
- **Next pickup:** synthesize cycle 24. If it is green, close #491, mark
  T040.8/T040.9/T040 done and hand off at the 1b approval.

### UPDATE 2026-12-09 -- arch-deepening cycle 22 synthesized: #491 verified live PASS; QC CONDITIONAL 82/100; the 1b static crew found 5 P1s (all small); cycle 23 = one fix commit in the #491 worktree -- `in_progress`

- **#491 verification PASS.** Live P-A2 + P-A3 on Target with
  FLEXLIBS_REQUIRE_LIVE=1: 4 passed, 0 skipped, 0 `TEST_` after. Mock 6100
  passed / 4 skipped / 0 failed over 348 files; goldens 232 x2. The
  exclusive-access cert reuse gives output identical to dccf0ff. The
  refusal branch was not exercised live, because FLEx did not hold Target.
  Evidence: `specs/arch-deepening-2026-12/evidence/live-491.md`.
- **#491 QC CONDITIONAL 82/100.** P1: two exclusive-access snapshot reads
  are still patched on the handler. The lead rules this a carve-out: #484
  puts the exclusive-access gate out of scope, so these reads are write-ladder
  plumbing. The carve-out is recorded in a test comment, the #491 close
  comment and the AS-BUILT. ADR-0001 is not edited. #491 stays open until
  the QC delta in cycle 24.
- **1b static review crew:** lex-author 8.5/10 APPROVED. lex-domain
  CONDITIONAL, with one P1: the auto-fix note does not say write runs are
  rejected. /code-review Standards found 3 P1s: a dead `_record_inline_discovery`
  copy, no CHANGELOG entry, and `stateless=` not passed. /code-review Spec
  found 35 criteria MET and 1 NOT MET: the `Gate N:` labels were deleted.
  Reports: `specs/arch-deepening-2026-12/reviews/cycle22-*`.
- **Cycle 23:** lex-programmer fixes the 5 P1s plus the cheap P2s on the
  same lines, in the #491 worktree, and pushes `refs #491`.
- **Next pickup:** cycle 24 = live verification + QC delta + lex-synthesis
  (AS-BUILT, one follow-up issue for the deferred P2s). Then close #491
  and hand off at the 1b approval.

### UPDATE 2026-12-09 -- arch-deepening cycle 21 synthesized: #491 criterion 2 finished inside ADR-0001 and pushed (75aee93 + 2d3fc4f, refs #491; #491 stays open); cycle 22 = live verification + QC of #491, with the T040.9 static review crew in parallel -- `in_progress`

- **#491 pushed** to origin/main: 75aee93 (cleanup) + 2d3fc4f (criterion 2).
  The tests now give the handler a `StaticHost` through one seam,
  `execution._host_factory`. The 18 forced-verdict sites run real code over
  PinIndex, or call `preflight()` directly with fakes on the owning modules.
  `patch_preflight` and `config_get` patching are gone. No ADR conflict.
  Mock: 6100 passed / 4 skipped / 0 failed over 348 files (28 chunks);
  goldens x2 clean; evals 49 passed. The #489 QC P2-1..4 are folded in.
  Report: `specs/arch-deepening-2026-12/reviews/cycle21-491-lex-programmer.md`.
- **Write-path change in 2d3fc4f:** the exclusive-access check in run_module
  and validate_only now reuses the preflight report's cert instead of
  certifying a second time. The cycle 22 live gate covers it.
- **Pre-existing, not changed:** a script with both a casting problem and a
  chain typo gets no auto-fix. validate_only and the real run agree. This is
  recorded as a follow-up candidate.
- **Cycle 22:** lex-verification runs in the primary checkout (live P-A3 +
  validate_only + an exclusive-access probe on Target, writing
  `evidence/live-491.md`; chunked suite; goldens x2). lex-qc rules on #491
  criterion 2 one item at a time. The T040.9 static crew runs in parallel
  and reads the clean worktree at 2d3fc4f: `/code-review` (the Standards
  and Spec axes), lex-domain and lex-author.
- **Next pickup:** synthesize cycle 22. If it passes, close #491, run
  lex-synthesis, then the 1b approval.

### UPDATE 2026-12-08 -- arch-deepening cycle 20 synthesized: #488 and #489 verified live and CLOSED; #489 QC PASS 90/100; #491 committed locally but criterion 2 only partly met; cycle 21 = finish #491 in its worktree -- `in_progress`

- **#489 landed** (dccf0ff, refs #489). Live verification PASS on Target
  (4/0, 0 `TEST_` before and after). A real-index probe confirmed that the
  validate_only "would auto-fix" note names the same casting and typo fix
  the real run applies. Evidence: `evidence/live-488.md`, `live-489.md`.
  Report: `specs/arch-deepening-2026-12/reviews/cycle20-488-489-lex-verification.md`.
  #488 and #489 are closed.
- **Target had 0 entries** before and after the run, where cycle 19 saw
  252. Target is shared, and the count is informational. The invariant
  (zero `TEST_` headwords) held.
- **#489 QC PASS 90/100**, no P0/P1. Its four P2s are folded into #491's
  cycle 21 commit. Report: `specs/arch-deepening-2026-12/reviews/cycle20-489-lex-qc.md`.
- **#491 is committed locally** (870372b, worktree
  `.claude/worktrees/arch-1b-7-contract-cleanup`). Mock 6092 / 0 failed;
  the find_examples isolation bug is fixed. Criterion 2 is only partly met:
  host reads are patched at their owners instead of passed as a StaticHost,
  18 tests still force detector verdicts through `patch_preflight`, and
  `config_get` is still patched. The ticket body and ADR-0001 make this the
  ticket's core, so it is not deferred. Report:
  `specs/arch-deepening-2026-12/reviews/cycle20-491-lex-programmer.md`.
- **Cycle 21:** the same worktree finishes criterion 2 inside the ADR, folds
  in the #489 P2s, rebases and pushes `refs #491`.
- **Next pickup:** cycle 22 = live verification and QC of #491 in parallel,
  then close #491. After that comes the T040.9 review crew and the 1b
  approval.

### UPDATE 2026-12-08 -- arch-deepening cycle 19 synthesized: #488 verified PASS, QC CONDITIONAL 86/100 (evidence file only); #489 committed locally; cycle 20 = land #489, live evidence for #488+#489, QC #489, #491 in a worktree -- `in_progress`

- **#488 (3d74da3) verified PASS.** Live e2e 4/0 on Target (252 -> 252,
  0 `TEST_`); mock 6062 passed / 4 skipped / 0 failed over all 346 files;
  goldens and parity 230 x2; timing 0.68x-0.85x; all 5 retargeted test files
  went red under a production mutation. Report:
  `specs/arch-deepening-2026-12/reviews/cycle19-488-lex-verification.md`.
- **QC CONDITIONAL 86/100, no P0/P1.** The one condition is process: no
  `evidence/live-488.md` with run mode, command and pre/post field values.
  Cycle 20's live run writes it, and #488 closes with #489 after that run.
  The auto-fix safety property holds: an auto-fix can never reach a write
  run, and every fix re-runs the full gate chain. Report:
  `specs/arch-deepening-2026-12/reviews/cycle19-488-490-lex-qc.md`.
- **#489 committed locally** (8e21f36 in worktree
  `.claude/worktrees/arch-1b-5-vo-autofix`). validate_only now reports
  "would auto-fix: ..." on the casting and invalid_api_chain gates. Mock
  6037 passed + the 1 known failure. Report:
  `specs/arch-deepening-2026-12/reviews/cycle19-489-lex-programmer.md`.
- **Cycle 20:**
  - Group 1: the #489 programmer rewords the commit to `refs #489`, adds
    the QC P2-4/P2-5 comments, rebases and pushes.
  - Group 2, in parallel:
    - lex-verification in the primary checkout: live e2e on Target, a
      real-index validate_only-vs-run_module probe (read-only), evidence
      files, full non-flex suite, goldens x2. Closes #488 and #489 on PASS.
    - lex-qc of #489 (static).
    - #491 (contract + cleanup) in a new worktree, mock only, local commit
      only.
- **Next pickup:** synthesize cycle 20, push #491, run cycle 21 (live +
  full-suite verification of #491), then the T040.9 review crew and 1b
  approval.

### UPDATE 2026-12-08 -- arch-deepening cycle 18 synthesized: #488 landed (3d74da3, refs #488), #490 landed and closed (0177167); find_examples failure diagnosed; cycle 19 = verify + QC of #488/#490, #489 in a worktree -- `in_progress`

- **find_examples failure is a test-isolation bug, not environmental.**
  The test never loads the API index, so it only passes when an earlier test
  in the same process has called `kernel.set_api_index()`. Chunked suite runs
  break that order. Fix is test-side only and goes into #491's scope (its
  criterion is a green full suite). Report:
  `specs/arch-deepening-2026-12/reviews/cycle18-find-examples-lex-verification.md`.
- **#488 landed** (3d74da3, `refs #488`, still OPEN). Programmer live e2e
  4/0 on Target, 252 -> 252, 0 `TEST_`. The mock run predates two issue313
  fixes and 3 added tests, so cycle 19 re-runs it. Report:
  `specs/arch-deepening-2026-12/reviews/cycle18-488-lex-programmer.md`.
- **#490 landed and closed** (0177167). tests/evals only, no corpus change.
  Report: `specs/arch-deepening-2026-12/reviews/cycle18-490-lex-programmer.md`.
- **Cycle 19, in parallel:**
  - lex-verification of #488 in the primary checkout: live e2e on Target
    (P-A3 + P-A2) with `FLEXLIBS_REQUIRE_LIVE=1`, a fresh full non-flex
    suite in chunks under 4 minutes, goldens x2, timing, and a mutation
    spot-check of 5 retargeted test files.
  - lex-qc of #488 + #490 (static), focused on the auto-fix safety property
    (a fix can never reach or reclassify a write run).
  - #489 lex-programmer in worktree `.claude/worktrees/arch-1b-5-vo-autofix`,
    mock only, local commit only (no push until cycle 19 is synthesized).
- **Next pickup:** synthesize cycle 19. If #488 passes, close #488, then let
  #489 rebase and push, verify #489 (incl. the live validate_only test), then
  #491, then T040.9 review.

### UPDATE 2026-12-08 -- arch-deepening cycle 17 synthesized: #487 verified (PASS) and QC PASS 88/100; cycle 18 = find_examples diagnosis, then #488 + #490 in parallel -- `in_progress`

- **#487 (747ad35) is verified.** Report:
  `specs/arch-deepening-2026-12/reviews/cycle17-487-lex-verification.md`.
  - Live e2e on Target: 4 passed. 252 -> 252 entries, zero `TEST_`
    headwords before and after.
  - Mock suite: 6013 passed, 1 skipped, 1 failed. Goldens, parity and module
    tests: 197 passed, twice. Timing: plain 1.31x, auto-fix 0.98x / 1.10x.
- **QC: PASS 88/100, no P0 or P1.** Report:
  `specs/arch-deepening-2026-12/reviews/cycle17-487-lex-qc.md` (committed
  with this update). The P2s are routed:
  - P2-1 (the `stateless=` port), P2-2 (hvo/acf wording must match
    run_module's) and P2-6 (ADR phasing) go to #488.
  - P2-4 (the "changes nothing" test in write mode, cache check) goes to
    #489.
  - P2-3 (the `ReadOnlySession` docstring) and P2-5 (warn verdicts) go to
    #491.
- **The one mock failure is environmental.**
  `tests/test_find_examples_success_envelope.py` fails alone and at
  747ad35~1. Since 425959a, the only src change is 747ad35, and neither the
  test nor `tests/conftest.py` changed. It is diagnosed first in cycle 18. The
  bar for #488 is no new failures over 6013 passed + this one known failure.
- **Cycle 18:**
  - Group 1: lex-verification runs that one test in the primary checkout
    and records the error payload.
  - Group 2, in parallel:
    - #488: the write path, in the primary checkout. It is committed with
      `refs #488` and closed after cycle 19's verification.
    - #490: in a worktree, mock only, `tests/evals/` only.
- **Next pickup:** synthesize cycle 18, then run cycle 19: lex-verification
  (live + full suite) and lex-qc of #488 (and of #490 if it landed).

### UPDATE 2026-12-08 -- arch-deepening cycle 16 synthesized: #487 landed (747ad35) and T040.3c landed (062f315); cycle 17 = verification + QC of #487 -- `in_progress`

- **#487 (1b/3) landed as 747ad35 and is closed.** Its worktree is removed.
  - It adds `server/preflight/`, and validate_only now runs on it.
  - Before the rebase, the non-flex suite passed in parts: 6008 passed,
    0 failed. After the rebase, only targeted reruns were done.
  - Output drift to judge: checks[] order now follows gate order; the
    read-only hvo/acf notes lost their `[:5]` cap; the getall note wording
    changed.
  - Deferred to #488: per-outcome render, `request.auto_fix`, and the unused
    `per_operation_uow`.
  - Report: `specs/arch-deepening-2026-12/reviews/cycle14-487-lex-programmer.md`
    (committed with this update; the programmer left it untracked).
- **T040.3c (#492 QC P2 follow-up) landed as 062f315.** Mock: 22 passed,
  and 5 mutations were each caught. Live on Target: 4 passed, 0 skipped,
  252 -> 252 entries, zero `TEST_` headwords before and after.
- **Cycle 17 runs in parallel:**
  - lex-verification: import path check, full non-flex suite on the
    rebased HEAD in chunks under 4 minutes, goldens twice, live e2e on
    Target (P-A2 and the #492 fixture) with a residue check, timing.
  - lex-qc: a static review of 747ad35.
- **Next pickup:** synthesize cycle 17. If #487 is verified, #490 can be
  dispatched. #488 needs #487 and #492 (with T040.3c) verified first.

### UPDATE 2026-12-08 -- arch-deepening cycle 15 synthesized: #492 QC PASS (88/100); cycle 16 = #492 P2 follow-up while #487 is in flight -- `in_progress`

- **Cycle 15 QC of #492 (9d2a031): PASS, 88/100, no P0 or P1.**
  - The age guard is sound on a single machine: LCM stamps `DateCreated`
    with local `DateTime.Now`.
  - Report: `specs/arch-deepening-2026-12/reviews/cycle15-492-lex-qc.md`.
- **Cycle 16 (T040.3c): one lex-programmer fixes the QC P2s** (refs #492,
  which is closed). Test-only, same two files, primary checkout, live run on
  Target.
  - P2-1: raise the sweep age to 240 minutes and skip negative ages.
  - P2-2: put the seed write under the contention retry, and move the GUID
    asserts inside the `try`.
  - P2-3: add mock tests for the generated delete and scan code.
  - P2-4: retry the `before` read.
  - Drop the redundant message assertion.
  - P2-5 (scan cost) is deferred.
  - This does not overlap #487: its diff does not touch `tests/test_issue92_*`.
- **#487 is still in flight.** Its verification and QC are now cycle 17. That
  cycle's live e2e run on Target also re-verifies the T040.3c fixture.
- **Next pickup:** synthesize T040.3c. Then wait for #487.

### UPDATE 2026-12-08 -- arch-deepening cycle 14 partial: #492 landed (9d2a031); #487 still in flight; cycle 15 = QC of #492 only -- `in_progress`

- **#492 (1b/2b) landed as 9d2a031.** It touches two test files only:
  `tests/test_issue92_write_path_e2e.py` and the new
  `tests/test_issue92_fixture_helpers.py`.
  - Live on Target: 4 passed, 0 skipped. 252 entries and zero `TEST_`
    headwords before and after. The sweep found nothing eligible.
  - Mock: 19 passed.
  - Report: `specs/arch-deepening-2026-12/reviews/cycle14-492-lex-programmer.md`.
  - Unproven: the sweep's delete path was never run live, and the
    `DateCreated` vs `DateTime.Now` time basis was not cross-checked.
- **#487 is still running** in its worktree (mock only, full-suite chunks
  under 4 minutes). It pushes to main itself.
- **Cycle 15:** a lex-qc static review of #492, the only work that neither
  needs #487 nor touches its files.
- **Next pickup:** synthesize the #492 QC. Then wait for #487. Once #487
  lands, cycle 16 runs verification (full mock suite plus the live e2e file
  on Target, which covers P-A2 and re-verifies #492) and a QC of #487.

### UPDATE 2026-12-08 -- arch-deepening cycle 13 synthesized: 1b frontier verified (CONDITIONAL); #492 filed for QC P1; cycle 14 dispatches #487 + #492 -- `in_progress`

- **Cycle 13 (T040.3): PASS on verification, CONDITIONAL on QC (84/100).**
  There is no P0.
  - Live: the e2e file passed 4, skipped 0 on Target, with zero `TEST_`
    headwords before and after (252 entries both times).
  - Mock suite: 5929 passed, 0 failed (+98 from #485).
  - Goldens: 123 passed in each of two runs. The tree is clean.
  - Timing ratios are 1.2-1.5x under load, which is within the limits. The
    idle-machine re-measure was not done; this does not block.
  - Reports: `specs/arch-deepening-2026-12/reviews/cycle13-*.md`.
- **QC P1 goes to a new ticket, #492 (1b/2b).** This is the live e2e
  fixture hardening.
  - The count check (`count_after == count_before`) and the cleanup that
    runs only once break CAMPAIGN.md "Live-test assumptions".
  - #492 replaces the count check with GUID/uuid-absence checks.
  - It adds a cleanup retry, but only on contention.
  - It adds a session-start sweep of `TEST_seed_` entries, guarded by age
    (`DateCreated` older than about 30 minutes) so it never deletes a
    concurrent run's seed.
  - It is test-only and edits only the e2e file. It runs in the primary
    checkout, with a live run on Target.
  - It must land before #488's live gate. It is not folded into #487 or #488.
  - It is filed `needs-triage` under #484, following the #482 precedent for
    an in-item follow-up. It is in the gate log.
- **QC P2s:**
  - The multi-gate `passed` pin and the goldens import go to #487.
  - The golden-regeneration false green and the 2N golden runs go to #491.
  - The #474 stand-in assertion is accepted.
  - Each is recorded as a comment on its issue.
- **Correction to cycle 12's "next pickup":** #490 is blocked by #487, because
  it calls `preflight()`, which #487 creates. So it cannot run in parallel
  with #487.
- **Cycle 14 runs in parallel:**
  - #487 (module + validate_only), in the worktree
    `.claude/worktrees/arch-1b-3-preflight-module`, mock only;
  - #492, in the primary checkout, live on Target.
- **Next pickup:** cycle 15 verifies and QCs #487 and #492. Then #490 and
  #488 follow; #488 is the write path with the live gate.
- **Non-blocking user questions** are unchanged: a sandbox copy instead of
  the shared Target, pytest-randomly, and triage of #481/#483 (now also
  #492's label).

### UPDATE 2026-12-07 -- arch-deepening cycle 12 synthesized: #485 + #486 landed; Target found non-empty; cycle 13 verify + QC dispatched -- `in_progress`

- **#485 (1b/1) landed as 1df777a (closes #485). It is test-only.**
  - Parity now covers every Table A gate in both modes.
  - 26 byte-for-byte goldens, with no normalised fields.
  - Three isolated intended-change tests, for #487, #488 (D1) and #489.
  - `_load_server_module` moved into conftest.
  - Timing baseline: about 32-34 ms median, measured under load.
  - Every new pin was shown to fail when its expectation was altered. The
    full suite was not run.
  - The commit trailer says "Claude Sonnet 5.5". That is accepted; there
    will be no force-push.
- **#486 (1b/2, P-A3) landed as 3bc655b (closes #486).**
  - Gate 4 `unprotected_writes` rejects an unguarded `Senses.SetGloss` on a
    write run, and the gloss is unchanged on reopen.
  - Live file: 4 passed, 0 skipped.
  - The live-file P2s are closed. There are two deviations for QC to
    confirm: the `ILexEntry`/`ILexSense` cast on `project.Object`, and the
    #474 assertion, which uses `status == "validated"` because `run_mode`
    is not a response field.
- **Target is not empty: it has 252 entries.** The campaign had assumed 0
  since cycle 4, and the entries came from outside the campaign.
  - Other sessions held Target during #486. One refused cleanup left a
    `TEST_seed_` entry, which the programmer removed with a guarded,
    prefix-only delete.
  - The fixtures are relative (seeded by GUID, before == after), so they
    still hold.
  - New CAMPAIGN.md "Live-test assumptions": no test may assume an empty
    Target; the invariant is zero `TEST_` headwords, and the count is
    informational; `held_by_other` counts as contention, not failure.
  - tasks.md T010.6b now carries a dated correction.
  - Deferred P2 candidate: teardown cannot retry a refused cleanup. To be
    decided at cycle 13.
- **Cycle 13 (T040.3):**
  - lex-verification: full mock suite on `main` HEAD, a Target residue
    check, the live e2e file on Target, and a timing re-measure.
  - lex-qc on 1df777a and 3bc655b, in parallel.
- **Next pickup:** if cycle 13 passes, dispatch #487 (module + VO) and
  #490 (evals runner).
- **Non-blocking user questions:**
  - Should live gates use a tempdir sandbox copy instead of the shared
    Target? Principle II already allows Target.
  - pytest-randomly in the dev requirements.
  - Triage #481 and #483.

### UPDATE 2026-12-07 -- arch-deepening cycle 12: Wave 2 lane A (1b) opened; #485 + #486 dispatched -- `in_progress`

- **D0 met for 1b (T040).**
  - Grilled 2026-12-07; all 14 recommendations accepted.
  - Design-it-twice: a hybrid (ADR-0001), with D1 and D2 accepted.
  - Spec #484. Tickets #485-#491 are ready-for-agent.
  - Gate log row: 79a3c3b.
- **Cycle 12 dispatch: the frontier, #485 and #486, running in parallel.**
  - #486 (P-A3) is the live blocked-write test on Target. It runs in the
    primary checkout, unattended under Principle II.
  - #485 pins today's preflight behaviour; it is test-only. It runs in the
    worktree `.claude/worktrees/arch-1b-1-pin-preflight` and is mock-only.
  - Both land straight on `main`, one commit each, with `closes #N`.
- **Deferred 1a P2s split by file.** The live-file items go to #486; the
  parity-hygiene items and `_load_server_module` stay with #485. Recorded on
  both issues and in tasks.md T040.
- **Next pickup:** cycle 13 checks #485 and #486:
  - lex-verification runs the full mock suite on `main` and the live e2e
    file on Target, and re-measures the timing baseline on an idle machine;
  - lex-qc runs alongside it.
  Then #487 (module + validate_only) and #490 (evals runner) can be
  dispatched once #485 is on `main`.
- **Item 7 (T050)** still waits on the user's `/to-spec` and `/to-tickets`.
- Non-blocking: pytest-randomly in dev requirements; triage #481 and #483.

### UPDATE 2026-12-07 -- arch-deepening cycle 11 synthesized: T020 (2a) APPROVED, Wave 1 complete; follow-up #483 filed -- `needs_human`

- **Cycle 11 gate MET (T020.3d).**
  - fa1a90f (closes #482): `tests/conftest.py` sets
    `FLEXTOOLSMCP_NO_UPDATE_CHECK=1` for the whole suite, and
    test_update_check unsets it.
  - d721275 (refs #479): the site-1 nested `next_step` check.
  - Nothing under src/ changed.
  - lex-qc: 93/100 APPROVE, no P0 or P1.
  - Verification ran the cycle-10 seed-1111 order replayed, then module
    shuffles at seeds 1111 and 2222, one after another. Each run had
    5827 passed and 4 failed, and the 4 failures are exactly the #481
    allowlist.
  - No run had a tripwire error, and the real `update-check.json` mtime
    stayed at Dec 6 01:13 throughout.
  - The default-order full suite gave 5831 passed and 0 failed. The index
    guard is clean.
- **lex-verification's report file was never written.** lex-lead approved
  on the raw scratchpad run logs and recorded the exact summary lines in
  tasks.md T020.3d.
- **T020.4: APPROVED.** #478, #479, #480 and #482 are closed.
  - /code-review covered the cycle 8 diff.
  - The later test-only deltas got lex-qc reviews only. This is noted in
    tasks.md.
- **#483 filed** (needs-triage). It holds every deferred T020 P2:
  - A: 2a sweep items, including the cycle 11 site-1 independent-expectation
    P2.
  - B: #482 scope, the conftest `setdefault` P2. A pointer comment was added
    on #482.
  - C: the doc-only TOOL-CONTRACT note on non-"ok" success statuses. It
    qualifies for the fast path.
- **Wave 1 is complete** (T010, T020, T030).
- **Next pickup (needs the user):** grill item 1b (T040, preflight-module)
  with `/grill-with-docs`, then design-it-twice, `/to-spec` and
  `/to-tickets`. Item 7 (T050) still needs `/to-spec` and `/to-tickets`.
- D0 blocks every Wave 2 dispatch until those steps are done.
- Non-blocking: should pytest-randomly go into the dev requirements, and
  triage #481 and #483.

### UPDATE 2026-12-06 -- arch-deepening cycle 10 synthesized: tripwire hit traced to the update-check thread; cycle 11 fix dispatched -- `in_progress`

- **Cycle 10 gate NOT met (T020.3c).** lex-qc delta on 159e19b gave 91/100
  APPROVE, no P0 or P1. Verification: module alone 99 passed, 1 skipped.
  Seeds 1111 and 2222 failed only the 4 #481 allowlist tests. But seed 1111
  hit home_tripwire, and a solo rerun of the same order hit it again: the real
  `~/.flextoolsmcp/update-check.json` was rewritten.
- **Cause (lex-lead analysis).** `update_check.refresh_cache` resolves
  `Path.home()` twice, once on load and once on save, with a PyPI fetch of up
  to 3 s between them.
  - A daemon thread starts while a test redirects home. It loads from the
    empty tmp cache, finds it stale, and fetches. By the time it saves, the
    function-scoped monkeypatch has reverted, so it writes the real home.
  - The solo rerun proves the writer loaded from a redirected home. The real
    cache was 30 minutes old (fresh under the 24 h TTL), so a thread reading
    the real home would have written nothing.
  - Only two tests redirect home: the sweep's `isolated_home` and
    `test_recipe_cli.py:117`.
- **There is also a pre-existing hazard.** Any envelope-producing test, run
  while the real cache is stale, fetches from PyPI and writes the real home.
- **Decision: one suite-wide fix under a NEW issue, not a fix inside the
  sweep.** `tests/conftest.py` sets `FLEXTOOLSMCP_NO_UPDATE_CHECK=1` at session
  start, and `test_update_check`'s autouse fixture unsets it. The sweep and its
  tripwire stay as they are. QC P2 site-1 nested `next_step` folds into 2a
  (refs #479). The other two QC P2s go to the deferred-P2 follow-up.
- **Cycle 11 (T020.3d) dispatched.** lex-programmer files the issue and lands
  the fix. Then, in parallel: a lex-verification re-gate (seeds run one at a
  time, never at once) and a lex-qc delta.
- **Next pickup:** synthesize cycle 11; if it is green, the T020.4 approval
  and the deferred-P2 follow-up issue.

### UPDATE 2026-12-06 -- arch-deepening cycle 9 synthesized: no 2a leak, P1s fixed; cycle 10 re-gate dispatched -- `in_progress`

- **G1 bisect** (1742dad): PRE-EXISTING-ONLY, so 2a does not leak.
  - It ran a module-level shuffle at seeds 1111-4444. The canonical_intents
    and list_recipes x3 victims still fail with the sweep removed and at
    743581d. So do the item-level preflight_parity x4.
  - Polluters found: the poisoning test's kernel api_index, and local-recipe
    state. Filed as needs-triage #481; not a T020 blocker.
- **G2 P1 fixes** (159e19b, test-only, refs #479):
  - The home constants are now redirected, so the tripwire is a backstop.
  - The nested `error` extras are checked at both re-emit sites (red-first).
  - `assert_unchanged` takes a label.
  - `SUCCESS_CHECKED <= COLD_START_SAFE_TOOLS` is asserted.
  - Counts: module 99 passed, 1 skipped; full non-flex suite 5830 passed,
    0 failed.
  - The `server.sandbox.store` teardown is deferred to the T020 follow-up
    issue.
- **Cycle 10 (T020.3c) dispatched**: a lex-verification re-gate (module
  shuffle at seeds 1111 and 2222, module alone, index guard) and a lex-qc
  delta review of 159e19b. Failures on the #481 allowlist do not block. A
  home_tripwire hit or a 2a leak does.
- **Next pickup:** synthesize cycle 10, then the T020.4 approval and the
  follow-up issue for the deferred P2s. pytest-randomly is still an open,
  non-blocking user question. Grill queue: 1b next. Item 7 still awaits
  `/to-spec`.

### UPDATE 2026-12-03 -- arch-deepening cycle 8 synthesized: 2a landed, approval HELD -- `in_progress`

- **Landed and pushed:** 8d5a105 (#478), d45840d (#479), 2d78609 (#480, the
  resolve_property `status: "ok"` fix).
- **Gates:** QC 88/100 APPROVE, P2 only. Module alone: 97 passed, 0 xfailed.
  Index guard clean.
- **T020.4 HELD**, for two reasons:
  - Random-order failures: 5 with seed 1111 and 8 with seed 2222, all in
    preflight_parity, canonical_intents and list_recipes. They came from an
    ad-hoc item-level shuffle and are not bisected.
  - /code-review raised three P1s, all confirmed:
    - the home tripwire flakes when a live server writes there;
    - the extras in the nested `error` are unchecked at the re-emit sites;
    - `assert_unchanged` has the wrong label for 2 of its 3 callers.
- **Cycle 9 plan** (tasks.md T020.3b): bisect first, read-only, using a
  module-level shuffle, an order replay without the sweep module, and the
  pre-2a commit 743581d. The decision rule is fixed in advance. Then the
  test-only P1 fixes. Cycle 10 re-runs the gate, then T020.4.
- **User question (non-blocking):** should pytest-randomly go into the dev
  requirements? The cycle 7 and 8 plans assumed it was installed.
- **Next pickup:** dispatch cycle 9 as written in tasks.md T020.3b. Grill
  queue: 1b next. Item 7 still awaits `/to-spec`.

### UPDATE 2026-12-03 -- arch-deepening cycles 5-7: 1a and 4 APPROVED; 2a dispatched -- `in_progress`

- **1a (T010) and 4 (T030) are APPROVED.** Cycle 5 left both CONDITIONAL.
  Cycle 6 close-out commits fixed that: e6b7fb1 (1a: E225, parity-test
  session leak, TOOL-CONTRACT rows, CHANGELOG), dc62ea7 (4: `name_key` for
  non-wordform names, raw names in the ambiguity message) and 9b2036e (fast
  path: restored sticky auto-discovery docstring; the programmer report had
  wrongly said e6b7fb1 carried it). Verify PASS 6/6, mock 5731/3/0. #469-#477
  are closed; the item-4 worktree is removed.
- Routed to 1b, not fixed: the duplicated Gate 14-16 severity rule and its
  order drift, plus the 1a test P2s (tasks.md T010). Item-4 P2s go to 5 or a
  fast-path ticket.
- **Grills done 2026-12-03:** 2a (tickets #478, #479) and 7 (decisions in
  CAMPAIGN.md; no tickets yet).
- **2a (T020) dispatched in cycle 7.** It is test-only, so no production
  change. Work order: #478 isolated-index fixture + tripwire + error-path
  sweep, then #479 success path + structured output + parse_sandbox re-emit
  cases. Then lex-verification and lex-qc + /code-review. Direct to `main`.
- **Blocked on the user:** item 7 needs `/to-spec` then `/to-tickets` before
  any dispatch. Next grills, in order: 1b, 5, 8, 6, 3, 9, 2b.
- **Next pickup:** lex-lead synthesizes the cycle-7 reports
  (`specs/arch-deepening-2026-12/reviews/cycle7-*.md`).

### UPDATE 2026-12-03 -- arch-deepening cycle 4: wave 1 implementation dispatched -- `in_progress`

- **E1 and E2 are resolved.** `.venv` exists with pyflexicon 4.13.0, which is
  option (a). The lex-verification agent file now names the per-repo marker
  (`requires_flex` here).
- **1a (lane A, T010)** was grilled 2026-12-02. Its tickets are #469-#474.
  They run sequentially in the primary checkout, and each one commits and
  pushes straight to `main` with `closes #N`. Gate labels are pre-assigned:
  13 nested_unit_of_work, 14 hvo_literal, 15 raw_addcustomfield, 16 getall.
  #473 edits the existing Gates 6+7 block in place. After the tickets land,
  the live gate runs (`-m requires_flex`, `FLEXLIBS_REQUIRE_LIVE=1`), and
  then lex-qc and lex-domain review.
- **4 (lane C, T030)** was grilled 2026-12-03. Its tickets are #475-#477.
  They run in parallel with lane A, in the worktree
  `.claude/worktrees/arch-4-wordform-identity`, and push fast-forward to
  `main`. 4 is off the write path, so its gates are the mock suite and
  lex-qc.
- Reports are in `specs/arch-deepening-2026-12/reviews/cycle4-*.md`.
- **Next pickup:** lex-lead synthesizes the cycle-4 reports, then either
  approves T010/T030 or dispatches red-test-first fixes. After that, the
  next grill is 2a.

### 2026-12-02 -- architecture-deepening campaign (WAVE 0 DONE, cycle 3) -- superseded by the cycle-4 update above

Nine deepening candidates from the 2 Dec architecture review are one campaign.
Plan: `specs/arch-deepening-2026-12/CAMPAIGN.md`. Tasks: `tasks.md`. Machine
state: `.crew-handoff.json`. All three are in that dir. Wave 0 reports:
`reviews/cycle2-T00*.md`.

- **Wave 0 done and synthesized (cycle 3).** Every candidate was
  re-verified at `cdf1c83`. Nothing in the 92-commit delta fixed any of
  them, and none retires.
  - 1a: still the same 4 drift gates.
  - 2a: TEST-ONLY. It becomes a real-`call_tool` sweep test over every tool,
    and stays in wave 1 so it is in place before #8 changes a response
    shape.
  - 2b and #5: scope changed.
  - #7: both cycle-1 claims confirmed (latest-only derived files; no
    refresh lock).
  - #9: not done by #373.
  - The scope, file leases, and Gate log in CAMPAIGN.md are rewritten.
- **Live-gate gaps -> prerequisite tasks** P-A1..A4 and P-C1 (CAMPAIGN.md
  "Prerequisite tasks"). There is no live test for a filing write, a scan
  run, or validate_only. `test_issue130` is a static gate. **`test_issue92`
  skips silently under `FLEXLIBS_REQUIRE_LIVE=1` when
  `FLEXTOOLSMCP_E2E_SCRATCH_PROJECT` is unset, so today the live gate can
  pass with zero tests run.** P-A1 fixes this, and is fast-path eligible.
- **Blockers -- user action before ANY lex-programmer dispatch:**
  - **E1:** there is no `.venv`. `requirements.txt` allows pyflexicon
    4.13.1, but the index is 4.13.0. A fresh venv would make the first
    `APIIndex.load` rewrite the tracked `src/flextoolsmcp/index/**`, which is
    what happened in the T005 incident. Either build `.venv` with
    `pyflexicon==4.13.0` pinned (recommended), or regenerate the index at
    4.13.1 first.
  - **E2:** `~/.claude/agents/lex-verification.md` runs
    `-m requires_live_project`, but this repo's marker is `requires_flex`,
    so the agent's default live command selects zero tests. Fix the agent
    file, or rely on CAMPAIGN.md's explicit "Live-gate command" (lex-lead
    pastes it into every verification prompt).
- **Entry gate (D0) unchanged:** an item gets no implementation dispatch
  until it has been grilled, put through design-it-twice where required
  (1b/5/6/8), and ticketed `ready-for-agent`.
- **Next pickup:** run `/grill-with-docs` with the user on **1a**. First
  agenda item: T001's open undiscovered_entity row (execution.py:2877 vs
  :4983), which may be a fifth drift. Then Q2 and the evals
  `preflight_runner` question. Then `/to-spec` + `/to-tickets`. After 1a,
  the grill order is 4, 2a, 7, 1b, 5, then the wave-3+ items.

---

Active feature: **swahili-audit-2026-09 bugfix campaign** (cross-repo defect
follow-through from the live Claude-Swahili audit).
Spec: `specs/swahili-audit-2026-09/SPEC.md`.
Tasks + all durable crew state: `specs/swahili-audit-2026-09/tasks-bugfix-campaign.md`.
Branch: `feat/shared-mode-access` (shared with the feature below -- #96 is
shared-mode territory, so the campaign did not branch away).

Also active, same branch: **shared-mode-access** (let the user keep FLEx open).
Spec: `specs/_archive/shared-mode-access/spec.md`.
Issues: [#92](https://github.com/MattGyverLee/FlexToolsMCP/issues/92) (CP1 bug),
[#93](https://github.com/MattGyverLee/FlexToolsMCP/issues/93) (the feature).

**CP1 COMPLETE** on branch `feat/parser-check-cp1` (`988151d` "CP1 complete --
health parser block, grammar health tool, boundary regression", plus the
`3f9e7e2` follow-up): **parser-check** -- let the MCP run FLEx's parser so it
can verify its own grammar/lexicon edits.
*(The spurt-4 narrative further down this file predates that and still says
"next pickup is Phase 3" -- it is history, not the current state.)*
Spec: `specs/parser-check/SPEC.md` (REWRITTEN 2026-09-15 against the corrected
three-spine architecture; now **1925 lines**, 18 sections + new 10.2).
Plan artifacts: `specs/parser-check/{plan,research,data-model}.md` + `contracts/`.
Tasks: `specs/parser-check/tasks.md` -- **35 CP1 tasks, T001-T035**, reconciled
through cycle 6. **T001-T006 are `[x]`** (checkboxes owned by
`write-context.py --materialize`, not hand-ticked).
Crew reviews: `specs/parser-check/reviews/cycle{1..8}-*.md`.
Machine state: `specs/parser-check/.crew-handoff.json`.

**Now in planning: parser-check CP2** -- the read spine goes live.
Spec: `specs/parser-check-cp2/spec.md` (580 lines). Source:
`specs/parser-check/CP2-SPEC.md`. Machine state:
`specs/parser-check-cp2/.crew-handoff.json`.
Crew reviews: `specs/parser-check-cp2/reviews/cycle{1..3}-*.md`.
**Planning brief (read this first):**
`specs/parser-check-cp2/reviews/cycle1-synthesis.md`.

**CP2a is SPECCED, PLANNED and TASKED (31 tasks, T001-T031) and is HELD at
0/31 with `needs_human`.** The spurt-4 blocker (a second agent loop holding the
flexicon repo) has **CLEARED**, and the `feat/parser-check-cp2` branch has
already been cut there. A **different** blocker now stands: the campaign
driver's sessions have no permission to execute commands inside the flexicon
repo, and CP2a is ~30/31 a flexicon-repo checkpoint. See "spurt 5" below.

*(The paragraph below is history. Spurt 2's plan-step pickup was taken in
spurt 3; the plan and task list exist.)*
**CP2 spurt 2 (cycles 2-3) COMPLETE -- the spec amendments are applied and
verified. The spec is no longer factually false on any of the five blocking
points.**

**Spurts 1-4 COMPLETE (cycles 1-8). CP1 Phase 1 (Setup) and Phase 2
(Foundational) are done and green. Next pickup is Phase 3 / US1 -- the parser
spine preflight, starting at wave 1: T007, T008, T032 in parallel.**

### parser-check CP2 spurt 6 (cycle 6) -- CP2a IMPLEMENTATION STARTED, 5/31

**Phases 1 (Setup) and 2 (Foundational) are COMPLETE. Hard gate 1 is PASSED.**
T001, T002, T003, T004, T006 done. Next pickup is T005 (the tier A1
behavioural half, tests-first) and Wave 2's three read gaps.

**The gate result, which is the load-bearing finding of this spurt:**
`Reset()` and `IsUpToDate()` both exist on the real installed
`ParserCore.dll` 9.3.10.0 -- their first verification anywhere in either
repository. FR-043's reset-then-update reload (D-A5) is therefore bindable
as specified. Three details the facade depends on: `IsUpToDate()` returns
`bool` and takes no arguments, so currency is answered by *asking the
parser*, never from a local flag; `Reset()` returns `void`, not `bool`, so
the reload cannot report what it did and T019/A3.3 must witness the discard
another way; and both members are on `IParser`, not only on the concrete
`HCParser`, so binding through the interface is safe.

**The T001 baseline is clean** -- 1878 passed, 0 failed. There are no
pre-existing failures, so any later CP2a failure is CP2a's and may not be
recorded as inherited. Full suite after T003/T006: 1889 passed, 0 failed.

Evidence: `specs/parser-check-cp2/evidence/raw/baseline.md`,
`specs/parser-check-cp2/evidence/raw/tier-a2.md`.
flexicon commits: `fef690c` (T002), `4f2fac4` (T003), `18a293b` (T006), on
`feat/parser-check-cp2`, pushed.

**Not run via the campaign driver.** `run-campaign.ps1` cannot be launched
from inside a Claude Code auto-mode session -- spawning `claude -p` with
`bypassPermissions` is refused outright, and under `acceptEdits` the spurt
has no command execution in the flexicon repo, which is where 30 of CP2a's
31 tasks land. Spurt 5 proved that the expensive way. This spurt ran in the
main session instead.

### parser-check CP2 spurt 5 (cycle 5) -- HELD, `needs_human`

**0/31 CP2a tasks done, unchanged from spurt 4. Nothing was implemented, no
branch was cut, no FLEx project was opened, and not one file in the flexicon
repository was touched.** What this spurt actually produced is a corrected
picture of why CP2a is stopped, because the recorded reason was no longer the
real one.

**The spurt-4 blocker has CLEARED.** The `lcm-member-truth-sweep` loop that was
holding the flexicon repo has committed all of its in-flight work -- flexicon's
reflog runs through `c08ede4` ("docs(lcm-truth-sweep): record #332 and #333 for
the checkpoint-4 incidentals"), and the three uncommitted files the blocker
named landed as commits. `flexicon/.claude/ralph-loop.local.md` no longer
exists, so that loop is not armed.

**And `next_entry` step 2 is already done.** `feat/parser-check-cp2` exists in
the flexicon repo at `c08ede4`, byte-identical to `main`, carrying zero
commits, and `flexicon/.git/HEAD` points at it. **Do not cut it again.**

**But a different, harder blocker now stands, and it is the one that stopped
this spurt.** This session could not execute *any* command scoped to the
flexicon repo -- `git -C <flexicon> status --short`, the same command with the
sandbox override, and `cd <flexicon> && python -c ...` were all auto-denied
("requires approval, and this session has no approval surface"). Commands
inside *this* repo ran fine. `--add-dir` (added for CP2 in `0363fe2`) grants
file read/write in a directory; it does **not** grant Bash execution scoped to
it.

That is fatal to CP2a specifically, and it dies at the first task. **T001 is a
prescribed `python -m pytest -m "not requires_live_project" -q` run with cwd
inside the flexicon repo.** That is not a stylistic preference. The Flexicon
Constitution (`flexicon/.specify/memory/constitution.md:35-39`) makes that
exact string "the required test invocation, which every brief must quote
explicitly", prohibits `pytest --ignore=tests/contract` at `:41-44` as "a
live-write command wearing the costume of a scoping flag", and at `:114-117`
states a change **may not be reported complete** until that invocation has been
run and its full counts quoted. With no ability to run it, **no CP2a task can
be completed as defined** -- not T001, and not any task after it. 30 of the 31
tasks land in flexicon; `T029` is the only one that lands here, and it is a
Phase 4 task presupposing the rest.

**Writing flexicon code anyway was considered and rejected.** File writes there
may well have been permitted. Taking them would have left unrunnable,
unverifiable, uncommittable edits in a second repository's working tree -- a
Principle I/IV violation, and a re-creation of the exact cross-session
tree-contamination hazard that produced the spurt-4 blocker in the first place.

**The same denial also stopped the spurt from committing itself.** `git add -A`
was refused in *this* repo too, so three files are **uncommitted working-tree
changes** on `feat/parser-check-cp1` at close: this `STATUS.md`,
`specs/parser-check-cp2/.crew-handoff.json`, and the new
`specs/parser-check-cp2/reviews/cycle5-explore-taskrefs.md`. They are complete
and internally consistent -- **commit them as-is; they are not partial work.**
A dirty tree here is the spurt's own output, not someone else's leftovers.

**Remediation is configuration, not design.** `scripts/ralph/run-campaign.ps1:37`
defaults `-PermissionMode` to `bypassPermissions`; this spurt plainly did not
run with those effective permissions. Re-launch at that default, or add Bash
allow rules covering `git -C D:/Github/_Projects/_LEX/flexicon *`, plain
`git add`/`git commit`/`git push`, and the tasks.md "Required invocation"
pytest command; or run CP2a interactively. Nothing needs rework; no CP2a task
was started.

**Salvaged work -- the one piece of CP2a de-risking that needed no command
execution.** tasks.md cites roughly forty concrete `path:line` templates and
anchors in the flexicon tree, and flexicon has taken a number of commits since
tasks.md was written. A read-only lane audited every citation against the
current tree: `specs/parser-check-cp2/reviews/cycle5-explore-taskrefs.md`.
**Read it before implementing any task that cites a line number** -- copying a
template that does not say what it was believed to say is this campaign's
documented recurring failure (issues #36, #39, #40, and D-A8's reasoning in
T008).

It found three load-bearing defects, **none of them yet applied to tasks.md**:

- **T007 cites a template that does not show what T007 says to copy.** The task
  requires `@wrap_enumerable` stacked above `@OperationsMethod` and names
  `LexSenseOperations.GetSemanticDomains` as the template -- but that method
  carries `@OperationsMethod` **alone**. An implementer copying it faithfully
  drops the very requirement the task sets. Cite
  `AllomorphOperations.py:102-104` instead.
- **T009's file already exists, and it is a write class.**
  `flexicon/code/Lexicon/MSAOperations.py` is 1230 lines of
  `CreateStem`/`CreateInflAff`/`RemoveOrphaned`/`ChangeAffixVariant` with no
  read accessor. T009 reads as if it creates the module; it must instead add a
  read accessor to an existing write-capable class -- so its deliverable is
  **not** read-only-by-construction the way `flexicon/code/Parser/` is, and
  nothing in T010/T011's read-only framing may be inherited by association.
- **T013's justification citation is false.** `_op_aliases.py:6-8` never
  mentions service facades, `POS`, `MSA`, `Discourse` or `ProjectSettings`.
  Decision D-A3 (singular `project.Parser`) is still **right**; only its cited
  evidence is wrong. The real evidence is `_op_aliases.py:79-84` plus
  `FLExProject.py:1622`, `:1649`, `:2212`, `:2787`, `:2916`.

The reassuring half is worth recording too: 24 of ~30 citations are exact, and
**every ratchet and registry citation is line-accurate** -- precisely the ones
whose wrongness would have surfaced late and expensively. `version` is still
exactly `"4.8.0"`, so T023's bump target holds.

**What this spurt could NOT confirm:** that flexicon's *working tree* is clean.
That needs `git status`, which was denied. Its commits landed and its loop file
is gone, but cleanliness is inferred, not proven -- and three interactive
flexicon sessions were idle on this machine during the spurt, one of which is
the likely author of the branch cut. T001's baseline is only meaningful over a
clean tree, so the next session runs `git status --short` there first and
treats a dirty tree as a stop, not a nuisance.

**One caution to carry.** The truth-sweep campaign is *quiescent, not
finished*: `flexicon/specs/lcm-member-truth-sweep/.crew-handoff.json` still
reads `status: in_progress` with checkpoints 5-8 outstanding. Because
flexicon's HEAD was moved to `feat/parser-check-cp2`, a naive resume of *that*
campaign would now commit its work onto CP2a's branch. Whoever resumes either
campaign must check out the right branch first.

### parser-check CP2 spurt 2 (cycles 2-3) -- CLOSED

**Purpose: make the spec true before anything is planned against it.** Spurt 1
found the CP2 spec factually false in five blocking places; this spurt fixed
them. Cycle 2 applied the twelve amendments from section 6 of the synthesis
brief (`lex-doc` on `specs/parser-check-cp2/spec.md`, `lex-archivist` on
`specs/parser-check/CP2-SPEC.md`), with `lex-qc` and a context lane checking the
result. Cycle 3 closed the four defects that check found. Nothing was
implemented; no FLEx project was opened; no write occurred; no branch was cut.

**The five blocking amendments, all verified landed by the lead's own reads:**

- **E1 -- index path + bridge artifact.** `CP2-SPEC.md:56-57` and `:197-198` now
  name the real root `src/flextoolsmcp/index/python/` and, crucially, the
  version-locked sibling `flexicon_lcm_bridge_v4.9.0.json`. The spec previously
  named a path that does not exist and never mentioned the bridge at all --
  shipping only the api file would have silently dropped the bridge for 4.9.0.
- **E2 -- FR-043 reload binding.** `spec.md:382-388` now states the discard as
  *two obligations in sequence* (reset, then reload) and says in terms that a
  reload request issued alone is conditional and fails silently. The rationale
  at `:611-616` cites `ParserWorker.ReloadGrammarAndLexicon()`. `CP2-SPEC.md:94`
  maps `Reload()` to `Reset()` then `Update()` with the footnote at `:97-101`.
  The bare-`Update()` binding is gone from both documents.
- **E3 -- FR-041/SC-016.** The two probes are now described as *different and
  overlapping in both directions* rather than one being simply larger
  (`spec.md:372`, `:484`, `:579`). `parser_probe.py` stays untouched.
- **E7 -- `parse_morph_unresolved` gains `resolved_to`.** This is the amendment
  that took two cycles. All three documents now agree on the parent spec's
  five-field order -- `morph`, `position`, `resolved_to`, `candidates`, `hint`:
  `SPEC.md:1987`, `CP2-SPEC.md` section 7 (with the enum footnoted as
  `none | ambiguous | no_msa`), and `spec.md` FR-037 at `:352-354`. The
  four-field drift is fully retired.
- **E8 / E12.** `flextools_parse_status` returns a success envelope on terminal
  stages (`spec.md:331-343`); the user's D-00 ordering is recorded as **Decision
  D4** at `:642`, with FR-011 and the Schedule risk (`:699`) pointing at it.

**The cycle-3 correction worth remembering.** Cycle 2's pass left FR-011 reading
as though the 4.9.0 *release* were the gate that permits assistant-side work. It
is not -- the gate is D4's **evidence** requirement ("Part A **proven**", not
"Part A released"), which is the whole point of the CP2a/CP2a-bridge seam.
`spec.md:255-261` now separates the two: the release's existence and version
alignment are a *precondition*, the evidence gate is what permits. Getting this
backwards would have re-created the exact posture D-00 exists to prevent.

**`.spec-context.json` correctly left alone by cycle 3.** Its titles are
truncated at 180 characters; both cycle-3 edits fall past that point, so the
materialized file needed no regeneration. Verified against the diff.

**Still open, not blocking the plan step:** escalations E-B (does the maintainer
accept that `flextools_parse_status` never returns an error envelope for a
terminal run? -- flag at plan review, cheap to reverse), E-C (the 4.9.0 tag push
and `gh release create` are maintainer acts; the loop hands off rather than
tagging), and E-D (proving FR-043's *stale* half needs a live FLEx write; CP2a
proves it offline against a stubbed change listener, CP2b must stop
`needs_human` for the live proof).

**Machine state at close:** no FLEx project opened, no FLEx write at any point in
this spurt. Static analysis and file reads only. Nothing to restore.

### parser-check CP2 spurt 1 (cycle 1) -- CLOSED

**Purpose: ground the plan in evidence rather than guesses.** Five recon lanes in
parallel -- two `Explore` (MCP side, flexicon side), `lex-domain` (LCM +
FieldWorks source), `lex-archivist` (CP1 carry-overs), `lex-doc` (contract fit).
All five reports plus the synthesis are in
`specs/parser-check-cp2/reviews/cycle1-*.md`. Nothing was implemented; no FLEx
project was opened; no write occurred.

**The finding that paid for the spurt.** `lex-domain` partially refuted FR-043.
`HCParser.Update()` is itself conditional --
`if (m_changeListener.Reset() || m_forceUpdate) LoadParser();` -- so the spec's
`Reload() -> Update()` binding does **not** unconditionally discard the held
grammar. FieldWorks' own force-reload path is `Reset()` **then** `Update()`.
Bound as specced, `Reload()` would not fail, raise or log; it would silently
serve the next parse from the stale grammar the caller believes it just
discarded -- a confidently wrong answer about someone's grammar, which is the
exact failure class the spec names as its top correctness risk.

**User decision, authoritative, taken on seeing that finding:** *"Refuted by LCM
reality? yes, this is exactly why I expected flexicon to be extended before
making changes to the MCP."* Part A (flexicon) is a **hard predecessor phase,
extended and proven before any MCP-side change** -- not interleaved work, and
not a preference available for trade. Recorded as D-00 in the brief; spec
amendment E12 writes it into `spec.md` as a new Decision D4.

**That resolves the decomposition question. CP2 splits three ways:**
- **CP2a** -- flexicon 4.9.0 (`project.Parser` facade + lazy probe, `GetGenres`,
  `GetOwningEntry`, MSA reads, `"parser"` CAPABILITIES token, four ratchets,
  release cut). ~13 files, flexicon repo only.
- **CP2a-bridge** -- `pyflexicon>=4.9.0,<5` floor + refreshed index artifacts in
  this repo. ~4 files, after the tag. Named separately so it cannot be used as a
  precedent for starting CP2b early.
- **CP2b** -- MCP tools + the job runner. ~17 files.

The seam is at **"Part A proven", not "Part A released"** -- placing it at
"released" would let the facade be tagged and published with `Reload()` bound
wrong. The brief's section 7.5 defines proof as a four-tier evidence gate (A1
offline, A2 reflective/no project, A3 live read-only on
`IndonesianHC-Complete`, A4 deferred), because all four flexicon ratchets are
structural and **every one of them would have passed the wrong binding**.

**Other load-bearing findings** (full detail in the brief and the handoff json):
- **There is no job/queue/worker/run-record machinery anywhere in this repo.**
  US4 extends nothing -- 100% net-new. Closest structural precedent for the run
  record is `skeleton_storage.py:43-50`.
- **The Verbatim Constraint index path does not exist**, and the sibling
  `flexicon_lcm_bridge_v<ver>.json` is version-locked to the flexicon version
  (`server.py:665`, consumed by `handlers/equivalence.py:64`) and unmentioned by
  the spec -- shipping only the api file silently removes the bridge for 4.9.0.
- `Reset()`/`IsUpToDate()` are missing from `parser_probe.py`'s member set, but
  FR-041/SC-016 forbid touching that file. Resolved without breaking either:
  each check probes what its own surface binds, so the requirement lands on the
  new flexicon-side probe.
- FR-017's no-XCore guarantee rests on lazy per-type binding, **not** on absence
  of a reference (`ParserCore.csproj` does reference xCore). The test must assert
  loaded assemblies after a real parse, in a child process -- CP1's in-process
  spies structurally cannot see a CLR assembly load.
- `parse_morph_unresolved` field-count drift (4 vs 5) resolved toward the parent
  spec's five, keeping `resolved_to`.
- FR-040: the three grammar lints are **deferred again** to CP3 and recorded --
  `GrammarHealthChecker` is absent outright from the installed HermitCrab
  3.8.2.0, so "fold in" meant writing them from scratch.

**Ledger:** 21 items -- 1 authoritative (the user's), 16 decided by the lead, 3
escalations still open (E-B parse_status envelope shape, E-C who pushes the tag,
E-D proving FR-043's stale half needs a project write). **12 spec amendments are
required before planning**, five of them blocking because the spec is factually
false or unsatisfiable as written.

**Next pickup:** cycle 2, one `lex-doc` task applying those twelve amendments,
then `/speckit.companion.plan` for **CP2a only**. Do not plan CP2b yet -- its
shape depends on what Part A's surface turns out to be, and planning it now
recreates the exact posture D-00 exists to prevent. Cut
`feat/parser-check-cp2` before the first CP2a implementation task (the
amendment pass touches `specs/` only). `lex-simplify` enters only when CP2b's
runner design exists.

**Crew note worth carrying:** `Explore` and `lex-domain` have no write tool --
they return reports inline and the main session persists them. Only `lex-doc`,
`lex-archivist`, `lex-programmer`, `lex-simplify` and `lex-lead` can write
files. Factor that into every dispatch plan.

### parser-check spurt 4 (cycles 7-8) -- CLOSED

**First implementation spurt of the feature, and the first to run on a branch:
`feat/parser-check-cp1`, cut from `a44ddee` on main.** lex-programmer's usual
commit-direct-to-main convention was suspended for the duration; no specialist
committed, and the whole spurt lands as one commit on the branch.

**Cycle 7 -- CP1 Phase 1 + Phase 2, four tasks, file-disjoint by design.**

- **T001/T002 (Setup).** New `src/flextoolsmcp/server/scan/` package (empty but
  for its docstring -- it is the home for `grammar_scan_module.py`, which
  arrives at T019 and runs in the FLExTools subprocess, never in the MCP server
  process), plus `tests/fixtures/parser_check.py` carrying the three shared CP1
  fixture groups (fake ParserCore member sets, `ParserParameters` XML variants,
  LCM grammar-object stubs). No `pyproject.toml` edit was needed --
  `[tool.setuptools.packages.find] where=["src"]` auto-discovers any directory
  with an `__init__.py`.
  - **Machine-specific trap worth remembering:** the fixtures are imported as
    `from fixtures.parser_check import ...`, **not** `tests.fixtures...`,
    because on this machine `import tests` resolves to an unrelated repo
    (`d:\github\word2html\pub\tests\__init__.py`) that shadows a local `tests`
    namespace package outright. The bare form matches pytest's rootdir sys.path
    insertion and needs no `__init__.py` anywhere, consistent with the existing
    tree.
  - The `ParserParameters` XML shape is **illustrative, not sourced**: no
    FieldWorks checkout is configured in `.env`, so it was modelled on the one
    fragment SPEC.md:1493 quotes. Only the HC / XAmple / corrupt-reads-as-XAmple
    distinction is contractually load-bearing at CP1, not the tag names. The
    fixture docstring says so.

- **T003 (the four detail models).** `ParserEngineMismatchDetail`,
  `ParserCoreMissingDetail`, `ParserAgentMissingDetail`,
  `ParserToolMissingDetail` added to `response_models.py`, each `extra="forbid"`
  with a `Literal` discriminator and field names verbatim from
  `contracts/error-codes.md`. The closed enums (`signal`, `component`,
  `probe_source`, `agent_name`) are `Literal`s, unwidened.
  - The load-bearing part landed: **all four joined the `AnyDetail` Union**
    (`response_models.py:445-448`). `validate_detail()` builds
    `TypeAdapter(Annotated[AnyDetail, Field(discriminator="error_code")])` at
    call time, so a model outside the Union is invisible to the shared validator
    no matter how correct it is.
  - The hand-maintained "18" count turned out to live in **three** places in
    that file, not the two the task named -- the module docstring's arithmetic
    breakdown, the section comment above the Union (line 423), and
    `validate_detail()`'s docstring. All now 22; `grep -n "18"` on the file
    returns zero hits.

- **T004/T005 (contract + changelog).** Four rows added to
  `docs/TOOL-CONTRACT.md`'s error-code table and its count bumped 18 -> 22, plus
  a "Tool contract" entry under `[Unreleased]`. The four codes are **additive**:
  the contract stays at `tool-responses/1.0` and no existing response shape
  moves.

- **T006 (envelope test).** `tests/test_parser_error_models.py`, 21 tests,
  asserting contract-example round-trips, unknown-field rejection and
  closed-enum rejection (including case variants -- these are case-sensitive
  contract values) **through `validate_detail()`**, checking the specific model
  class comes back per discriminator. That last assertion is precisely what
  would have failed had a model been left out of the Union.

**Cycle 8 -- one real divergence, found in lead review, not by either author.**

`docs/TOOL-CONTRACT.md:95` states *"All detail fields are optional unless
noted"*, and T004's rows noted nothing -- but T003 had made 12 fields across the
four models **required with no default**. A client building a
`parser_core_missing` payload from the published table would omit
`missing_members` and hit a `ValidationError` the doc says cannot happen. Two
agents, each correct in isolation, neither able to see the other.

Resolved **spec-faithfully**: `contracts/error-codes.md` marks only
`detected_version`, `lcmodel_install_path` and `load_error` as "or null", so the
models were right and the documentation was wrong. The models were left
untouched and the four rows now carry inline required markers in the notation
this table already used for `project_locked`'s `guidance` (required string) --
no new notation, no legend, no new column. lex-doc re-derived every
required/optional call from `response_models.py` line by line before editing and
found no disagreement.

The matching test gap closed too: a published contract claim with nothing
pinning it is what drifts. 18 parametrized tests now assert that omitting each
required field raises, **and** the positive counterpart -- that omitting each
genuinely optional field still validates and returns `None`, which is the half
that catches over-tightening.

**Gates at close.** Full suite **1437 passed / 8 skipped** (1419 at the cycle-7
baseline, 1398 before the spurt), `ruff` clean on every new and changed file,
`validate_detail()` round-trips all four codes to the correct model class. No P0
or P1 open. Per-task journaling for T001-T006 is written to
`.spec-context.events.jsonl` and materialized, which is also what flipped the six
`tasks.md` checkboxes -- **the script owns those boxes; do not hand-tick them.**

**Deliberately NOT done:** `.claude/settings.json` is excluded from the spurt
commit (already dirty before the spurt began, unrelated to CP1). The
`.spec-context.json` `implement` step is **left unopened** -- Phase 3 is where
implementation proper begins, so the next spurt opens it rather than this one
back-dating it.

**Machine state at close:** no FLEx writes at any point, and none possible --
every CP1 deliverable here is `READ_ONLY_SAFE`, no `LcmCache` is opened, no
grammar loaded, nothing parsed. Nothing to restore.

### parser-check spurt 2 (cycles 3-4) -- CLOSED

**Cycle 3** ran a four-way parallel review of the rewritten spec (explore,
domain, author, programmer) and produced 9 concrete spec edits. **Cycle 4** ran
two tasks in parallel:

- **lex-doc applied all 9 edits** to SPEC.md -- sections 5.4, 5.5, 5.6, 12.3,
  14, 17, plus a new **10.2 `flextools_health` parser block**. One sub-item was
  correctly *not* applied: EDIT 9's "retire the ParserPriority question" had no
  SPEC.md target (the question lived only in `.crew-handoff.json`, and 5.6
  already answers it inline). It is now marked RESOLVED in the handoff json.
- **lex-programmer landed the feature's FIRST CODE.**
  `get_resolved_fieldworks_dir()` added to
  `src/flextoolsmcp/server/versioning.py` (thin wrapper over
  `locate_liblcm_dll()`, returns `.parent` or `None`), and
  `diagnostic_health._build_fieldworks_block()` switched onto it. New
  `tests/test_versioning.py` (4 tests). `pytest tests/test_versioning.py
  tests/test_flextools_health.py -q` -> **16 passed, 0 failed**. This exists so
  the upcoming parser probe binds to the *same* FieldWorks install
  `diagnostic_health` already resolved. `diagnostic_health.py`'s "pure
  composition, no new detection logic" docstring contract is preserved.

**TWO NEW DOMAIN FINDINGS -- confirmed against liblcm/FieldWorks source twice
(crew, then independently re-read by the lead), and NOT yet in SPEC.md. Folding
them in is the first task of spurt 3.**

1. **The G3 oracle is weaker than the spec assumes.** `ParseFiler.cs:302-320`
   (`SetUnsuccessfulParseEvals`) writes a **human** approval on the user's
   behalf -- `m_userAgent.SetEvaluation(analysis, Opinions.approves)` at :311,
   under the comment "ensure that used analyses have a user evaluation" -- for
   any analysis occurring in a segment, **before** the noopinion/delete check at
   :313-318. The lead's re-read found this is *broader* than first reported: it
   is called on **both** result branches (`:231` error, `:238` success) for every
   wordform whose checksum changed, so it is not a failure-path quirk. So
   `HumanApprovedAnalyses` means "a human approved this, **OR** it was in a text
   when the parser last ran." Every G3 tier reading human approval as human
   judgement is affected. **Protective corollary:** in-segment analyses are
   thereby shielded from the non-undoable delete, so P0-1's deletion set is
   narrower than specced -- it is "user-noopinion **AND** not referenced by any
   segment", and the `single_probe_note`'s bare user-noopinion count would
   over-project deletions.
2. **The HermitCrab agent is not bootstrapped.**
   `BootstrapNewLanguageProject.cs:140-165` (`SetupAgents`) creates exactly three
   agents -- DefUser, XAmpleParser, Computer -- and **not** HermitCrab. But
   `LangProject.DefaultParserAgent` (`OverridesLangProj.cs:218-231`) calls
   `ICmAgentRepository.GetObject(kguidAgentHermitCrabParser)` when
   `ActiveParser == "HC"`, and its own XML doc comment at :216 declares
   `<exception cref="KeyNotFoundException"/>` -- the throw is documented
   behaviour. On a project that has never run HC this may throw, which would
   surface as a **crash rather than a clean `parser_*` refusal**. That makes it a
   CP1/CP2 precondition. Still open for live verification: whether a migration or
   lazy path creates the agent elsewhere (not confirmable from source alone).

**Parked, not dropped:** the maintainer ruled the "could the MCP propose
analyses as its own `ICmAgent`?" question **out of scope** for this spec; it is
recorded with its verified LCM grounding in `docs/TODO.md`.

**Known lint, NOT spurt fallout:** Pyright flags `versioning.py:59` returning
`tuple[int, ...]` against a declared `Tuple[int, int, int]`. Pre-existing.

Decisions recorded in SPEC.md section 2:
- **S2 retired** -- LCM's `IStText.UniqueWordforms()` already does the interlinear
  walk. Genre->text selection (6.1) and the sandbox word list (6.2) survive.
- **S5 replaced** with a per-mode statement; mode 1 (filing) is APPROVED, fully
  gated -- mandatory backup, deletion projection in the confirmation,
  refuse-to-file on an unclean grammar load, no unattended batch.
- **S9 placement = SPLIT** -- read-only `project.Parser` facade in flexicon;
  filing plus the confirmation/backup ladder stays in the MCP.

Two P0s carry into implementation: filing can permanently delete never-reviewed
analyses (non-undoable), and the HC loader exposes no clean success signal, so a
grammar can silently shrink on load. Both are specced in section 12.

Still open for validation (not blockers): the refuse-to-file gate's baseline
comparison (12.3), and `GenerateHCConfig.exe`'s behaviour against the copied
project -- an unverified link, not a demonstrated leak.
Two crew cycles re-grounded the spec against FieldWorks source. The architecture
changed underneath it: the spec assumed one mechanism (export a HermitCrab config,
run the standalone `hc` CLI); the real design is three spines --
in-process read-only (`HCParser(cache)`, provably cannot reach a write type),
in-process write (`ParseFiler`, non-undoable, ladder-gated), and the export/CLI
sandbox (verified to have no path back into the live database). That maps onto the
maintainer's own confidence gradient: rehearse in the sandbox, hypothesis-test
live read-only, commit only when confident.

Three decisions are the maintainer's, and nothing should be rewritten before they
land: retire settled point **S2** (the custom interlinear walk -- LCM's
`IStText.UniqueWordforms()` already does it); replace settled point **S5**
("parsing is read-only, always" -- dead, mode 1 writes) with a per-mode statement;
and **placement** (the crew recommends a read-only `project.Parser` facade in
flexicon with filing and the write ladder staying in the MCP -- a cross-repo call).

A late maintainer correction added a correctness rule the design did not have:
**never infer parseability from database state.** `IWfiAnalysis` records are the
record of work already done (parser runs and hand-interlinearization), not a
statement about what the grammar accepts -- so a project never parsed live looks
100% unparsed while possibly being 100% parseable. "Which words fail" is
answerable only by running the parser, never by querying analyses. That also
gives the feature its organising frame: two orthogonal axes, *does it file?* and
*whose grammar?* -- discovery is non-filing against the live grammar, the sandbox
is non-filing against an edited exported grammar, mode 1 is filing against the
live grammar, and filing from a sandbox parse is semantically incoherent rather
than merely unbuilt.

Two P0s must survive into whatever gets written: a mode-1 pass against a broken
grammar can permanently DELETE never-human-reviewed analyses (`ParseFiler` resets
parser opinion on every analysis, then deletes where parser and user both hold
`noopinion`), and the HC loader offers no clean success signal, so the
refuse-to-file gate has to read a temp XML side file.

Paused (not abandoned): **diagnostic-report**, which is green through CP3 and
whose next pickup is CP4 (docs + demo). Its section is retained below.

### parser-check spurt 3 (cycles 5-6) -- CLOSED

Spurt 3 opened by folding both confirmed spurt-2 domain findings into SPEC.md
(commits `a1bc9ca`..`186c8d1`), then ran `/speckit-plan` and `/speckit-tasks`
and put the resulting **tasks.md** through a full crew review.

- **Cycle 5** ran a four-way parallel review of the generated 28-task tasks.md
  (`lex-domain`, `lex-programmer`, `lex-qc`, `lex-author`). The lead reconciled
  the four reports into **15 edits (E1-E15)**, including seven new tasks.
- **Cycle 6** had `lex-doc` apply all 15. **None skipped.** tasks.md is now
  **35 tasks, T001-T035, 245 lines**. New tasks sit at their *dependency*
  position, not appended, and `T001`-`T028` keep their IDs -- external references
  point at them.

**What the 15 edits actually bought (the ones worth remembering):**

- **E3/E15 -- the subprocess seam is now a decision, not an assumption.** New
  `T029` must answer whether the generated-module interpreter can import
  `flextoolsmcp.server.scan.*` directly. `handle_run_module` is one ~1800-line
  function that ast-parses caller `code` **as a string** and splices it into a
  literal template (`execution.py:~4172`), so research D1's claim that the
  existing preflight/casting validators would "cover" a module living at
  `server/scan/grammar_scan_module.py` is **not achievable as scoped**. T029
  records the verdict and corrects D1; `T030` then builds whichever seam it
  chose. The scan itself was split T019 (phonology, ungated) -> T034
  (morphology) -> T035 (rule ordering), strictly ordered on the one file.
- **E4 -- the four new detail models must join the `AnyDetail` Union**
  (`response_models.py:364-382`), or `validate_detail()`'s discriminated
  `TypeAdapter` never sees them. `T006` now asserts *through* `validate_detail()`,
  not against the bare model class. Hand-maintained count 18 -> 22 in three
  places.
- **E6 -- the no-scalar-score guarantee got structural teeth.** A denylist alone
  is bypassed by synonym, so `T017` now defines `GrammarHealthFinding` as a
  closed `extra="forbid"` model with exactly six keys, and `T014` asserts that
  allowlist, adds order-invariance (same checks, permuted count magnitudes,
  byte-identical ordering) and a positive `measured` phrasing template.
- **E11 -- the optional-slot claim is gone from all three places it appeared.**
  Row 1 counts every zero-surface `IMoForm` **unconditionally**; the slot ->
  `Affixes` -> MSA -> owning entry -> `AlternateFormsOS` walk is deferred
  because the allomorph -> owning-entry hop is a known flexicon read gap already
  tasked flexicon-first under S9.
- **E1 -- the `"***"` trap.** The scan reads LCM directly, so it does **not** get
  Flexicon's Operations-layer `"***"` -> `""` normalization. Emptiness predicate
  is `form in (None, "", "***")`, with a regression test.
- **E14 -- SPEC 10.1 prose leak.** Nulling `tool` was not enough for the
  `write: unavailable`/`read: ready` rung: its action text still named
  `flextools_try_word` in prose, and that tool does not exist until CP2.

**Lead verification of the applied file (done, not delegated).** Both invariants
the edit set had to re-serialize hold:

- **File-disjointness.** No `[P]`-tagged pair shares a file anywhere in the 35
  tasks. The two re-serialized chains are correct: `research.md` is written by
  `T032` (Phase 3 W1) and then by `T016` -> `T031` -> `T029` strictly ordered
  (Phase 4 W2), none of that chain `[P]`; `grammar_scan_module.py` is written by
  `T019` -> `T034` -> `T035`, with only T019 `[P]` and only against a wave whose
  other members own different files.
- **The three-place E11 edit landed in all three places** -- T034's scan wording
  (plus an explicit "`measured`/`evidence_basis` must not claim slot-conditioning
  until that lands" guard), T015's row-1 bullet, and Phase 4's Independent-test
  paragraph ("unconditional on position, since slot-reachability walking is
  deferred").

**Three P2 nits found in verification, deliberately NOT fixed this spurt** (none
blocks starting CP1):

1. tasks.md's closing **file-sharing invariant** paragraph lists the `research.md`
   writers as `T016`/`T031`/`T029` and omits `T032`, which is `[P]`-tagged and
   writes the same file. It is genuinely safe -- T032 lands a whole phase earlier
   -- but that safety rests on phase ordering the paragraph never states. One
   clause fixes it.
2. **`T015` no longer asserts the behaviour it used to mis-assert.** E11 correctly
   deleted the slot-reachability claim but left the row-1 bullet silent, so
   "counts unconditionally" now lives only in T034's prose with no test behind
   it. Add a positive assertion: a zero-surface `IMoForm` reachable from no
   optional slot is still counted.
3. **`objects[]` item shape is unspecified.** `T017` closes the *Finding* model at
   six keys, but the Phase 4 independent test expects `goto_url`s, which can only
   live inside `objects[]` items -- a model no task defines. Since `T014` asserts
   "no severity proxy **at any nesting level**" and that `objects[]` is never
   magnitude-sorted, the item model should be closed the same way.

**One author-voice judgment call flagged by lex-doc:** E14's literal CP1
replacement string ("filing unavailable; the read spine above already confirms
whether the grammar loads") is new prose the doc agent authored -- no source
document proposed exact wording. Reword freely if a different phrasing is
preferred; the only hard constraint is that it name no tool.

**Nothing was committed during cycles 5-6** -- tasks.md, the plan artifacts and
all six crew reports were uncommitted working-tree changes at spurt close.
`.spec-context.json` still reads `currentStep: tasks`, and its `coverage` map and
`step_summaries.tasks` ("28 tasks") are **stale against the 35-task file** --
T029-T035 appear in no coverage row. Refreshing that map is the first small chore
of spurt 4.

**Machine state at close:** no FLEx writes and no live-LCM access of any kind
this spurt -- planning and document edits only. Nothing to restore.

## Active campaign: swahili-audit-2026-09 bugfix

**CP-A -- data integrity: CLOSED GREEN (2026-09-06, spurt 1, cycles 1-2).**

Commits on `feat/shared-mode-access`: `cb3f1b8` (#103, closes it),
`0c9a59b` (#96 MCP-side halves), `8f72b9f` (contract drift found by QC),
`80630d8` (report). Suite **1052 passed / 4 skipped**. QC: no P0. Verification:
PASS on both code commits, non-live claims only.

- **#103 (hvo instability) is FIXED.** The GUID round-trip already shipped in
  flexicon -- `FLExProject.Object(hvoOrGuid)` accepts `str`/`System.Guid`
  (`FLExProject.py:3212-3226`) -- so no flexicon change was needed, only
  advertising it. Added the primer/tool-description warning plus a preflight gate:
  a bare int literal in an `*_or_hvo` position WARNS on read-only runs and HARD
  BLOCKS write runs (`hvo_literal_write_risk`, error codes 17 -> 18). QC ran 20
  adversarial snippets against the live index and could not construct a realistic
  false positive.
- **#96 (read-after-write staleness) root cause is CONFIRMED, and the bug is NOT
  fixed.** It is worse than filed: a non-master peer's commit lands only in the
  in-memory shared commit log, `.fwdata` advances only when the master writes, and
  a fresh open reads `.fwdata` and NEVER replays commit-log records. So a fresh
  read-only session **structurally cannot** see a peer's write, and the staleness
  window is **unbounded**, not 18 seconds -- the master's `SaveOnIdle` guards are
  human-gated. Full citations: `specs/swahili-audit-2026-09/reviews/bugfix-cycle1-explore-96.md`.
  Consequence for docs: never promise a safe read-back interval; there is no N
  that is safe.
- Two MCP-side halves of #96 fixed in `0c9a59b`: teardown commit failures no
  longer report success under a bare `except: pass`, and the generated runner now
  passes `ui=HeadlessLcmUI()` -- previously it passed no `ui=` at all, so a
  `ConflictingSave()` in a headless subprocess was a modal dialog, i.e. a hang.

**Scope note:** flexicon #254 (`GetMorphType` returns the allomorph) was
reassigned OUTSIDE this crew mid-spurt. The flexicon repo is under an advisory
file lock; this crew must not edit it. Cross-repo findings are recorded in the
tasks file rather than actioned.

**CP-B + CP-C -- CLOSED GREEN (2026-09-07, spurt 2, cycles 3-6).**

Commits: `b5f41d8` (casting gate: read-only severity downgrade for #40, plus
branch-aware variable typing for #97 Bug 2), `cea0ca6` (#100 `access_path` +
#101 non-ICmPossibility warning), `aba84d8` (primer + teardown test),
`d1f30da` (`validate_only` alignment + resolver hardening), `a1f6897` (the
cycle-4 P1 pair), `ffd4bf4` (primer scoping), `1e30148` (lexical-scope candidate
map + unblinded Tier-1 evals), plus report commits and `69626b9` (CLAUDE.md Quick
Start: three commands referenced paths that no longer exist, and "17 error codes"
was 18).

Final gate state: suite **1121 passed / 4 skipped**, eval corpus **35 passed / 2
skipped**. Verification PASS on every commit; QC no P0 across three passes.

- **#40 / #97 Bug 2 (the casting gate) is fixed.** Read-only runs no longer
  hard-reject on warning-tier casting issues; write runs still reject at every
  severity; detection and reporting are fully intact. Branch-aware variable typing
  eliminated #97 Bug 2's false positives (4/4 -> 0/4). Two P1s were found and
  closed along the way, both instances of one root defect -- the typo detector's
  inputs and the casting gate's inputs were not the same set. The most dangerous
  was a FALSE-NEGATIVE regression: the new resolver silently stopped reporting real
  typos in three code shapes on both read-only and write runs.
- **#97 Bug 1 is REPAIRED in spurt 3 (`6e35204` + `97bd304`) -- but #97 ITSELF IS
  STILL OPEN.** See the CP-D section below. Do NOT report #97 as resolved: only the
  user closes issues.
- **#100 / #101 are fixed.** `access_path` now records the real `project.X` facade
  path, and the load-bearing half was the read path -- `_build_entity_import` had
  four call sites that ignored the index entirely. #101 uses a curated set of the
  three trap types; `IMoMorphType`, which genuinely IS an `ICmPossibility`, is
  explicitly not flagged. #100 is DORMANT until someone runs an index refresh,
  which is entangled with the undecided v4.4.1 deletion below.

**CP-D -- B-3 (#97 Bug 1) + carried P2s: CLOSED GREEN (2026-09-07, spurt 3,
cycles 7-9).**

Commits: `6e35204` (the B-3 fix), `71576a6` (D-2 mtime flake), `ce267e0` (D-3
no-op), `97bd304` (the cycle-8 gate's P0 + four findings), plus report commits
`eb66ac4`, `c6cbd25`, `4b43688`. Final gate state: suite **1133 passed / 4
skipped / 12 subtests**, eval corpus **35 passed / 2 skipped**, casting
regression set **111 passed**. Verification PASS on all four CP-D commits; the
cycle-9 re-gate returned **no P0**.

- **#97 Bug 1 is FIXED, and the diagnosis in the issue was wrong.** The defect was
  never the ranking. `_pick_cast_interface` already returned `None` on genuine
  ambiguity by design, for a reason recorded on-record at
  `validators.py:3324-3337` (the Dennis cascade-failure pattern: a
  confidently-wrong rewrite is worse than no rewrite). The single leak was the
  `fix` f-string at the old `validators.py:4090`, which took `defined_on[0]`
  directly and therefore printed a confident "Cast x to Y" naming an arbitrary
  interface **right next to a `cast_interface: null`** on the same payload. The
  LLM reads the prose, not the null. `fix` now reuses the resolved interface, and
  ambiguous cases emit a two-tier candidates-with-uncertainty message: 2-6
  candidates are listed with an explicit "alphabetical, not ranked, do not pick
  the first" warning; **more than 6 candidates emits no interface names at all**,
  because a 4-of-36 alphabetical slice is uninformative and used to lead with
  `ICmAgent` for `Name` -- the exact wrong pairing #97 cited. Behavior is
  message-only: severity, `cast_interface`, `rewrite`, `imports_needed` and
  `available_on` are byte-identical, and all four accept/reject quadrants were
  re-verified.
- **#97 IS NOT CLOSED.** Bug 1 is repaired; the issue stays open (only the user
  closes issues).
- **D-2 (the versioning-cache flake) is fixed test-side, and it exposed a real
  production defect -- see the blocker below.** The flake was reproduced for the
  first time (5/40 and 1/40 in true isolation) and is 0/40 after pinning explicit
  directory mtimes via `os.utime`. `versioning.py` was deliberately NOT patched.
- **D-3 (the eighth import-advertising surface) is a confirmed no-op.** All 43
  `KNOWN_OPERATIONS` members are genuinely top-level importable from flexicon
  4.5.2 (re-confirmed independently by both gates), so `handlers/api.py:689-692`
  was left unchanged behind a documented no-op plus a tripwire proven real, not
  tautological (21/21 hazardous enrollments fail, benign control passes).
- **Process note worth keeping.** The cycle-8 gate caught a P0 contract drift at
  `docs/TOOL-CONTRACT.md:209-211`, which still described the `defined_on[0]`
  behavior and called Bug 1 "not yet repaired". Cycle 7's consumer audit had
  certified that exact file clean, because it grepped for the OUTPUT shape
  (`fix`, `Cast `) and missed the backticked MECHANISM name (`defined_on[0]`).
  This was the campaign's third contract-drift incident. **Audit for mechanism
  names, not just output shapes.**

### Next pickup -- spurt 4

No checkpoint is blocked by us. The carried P2/P3 list is in
`specs/swahili-audit-2026-09/tasks-bugfix-campaign.md` under "CP-D carryover".
Two items there need a USER DECISION before the crew can act (see BLOCKERS
below): the versioning stale-read race and the still-unrestarted MCP server.
(The `cast_to_concrete` phantom remedy was struck 2026-09-07 -- resolved by
`1f8e90b` / issues #112, #113; see item 5.) The #96 live repro remains available only
after the user restarts the MCP server.

### NEW BLOCKERS from spurt 3 -- one needs the user, neither is code
<!-- Was "both need the user"; item 5 struck 2026-09-07 as already resolved. -->


4. **A real latent production defect in the index cache, measured twice by two
   independent methods.** `versioning._dir_state_token`
   (`versioning.py:277-295`) keys the file-discovery cache on bare
   `index_dir.stat().st_mtime`, used at `versioning.py:323` and `:357`. Its
   docstring claims entry creation bumps directory mtime "on both Windows and
   POSIX, which is exactly the 'index changed' signal we need" -- true, but
   insufficient: the failure mode is mtime *resolution*, not whether mtime
   updates. Verification measured **13.3% (40/300)** stale results using the real
   production functions with no test help, with perfect mtime/staleness
   correlation; QC separately measured **29% (58/200)** of rapid double-writes
   leaving `st_mtime` unchanged. The race is REAL but NARROW -- in-process refresh
   clears the cache explicitly (`server.py:351`), so only out-of-band writers are
   exposed and it self-heals on the next directory change. `versioning.py` was
   left untouched on purpose, docstring included: correcting the docstring to
   admit a 13% race without either a fix or an issue to link would be worse than
   bundling both. **Needs: a design call (listing hash vs. write counter vs.
   bypass-cache-on-miss) and authorization to file.**
5. ~~**A phantom remedy advertised in five places.**
   `CastingOperations.cast_to_concrete` is advertised to users in FIVE locations
   (including `handlers/discovery.py:163`) but was proven **NONEXISTENT** in
   flexicon 4.5.2.~~ -- **RESOLVED; superseded by this file's own later entry.**
   The CP-D framing conflated two symbols with different statuses, and the real
   defect was fixed and filed in `1f8e90b` as issues **#112** and **#113**. No
   authorization is outstanding. Re-verified 2026-09-07 against the current tree:
   `CastingOperations` has **zero** occurrences in `src/` or `docs/` (the phantom
   Symbol A is gone), and every surviving advertisement -- `handlers/api.py:1621,1636`,
   `handlers/discovery.py:163,169`, `validators.py:3642,3927`,
   `templates/00-FLAVOR-GUIDE.md:110,167` -- names the correct
   `flexicon.code.lcm_casting` path. Symbol B is real and unary:
   `from flexicon.code.lcm_casting import cast_to_concrete` imports cleanly with
   signature `(obj)` (`flexicon/code/lcm_casting.py:408`). Caveat: verified against
   the sibling checkout on `main` (`7e0fdf2`), which is past the 4.5.2 release;
   `cast_to_concrete` predates the `flexlibs2 -> flexicon` rename (`9b82ffaf`),
   so it is long-standing rather than newly added.

### BLOCKERS -- all three need the user

1. **#96 live repro.** Authorized in principle for project `Target`, but
   preconditions unmet: `Target` has `projectSharing="false"` (so the write would
   be refused by the #93 gate, reproducing nothing) and is not open in FLEx. Needs
   authorization to flip `projectSharing` and to park FLEx on a non-editing view.
2. **CP-B's read-only casting-severity downgrade.** It lets previously-rejected
   scripts execute, so it is the user's call. Recommendation is with them.
3. **Filing the new liblcm bug.** `XMLBackendProvider.WriteCommitWork:518-527`
   returns without writing when the file changed underneath it, but
   `SharedXMLBackendProvider.WriteCommitWork:499` sets `FileGeneration`
   unconditionally afterwards -- metadata claims a flush that never happened.
   Confirmed in source; filing needs authorization.

## Active feature: shared-mode-access

**CP1 -- Fix the write path; delete undo: CODE COMPLETE, STATIC GATES GREEN,
NOT MERGEABLE YET (2026-08-14, spurt 1, cycles 1-3).**

Commits on `feat/shared-mode-access`: `8a4fae5` (the CP1 fix, closes #92 --
`d17105f` amended to carry the pattern audit) and `af79d81` (review trail +
SPEC Section 8). `main` is unmoved at `b8533f0`.

All six CP1 line-items (T1.1-T1.6) landed: `undoable=False` hardcoded at the
generated `OpenProject` call, the `undoable` session flag and its plumbing
removed, `flextools_undo_last_operation` and the whole dead Feature-3 undo
machinery deleted, the false "can reverse them across MCP sessions" warning
and the `undo_available`/`redo_available` fields removed, success no longer
reported over a run that emitted `report.Error`, and the end-to-end write
test added (`tests/test_issue92_write_path_e2e.py`, `requires_flex`).

Gate results:

- **Verification PASS** (cycle 2) -- `python -m pytest -q`: **961 passed, 3
  skipped**; `python scripts/validate_integrity.py all`: all 5 checks passed,
  21 tools.
- **QC 92/100 APPROVE** (cycle 3 re-review, was 75/100 FIX ISSUES in cycle 2).
  The cycle-2 pattern-audit gate **P0 block is cleared** and the cycle-2 **P1
  is RESOLVED**.
- **Domain** (cycle 2) -- CP1's semantics are correct as written; the only ask
  was a caller-facing retry note, now captured as **T6.7** under CP6.
- **Scope-creep check PASS** -- QC could not run `git diff` itself (no Bash in
  its tool grant), so the orchestrator executed it: `git diff d17105f 8a4fae5
  --stat` touches `tests/test_v1_3_0_upgrade.py` only (1 file, +14/-5), and
  the same diff scoped to `-- src/` is **empty**. Zero production files were
  touched by the amend. Recorded as a clearly-separated addendum in
  `specs/_archive/shared-mode-access/reviews/cycle3-qc.md`.

**CP1 is verified STATIC-ONLY.** Every green gate above is the test suite and
static review. The one gate that actually proves #92 is fixed -- driving a real
write against a real FieldWorks project -- has **not** been run, because it
needs a live FLEx target and the user's authorization. See the blocker below.

**CP1 pattern audit (from `8a4fae5`'s commit body):** no HIGH siblings. One
**[MED]** -- `src/flextoolsmcp/server/handlers/execution.py:326`, the
`"liblcm"` API-mode `OpenProject(self, projectName, writeEnabled=False)` stub
ignores `writeEnabled` and has no `undoable` param at all. It is dead today
(`_get_api_mode_imports()` has zero callers in `src/`), but it is the same bug
shape lying dormant: if rewired, CP1's hardcoded `undoable=False` call site
would `TypeError` against it. Left unfixed as out of CP1 scope. Two **[LOW]**
siblings (a safe-direction `modifyAllowed=False` default whose sole call site
always passes explicitly, and a flexicon index docstring that already
self-documents an identical landmine) are FYI only.

**Deferred -- NOW FILED as [#119](https://github.com/MattGyverLee/FlexToolsMCP/issues/119)**
(2026-09-08, SPEC.md Section 8): pre-existing P2 --
`docs/TOOL-CONTRACT.md:13-26` claims all success responses carry
`_contract`/`status`/`op_id`, but `run_module`'s raw success dict never does.
Verified at `execution.py:4723`: it returns `execution_result` verbatim and
never passes through `build_response_with_context()`, the sole `_contract`
stamper. Predates CP1.

**CP2-CP6 are UNSTARTED.** No access probe, no read-only-always-works path, no
shared-mode writes, no close-FLEx gate, no docs. CP1 was specced to ship
standalone and it does -- but only once the live check passes.

> **CORRECTION (2026-09-06, recorded at the bugfix campaign's CP-A close).** The
> paragraph above is STALE. Commits have since landed on this branch for CP2
> (`39d1caf`, access probe -- detection only) and CP4 (`6dc459a` + `4b70f74` +
> `db52c3a`, shared-peer write path with live evidence). Do not reason about merge
> scope from the "CP2-CP6 UNSTARTED" claim; reconcile this section against
> `git log origin/main..HEAD` first. The CP1 live-write blocker below is unaffected
> and still stands.

### MERGE READINESS (asked by the user, answered 2026-09-06; reconciled 2026-09-07): READY

The branch is 50+ commits ahead of `origin/main` and unpushed; re-derive the
exact count with `git rev-list --count origin/main..HEAD` rather than
trusting a recorded figure (the earlier "10" and "48" figures both went
stale within a day). The four items that previously blocked a merge are now
resolved or explicitly deferred by the user:

1. ~~**The CP1 live write check for #92 has still never been run**~~ -- **CLEARED
   2026-09-07.** The check was run with the user's explicit authorization and
   **BOTH legs PASSED**. See "RESOLVED -- the CP1 live write check" below. This
   was the binding blocker; it no longer blocks.
2. ~~**This section is stale**~~ -- **RECONCILED 2026-09-07** (this pass):
   commit count, index-migration status, and the spec-artifact call below are
   all re-derived against the current tree rather than carried forward from
   2026-09-06.
3. ~~**The flexicon 4.4.1 -> 4.5.2 index migration is uncommitted and
   undecided**~~ -- **DEFERRED 2026-09-07 by explicit user decision** ("We'll
   build new indexes before the next release"). The working tree was reverted
   to the committed v4.4.1 state (`common_patterns_flexicon-v4.4.1.json`,
   `python/flexicon_api_v4.4.1.json`, `python/flexicon_lcm_bridge_v4.4.1.json`,
   `liblcm/liblcm_api_v11.0.0.json`, `reverse_mapping_liblcm-v11.0.0.json`);
   `scripts/validate_integrity.py all` still PASSES against the committed
   v4.4.1 index even though the installed flexicon runtime is 4.5.2. The
   v4.5.2 artifacts (3 files) were preserved, untracked, outside the repo at
   `C:\Users\thoua\AppData\Local\Temp\claude\d--Github--Projects--LEX-FlexToolsMCP\6c4256f8-2cb3-439f-98c3-883ed21d18f5\scratchpad\index-migration-deferred\`
   for deliberate regeneration before the next release -- nothing from this
   migration is committed on this branch.
4. ~~**Two prior-session spec artifacts await a keep-or-drop call**~~ --
   **RESOLVED**: the user delegated the call, the lead ruled KEEP, and
   `specs/swahili-audit-2026-09/reviews/cycle1-domain.md` and
   `cycle1-explore-nullmorph.md` are committed this cycle.

Safe on merge -- CORRECTED (cycle 12 adjudication, see
`specs/swahili-audit-2026-09/reviews/cycle12-adjudication.md`): the "FOUR
closing-keyword mentions across THREE commits" claim above was itself
stale. A full re-scan of `origin/main..HEAD` found FIVE closing-keyword
mentions across FIVE commits, targeting THREE distinct issue numbers:
`97bd304`'s body ("(closes #97 Bug 1)"), `6e35204`'s body ("closes #97 Bug
1"), `cb3f1b8`'s subject ("(closes #103)"), `250469c`'s body ("closes #103",
quoting cb3f1b8), and `69e0260`'s body ("residual of closed #74"). GitHub
parses closing keywords anywhere in a commit message, not just the first
one, so a merge to `main` will auto-close #97, #103, and re-trigger a close
action on #74. The `69e0260`/#74 mention is a no-op: issue 74 is already
CLOSED going into the merge, so it is expected to remain CLOSED and
untouched in substance -- see the adjudication doc for the full four-ground
ruling. #103's close is expected and accepted -- this document's own "#103
genuinely is fixed" finding stands. #97 is NOT resolved (only Bug 1 of #97
is; Bug 2's ranking fix is deliberately deferred as B-3) and must be
REOPENED immediately after the merge lands. Nothing in range auto-closes
#96, #40, #100 or #101 -- those four remain open by design.

### RESOLVED -- the CP1 live write check (2026-09-07): BOTH LEGS PASS

**This no longer blocks a merge.** Run 2026-09-07 with the user's explicit
authorization ("go. mutating Sena is fine"), FLEx closed:

```
FLEXTOOLSMCP_E2E_SCRATCH_PROJECT="Sena 3"
pytest tests/test_issue92_write_path_e2e.py -m requires_flex -v
-> test_setgloss_persists_across_close_and_reopen              PASSED
-> test_applysyncableproperties_persists_across_close_and_reopen PASSED
   2 passed in 29.71s
```

Independent disk-level confirmation, not just the tests' own assertions: the
marker `cp1-asp-3e1d2c0a` appears twice in `Sena 3.fwdata` (the `Definition`
and `ScientificName` writes), file mtime 2026-09-07 12:33:28, size grown
55989135 -> 55989325 bytes. So the multi-mutation path reached DISK, which is
the whole point of the check.

Two corrections to what this section used to say:

- **The scratch project cannot be `Target`.** A first run against `Target`
  failed both legs with `IndexError: list index out of range` at
  `entry = entries[0]`. `Target` has **0 LexEntry and 0 LexSense records**
  (verified directly in its `.fwdata`); so does `GT038 NKP2 Throwaway`. Neither
  can host this test. `Sena 3` has 1464 entries / 1728 senses. Note the
  campaign handoff's `target_preconditions: MET` was about **#96** and does not
  extend to #92.
- **The "gap to close by hand" below is stale.** Both legs are automated now --
  `test_applysyncableproperties_persists_across_close_and_reopen` exists and
  covers the multi-mutation `TypeError` path alongside the simple-setter
  `InvalidOperationException` path. There is no manual leg; the single pytest
  command above is the whole of SPEC Verification step 1.

Incidental evidence from the failed `Target` run, still worth keeping: the
session opened with `writeEnabled=True with an explicit undoable=False` and
preflight passed at `tier=none`, i.e. CP1's hardcoded fix was demonstrably
live in the running code even before the passing run.

The original blocker text follows, kept for the procedure and the rationale.

---

**(HISTORICAL)** Do not merge `feat/shared-mode-access` to `main` until this passes. CP1 is
a write-path fix whose entire point is that writes reach disk; every test that
currently passes stubs `run_script_async`, which is exactly why the original
#92 breakage survived 27 `write_enabled: true` runs undetected. A static-only
green board cannot close this bug.

SPEC.md Verification step 1: with **FLEx closed**, `run_module` a `SetGloss`
**and** an `ApplySyncableProperties` against a disposable scratch project, then
reopen and confirm both persisted.

The automated half (`SetGloss`) is written and skips by default:

```
set FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=<disposable-project-name>
pytest tests/test_issue92_write_path_e2e.py -m requires_flex -v
```

- The project must be **disposable**, must have at least one entry with at
  least one sense, and must not be open in FLEx.
- **Pass looks like:** `test_setgloss_persists_across_close_and_reopen` PASSES.
  It drives the real `flextools_run_module` handler (not a stub), sets a gloss
  to a unique marker, closes the project, reopens it, and asserts the marker
  survived the round trip. A pre-CP1 build fails this.
- **Gap to close by hand:** the test file covers **`SetGloss` only**. The
  `ApplySyncableProperties` leg of Verification step 1 has no automated
  coverage yet -- run it manually against the same scratch project, or add a
  second case to that file, before calling step 1 done.

This is a live, mutating operation against a real FieldWorks project. The crew
will not run it unattended; only the user authorizes it.

## Next pickup -- shared-mode-access

> **SUPERSEDED 2026-09-08 (cycle 8).** This section is a historical record of the
> CP1 hand-off. The live authority is the final section of this file,
> "shared-mode-access (#93) -- spurt 5 CLOSED GREEN (cycle 8)", plus
> `specs/_archive/shared-mode-access/.crew-handoff.json`.

1. ~~User runs the CP1 live write check above and reports the result.~~ **DONE
   2026-09-07 -- PASSED (both legs, against `Sena 3`). See the RESOLVED section
   above.** The remaining merge blockers are the index migration, the
   `cycle1-*.md` keep-or-drop call, and the stale-section reconciliation --
   none of which are live-verification items.
2. On pass: merge CP1 to `main` closing #92, then start **CP2 -- access probe**
   (`project_access.py`, `read_lock_holder`, `probe_project_access`), which is
   new detection with no behavior change.
3. On fail: reopen CP1 with the live failure output; do not proceed to CP2.

## Where we are (paused feature: diagnostic-report)

**CP1 -- Foundation: COMPLETE and green (2026-07-13).** All six checklist items
landed; both cycle-2 P1s resolved (`save_store` fail-open fixed in cycle 3;
casting-recurrence heuristic deferred into CP2 and now closed there). See
`specs/diagnostic-report/tasks.md` CP1 checkpoint for detail.

**CP2 -- Reconstruction + normalization: COMPLETE and green (2026-07-13, spurt 2,
cycles 4-6).**

All six CP2 line-items landed: slice reconstruction, rotation stitching,
`MAX_REPORT_OPS` summarize-not-drop, path-scoped machine-hygiene normalization,
report rendering, and casting-recurrence signature precision. Gate results:

- **Verification PASS.** Full suite **511 passed / 0 failed** (+1 from the 510
  baseline, no regressions). All six spec section-12 Reconstruction clauses are
  test-backed; zero forbidden imports.
- **Domain E2 privacy gate PASS** -- home-dir / OS-username substitution is
  anchored on path-shaped tokens only, never a document-wide username
  find/replace.
- **Cycle-2 casting-recurrence P1 CLOSED** -- real `casting_signature` threaded
  into the JSONL schema; recurrence keys on it, not the bare code.
- **Cycle-6 post-auto-fix stale-`issues` P1 FIXED + verified.** Cycle 5 found
  that `handlers/execution.py` left `issues` bound to the pre-auto-fix casting
  set after the Issue #46 auto-fix reran `detect_casting_needs`, so a partial
  auto-fix reported the stale (resolved+residual) set instead of only the
  residual issue. Fixed by re-deriving `issues` right after the post-fix
  `casting_check` reassignment; regression test
  `test_partial_auto_fix_reports_only_residual_casting_issue` confirmed failing
  pre-fix and passing post-fix. See `reviews/cycle5-*` and `reviews/cycle6-*`.

**CP2 carryover (P2, non-blocking):** two P2s deferred to harden during CP3 --
`reconstruct.py` mismatched-`End` silent truncation, and `render.py`
`_CODE_STOP_MARKERS` substring false-positive.

**CP3 -- Surface + transport + guard: COMPLETE and green (2026-07-13, spurt 3,
cycles 7-9; commit e5ef733).**

All five CP3 line-items landed and are green: `flextools_prepare_report` tool,
the `diagnostic_report` advisory block on `RunModuleSuccess`, the three
transports (`gh` CLI / prefilled issue URL / `mailto:`), the
`likely_contains_lexical_data` code-shape flag, and the two-layer
no-transmission guard. Cycle-8 gates:

- **Verification PASS.** Full suite **577 passed / 0 failed** (511 + 66 new,
  matches exactly, no regressions). Two-layer no-transmission guard confirmed
  (static AST ban unconditional across all socket import styles; dynamic layer
  drives all three transports with zero invocations, exactly one write each).
- **QC 92/100 APPROVE, 0 P0 / 0 P1.** Fail-open contract on
  `build_advisory_for_success_close` verified total. Five P2s recorded as CP3
  carryover in `tasks.md`.
- **Domain 4/5 code-pass.** Items 1-4 pass (sensitivity-by-shape, path-scoped
  normalization, structural never-auto-send, preview fidelity). Item 5 was the
  abandoned-turn auto-offer gap below; now accepted as scope (documented v1
  limitation), which `tasks.md` renders as 5/5 accepted-scope.

**CP3 BLOCKER RESOLVED -- maintainer decision: option (c) (2026-07-13, cycle-9
doc pass).** Domain item 5 (the `diagnostic_report` auto-offer attaches only at a
same-turn `ok` close, so a reportably-failed-then-**abandoned** turn never
auto-offers -- the canonical unreported-inconsistency case from §1) is **not a
code defect**; it is the trigger-timing consequence of maintainer-resolved Q5
(advisory on `RunModuleSuccess` only). The maintainer chose **option (c): accept
it as a documented v1 limitation**, with recovery via the explicit
`flextools_prepare_report` tool (plus Claude proactively offering it on an
un-actioned reportable failure). Documented in **SPEC.md §6.5/§10** and
`tasks.md` CP3; a future revisit is tracked in
[issue #72](https://github.com/MattGyverLee/FlexToolsMCP/issues/72). Q5 itself is
unchanged -- option (c) accepts the consequence rather than reopening the
mechanism.

## Next pickup for diagnostic-report (paused) -- CP4 (docs + demo)

CP3 is closed; the feature is **not** complete. When diagnostic-report resumes,
the next spurt starts **CP4 -- docs + demo** (see `tasks.md` CP4 line-items, currently "not started"). Fold the CP2+CP3
P2 carryover (eight items, listed in `.crew-handoff.json` `carryover_p2` and in
`tasks.md`) into CP4 or a follow-up as appropriate -- all non-blocking.

## Housekeeping note (not part of diagnostic-report)

The working tree carries unrelated pre-existing changes to
`src/flextoolsmcp/server/validators.py` and
`tests/test_validator_cluster_fixes.py`. These are NOT part of the
diagnostic-report feature -- do not sweep them into a diagnostic-report commit;
commit or revert them deliberately on their own.

## Closed interrupt: inheritance-resolution (#85 / #86) -- CLOSED, was not part of diagnostic-report

A separate, higher-priority bug chain (#85 navigation-path crash -> #88 BFS
reconstruction bug -> #86 inherited properties hidden from `get_object_api` /
`resolve_property`) was worked as its own feature,
`specs/inheritance-resolution/SPEC.md`, in parallel with diagnostic-report.
The feature is now COMPLETE and closed out as of 2026-08-13 (cycle 6
close-out -- see `specs/inheritance-resolution/reviews/cycle6-archivist.md`).
Diagnostic-report (above) is once again the sole active feature; this
section is retained as the historical record of the interrupt.

**CP1 -- Navigation path actually works: COMPLETE and green
(commit `d693e26`, closes #85 and #88).** `find_path_bfs()` reconstruction
fixed; `IFsFeatStruc -> IFsFeatDefn` verified resolving its real 2-hop path;
`ILexSense -> IFsSymFeatVal` verified still `found:false` for the *correct*
reason (missing downcast edge, not a bug).

**CP2 -- Inheritance merge: COMPLETE and green (commit `13f69f8`, #86
read-path).** `collect_inherited_members` merges ancestor-declared members
into `get_object_api` / `resolve_property` for `I*` interface entities;
additive `inherited_from` / `*_including_inherited` fields; `has_more`
repointed to combined totals (DEC-7). Canonical case `IFsClosedValue`: 2 own
-> 31 total properties, `FeatureRA` now visible. Issue **#86 CLOSED this
cycle** (cycle 6, status comment recorded by the main session). Class-side
(non-`I*`) ancestor merging is explicitly **descoped from #86**, not left as
an open policy question blocking the issue -- it is tracked separately in
`specs/inheritance-resolution/SPEC.md` section 6 item 4, blocked on an
override-semantics policy, with its own issue still to be filed when picked
up.

**CP4 -- Docs: COMPLETE, independently verified (cycles 4 + 5), and
COMMITTED as `f930908`** ("docs: complete the #86 inheritance-resolution
contract docs (CP4)"). A parallel `/lex-doc` pass in cycle 4 wrote
`docs/TOOL-CONTRACT.md`, `CHANGELOG.md`, and the new
`docs/LIBLCM_EXTRACTION_SEMANTICS.md`; concurrency gate cleared when
`bd066a0` landed the other crew's `workspace_notice` work and #90 closed. A
cycle-5 precision pass then closed four gaps found while verifying that
landing (`specs/inheritance-resolution/reviews/cycle5-doc.md`):

- **P1** -- `total_methods_including_inherited` was documented nowhere. Now
  has its own contract table row (`docs/TOOL-CONTRACT.md:198`) and is named
  in the CHANGELOG bullet (`CHANGELOG.md:112-115`).
- **P2** -- TOOL-CONTRACT over-claimed that both `*_including_inherited`
  totals come from `resolve_property`; they are `paginate_entity()`-only and
  appear on `get_object_api` alone. Lead sentence reworded (lines 183-192).
  Stale citation `api.py:420` corrected to `api.py:575` (line 214).
- **P3** -- "this fields" -> "these fields" (line 201); the
  "full transitive closure" claim in `LIBLCM_EXTRACTION_SEMANTICS.md:9` now
  carries the real exclusion caveat (`IDisposable`, `IEnumerable`,
  `IComparable` are filtered out at `liblcm_extractor.py:700`).

All four re-verified against source by lex-lead on 2026-08-13. Regression
suite green and unchanged from cycle 4: `pytest
tests/test_issue86_inheritance_resolution.py
tests/test_issue85_navigation_path.py -q` -> **31 passed**. No `.py` file was
modified in cycles 4-5 (docs-only). CP4 docs were committed in cycle 6 as
`f930908`.

**Resolved (was Deferred P2): `total_methods_including_inherited` test
coverage.** Cycle 6 added two tests to
`tests/test_issue86_inheritance_resolution.py` --
`test_total_methods_byte_identical_own_only` (line 178, unfiltered branch
`api.py:634-635`, `IFsClosedValue` 0 own / 14 combined) and
`test_total_methods_including_inherited_counts_filtered_inherited` (line
192, filtered branch `api.py:630-631`, `IReversalIndex` 1 own / 2 combined,
pinning the own-then-inherited ordering). Both were independently certified
by the verification agent via two separate targeted mutations (api.py:630
`<` -> `<=`, and api.py:635 `len(methods)` -> `len(methods) - 1`), each
breaking exactly the predicted test with the predicted assertion error;
full suite re-run green after revert: **979 passed, 2 skipped, 0 failed**.
See `specs/inheritance-resolution/reviews/cycle6-verification.md`.

**CP3 -- `required_cast` downcast edges: design ready, FILED as
`#91`, NOT started.** Draft body in
`specs/inheritance-resolution/PROPOSED-ISSUE-cp3.md` was corrected in cycle
6 (wrong script attribution, crew-internal cycle numbers replaced with
commit hashes, and a clarifying paragraph on why #86's mechanism cannot
cover this case) and then filed with explicit user authorization.

**Feature status: CLOSED (cycle 6).** All checkpoints (CP1-CP4) are landed,
committed, and verified; #86 and #85/#88 are closed; CP3 is filed and
tracked as its own issue for future work. The repo's active feature reverts
to diagnostic-report (line 3).

## Log-triage run: 2026-09-07 (merged August + September window scan)

Three peer `/lex-logscan` agents scanned in parallel (August window
2026-08-10 -> 2026-08-28, September window 2026-09-06/09-07) and filed
concurrently; this archivist pass performed the single consolidated write to
`docs/logscan-state.json` plus two cross-link comments. Full ledger detail
and before/after values: `specs/logscan-2026-09-07/reviews/cycle2-archivist.md`.

**Filed (7 new issues):** flexicon #260-#263 (AllomorphOperations missing
IMoForm cast; DataNotebookOperations raw `LcmCache.GetObject`; undocumented
`KeyNotFoundException` on a stale GUID; `FLExProject.pyi` `WriteEnabled`
stub/impl casing drift) and MCP #108-#110 (polymorphic-cast hint quality,
three merged facets; harness telemetry leak to a cwd-relative
`operations.jsonl`; `operations.log` silently lost 10 days across rotation).

**Commented (14 targets, no state changes):** flexicon#34, flexicon#257;
MCP #93, #70, #40, #101, #100, #98, #74 (comment-only, not reopened); MCP
#84, #39, #75, #80, #69 (regression comments on closed issues, comment-only).

**Ledger corrections applied:** six stale `state: open` entries (issues #39,
#48, #80 [retargeted from a wrong #53 attribution], #69, #75, #74) were
verified against live GitHub and corrected to their real closed states,
all closing within ~36 hours of the 2026-07-20 ledger write that went stale.
The #48 aggregate bucket was re-marked `closed-not-a-tracker` with a causal
note (the stale state is what caused the September scanner's mis-dedup
against it).

**Awaiting user confirmation (nothing below was acted on without it):**
1. `.gitignore` edit to add `operations.jsonl*` / `operations.log*` -- not
   made this run (out of this agent's authorized scope).
2. Removal of the stray repo-root `operations.jsonl` (harness leak, see
   MCP#109) -- not deleted; a copy should be preserved as evidence first if
   removal is approved.
3. The ranked reopen recommendation for the five regression-commented closed
   issues: **#84 > #39 > #80 > #69 > #75** (differs from the lead's original
   ordering -- #80 was moved up because its recurrence is a hard
   `preflight_reject`, the exact behavior #80's own fix was supposed to
   replace with a soft advisory). No issue was reopened.
4. Explicit decision **NOT** to close #40 -- it stays open for facets beyond
   the B-1 mitigation already confirmed live in production this scan.

### Follow-up: user-authorized reopens + cleanup (2026-09-07, same day)

The user authorized lex-lead's ranked reopen recommendation and the two
pending cleanup items above. All four are now actioned:

- **Reopened, ranked 1-4 of 5:** MCP#84 (documentation-only fix could not
  plausibly have prevented the identical AttributeError recurring 58 minutes
  after close), MCP#39 (10 recurrences matching the window's entire
  PolymorphicAttributeError tally, at least two NOT user casting mistakes --
  one a library-internal flexicon bug now flexicon#261, one a discoverability
  trap now MCP#108 facet a), MCP#80 (recurred twice as a HARD
  `preflight_reject`, precisely the behavior Part 1 of its own fix was meant
  to replace with a soft advisory), MCP#69 (recurred with a second wrong
  guess at the same target in the same session, so the user was never
  steered to `project.lp` either time).
- **Deliberately left closed (not reopened), with reasons on record:**
  MCP#75 (rank 5 of 5 -- the recurrence is at a third, previously
  unenumerated call site, `ISilDataAccess.BeginUndoTask`, so the original fix
  holds for its known sites while the gap generalizes; tracked instead by new
  MCP#111) and flexicon#34 (a cookbook issue whose docs fix was the correct
  deliverable; the verbatim 3-month recurrence points at a surfacing gap in
  `find_examples`/`search_by_capability`, not a bad fix -- contrast with
  MCP#84, reopened on the opposite reasoning).
- **New issue filed:** MCP#111 -- overload-resolution hinting is per-call-site
  rather than general; asks for a mechanism that parses the pythonnet
  `OverloadResolutionError` shape and emits candidate signatures from the
  liblcm index instead of enumerating sites one at a time.
- **Cleanup completed:** the stray repo-root `operations.jsonl` was removed
  after a byte-identical copy was preserved at
  `specs/logscan-2026-09-07/evidence/stray-root-operations-2026-09-07.jsonl`
  and its contents inlined into a comment on MCP#109; `.gitignore` now
  ignores `operations.jsonl*`/`operations.log*`, closing the
  accidental-commit exposure (the underlying `log_dir_fn` defect itself
  remains open, tracked by MCP#109).

Full before/after ledger detail: `specs/logscan-2026-09-07/reviews/cycle3-archivist.md`.
The only remaining un-filed follow-up from this run is the FlexToolsMCP-side
recipe-surfacing gap implied by flexicon#34 (no issue number assigned yet;
scope decision pending).

## swahili-audit-2026-09 -- CP-E closed green (spurt 4, 2026-09-07)

Spurt 4 resumed on the user's "continue" and closed **CP-E**. Suite
**1138 passed, 4 skipped, 12 subtests** (1133 entering the spurt, +5 new tests,
no regressions). Verification PASS on all 8 gate items, every number re-derived
from the code rather than from the reports. Branch is **45 commits ahead of
origin/main, unpushed** (46 including this closing commit).

**What landed:**

- **The `versioning` stale-read race is FIXED** (`36a5a1c`). `_dir_state_token()`
  moved off a bare `st_mtime` to a hybrid `(dir_mtime, entry_count,
  max_child_mtime)` token from a single `os.scandir()` pass. The overclaiming
  docstring was corrected in the *same* commit, as designed at CP-D, so the fix
  and the admission landed together. Deterministic same-tick RED/GREEN tests
  restore the coverage D-2 had removed.
- **The `cast_to_concrete` phantom remedy split into two different bugs, both
  fixed and filed** (`1f8e90b`; issues **#112** and **#113**). The CP-D framing
  ("five places, nonexistent") had conflated two symbols with *different*
  statuses. Symbol A (`CastingOperations.cast_to_concrete`) is a true phantom --
  zero occurrences in pyflexicon 4.5.2 -- but confined to 5 advisory strings.
  Symbol B (`flexicon.code.lcm_casting.cast_to_concrete`) is **real but unary**
  while every shipped call site passed two arguments, and two docs imported
  `ILexEntry` from a module that never exports it. That made the LibLCM template
  **served by `flextools_get_module_template`** crash at runtime -- code users
  run, not just a hint they read. Verified through the served path, not by
  reading the template file.
- The dead `facade` assignment at `tests/test_issue100_access_path.py:399` is
  gone (`ffafb8c`), and `test_issue48_inline_casting.py` -- previously this
  campaign's own example of an assertion that passed both before *and* after its
  bug -- was tightened and proven to bite.
- **The `#96` restart precondition is now MET.** Old PID 19808 is dead; PID 4556
  serves this session and postdates every fix, confirmed on three independent
  read-only lines of evidence. Live evidence would now be trustworthy.
  **`#96` staleness nonetheless remains UNVERIFIED** -- the repro was not run and
  is not authorized.

**MCP#80: the campaign answered the question, and found the trap in the answer.**
The other crew reopened #80 because it recurred as a hard `preflight_reject`,
the exact behavior its own fix was meant to soften. Cycle 10 proved at runtime
that CP-B's severity downgrade is *unreachable* for #80's code (its entry guard
sees no casting issues at all) and that the reject fires ~200 lines later at
`execution.py:3138`, where `if write_enabled:` keys a hard gate on the **session
write flag** rather than on whether the submitted code mutates. Both recurrences
were certified-read-only introspection in a write-enabled session.

The obvious fix -- key the gate on `cert["is_certified_readonly"]` -- **is a
data-integrity hole**. The certifier's own contract (`validators.py:2969`) defines
that field as "no *unprotected* mutations", not "no mutations", and keeps
`protected_liblcm_calls` in a separate bucket. So code that mutates inside an
`if modifyAllowed:` guard certifies `True`, and the naive fix would let guarded
mutations run **without discovery in a write-enabled session** -- opening a write
hazard while closing an over-refusal. The safe form is a conjunction requiring
provably no mutation of any kind; it is recorded in full in
`specs/swahili-audit-2026-09/.crew-handoff.json` under `mcp80_fix_design`.

**STOPPED: `status: needs_human`.** The fix is designed, proven, and ready, but
it relaxes a gate on a **write-enabled** session, whereas the user-approved B-1
precedent only relaxed read-only runs where no write was possible even if the
checker erred. The gate was left alone deliberately -- its own comment reads
"Write isolation is non-negotiable". CP-B escalated the equivalent "lets
previously-rejected scripts execute" call to the user rather than deciding it,
so this crew is holding to that precedent rather than stretching the standing
"fix and file at your discretion" delegation across that line.
**Lead recommendation: authorize, using the conjunction predicate.**

`#97` stays **NOT-CLOSED** -- Bug 1 is repaired, the issue is not. No issue was
closed, commented on, or reopened this spurt; only #112/#113 were filed. The
never-run CP1 live write check for `#92` remains the **binding** merge blocker.
The flexicon 4.4.1 -> 4.5.2 index migration and both `cycle1-*.md` reports are
still preserved byte-for-byte, awaiting a user call.

## Campaign closed: swahili-audit-2026-09 + shared-mode-access merged as PR #114 (2026-09-07)

The combined branch `feat/shared-mode-access` -- carrying both the
shared-mode-access feature and the swahili-audit-2026-09 bugfix campaign --
merged to `main` as **PR #114, merge SHA `ae73eef`**, a true two-parent merge
(parents `f0089a4` and `7a75232`; not a squash, not a rebase). The branch was
fully absorbed (`git diff origin/main origin/feat/shared-mode-access --stat`
is empty) and left on the remote, undeleted. The binding merge blocker -- the
never-run CP1 live write check for #92 -- was cleared earlier in spurt 4
(both legs PASSED against `Sena 3`, with disk-level confirmation); nothing
else in `merge_blockers_remaining` was ever binding, since the index
migration and the two `cycle1-*.md` reviews were untracked working-tree
state that cannot enter a merge, and the STATUS.md stale-section
reconciliation was already done. See `.crew-handoff.json`'s
`merge_blockers_retired_cycle14` for the full accounting.

**Post-merge CI on `main` is GREEN across all three matrix jobs** (run
`34165957555`: py3.10-windows 3m36s, py3.12-windows 3m31s, py3.12-ubuntu-no-flex
2m31s) -- the **first green run on `main` since 2026-08-12**.

**Issue states after the merge** (`gh issue view <n> --json number,state`,
independently re-derived, not trusted from any report):

| Issue | State | Why |
|-------|-------|-----|
| #97   | **OPEN** | The merge mechanically auto-closed it via pre-existing closing keywords in commit bodies `6e35204`/`97bd304`; the main session ran `gh issue reopen 97` immediately and left an explanatory comment (id `5576130418`). #97 stays open on purpose: only Bug 1 (the ranking/`fix`-string leak) is repaired -- Bug 2's variable-typing fix landed separately in CP-B/C -- and only the user closes issues. |
| #103  | CLOSED | Expected auto-close from `cb3f1b8`. Substantively reasonable (18 new tests, an `hvo_stability` primer block, and a hard write-gate all target the issue's stated defect), but it does not change liblcm's underlying per-session hvo renumbering and one cross-repo flexicon doc example remains unfixed -- so whether #103 should stay closed or be reopened to track that follow-up is a **user call**, not decided here. |
| #74   | CLOSED | Already closed *before* this merge; not attributable to it. |
| #115  | OPEN | Untouched by the merge, as expected. |
| #100  | OPEN | Untouched by the merge. Genuinely still live: the tracked `flexicon_api_v4.4.1.json` does not carry `access_path` for `MSAOperations` (a prior programmer report claiming otherwise was disproved by direct JSON inspection at cycle 13 verification). Depends on the index migration below. |
| #96   | OPEN | Untouched by the merge. Staleness remains **unverified** -- the restart precondition is met (a fresh MCP server PID postdates every fix) but the live repro itself was never authorized or run. |
| #80   | OPEN | Untouched by the merge. Reopened by a separate crew as a hard `preflight_reject` recurrence; this campaign's cycle 10 proved the reject fires at `execution.py:3138`, and designed (but did not implement) a safe conjunction-predicate fix -- see below. |

**Remaining USER decisions** (nothing further is dispatchable without one):

1. **MCP#80 gate-design authorization.** The fix at `execution.py:3138` is
   designed and proven (`mcp80_fix_design` in `.crew-handoff.json`) but
   relaxes a hard gate on a **write-enabled** session -- a step beyond the
   user-approved B-1 precedent, which only relaxed read-only runs. Needs
   explicit authorization before any code change; `execution.py:3138`
   remains in `do_not_touch` until then.
2. **#96 live repro authorization.** Preconditions are now met (server
   restarted, postdates every relevant fix), but this campaign will not run
   a live, potentially dialog-hanging repro without the user's go-ahead.
3. **The flexicon 4.4.1 -> 4.5.2 index migration.** Deferred by the user's
   own prior decision ("we'll build new indexes before the next release");
   the working tree's v4.4.1 files are the committed, load-bearing index and
   must not be replaced ad hoc. Blocks #100 from going fully live.
4. **Whether #103 stays closed.** The auto-close is substantively reasonable
   but incomplete (see table above); a user ruling decides whether to leave
   it closed or reopen to track the unfixed flexicon-side follow-up.

Two carried process notes worth keeping visible: `scripts/check_project_accessors.py`'s
drift check is wired into zero CI workflows (local/manual-only protection,
conceptually tracked by #115), and the two in-place `test_issue100_access_path.py`
full-suite failures are a working-tree artifact of the untracked v4.5.2 index
sitting beside the committed v4.4.1 index -- a clean worktree at `HEAD` gives
1135 passed / 0 failed.

## shared-mode-access (#93) - spurt 4 in progress

STATUS.md's prior tail covered the swahili-audit / MCP-issue campaign only;
this section tracks the shared-mode-access spurt that followed PR #114, per
`.crew-handoff.json` (authoritative for this feature -- `.spec-context.json`
is unreliable here and should be ignored).

**Checkpoint state:**
- CP2: DONE (`39d1caf`).
- CP3: CODE ACCEPTED, unconditional -- the P1-1 atomicity fix landed across
  `6677fd8` + `520dba4` and QC confirmed it atomic. Sign-off is blocked ONLY
  on a live FieldWorks observation (a sharing-off project, FLEx open, must
  return the enable-sharing recipe rather than the generic lock hint); no
  code work remains.
- CP4: code done; the live `open_shared` gate observation (write with FLEx
  actually running, change visible in the FLEx UI) is the outstanding half.
- CP5: scoped (`cycle5-cp5-scope.md`) and the SPEC amended this cycle
  (Section 3 split, T5.1/T5.3/T5.5 drift fixed, new T5.6) -- not yet
  implemented.
- CP6: partial -- CHANGELOG entries (T6.5) done; `docs/SHARED-MODE.md` and
  T6.1-T6.4/T6.6/T6.7 outstanding.

**Unpushed / unopened -- RESOLVED 2026-09-08.** The seven commits (`6677fd8`,
`520dba4`, `ad1d50c`, `d0b360f`, `d278cc6`, `7a4fa5c`, `a805e91`) were **pushed
directly to `main`** at the user's direction: `433f3a0..a805e91`, a clean
fast-forward (`origin/main` was a strict ancestor of `HEAD`; no force, no
reset). `origin/main` == local `main` == `a805e91`. lex-lead had recommended a
branch + PR instead; the user was told this bypasses the repo's PR-per-change
convention (PRs #114/#116/#117) and directed the direct push anyway. There is
consequently **no PR for #93**, so live sign-off status lives only in issue #93
and this file -- no PR body carries "live sign-off pending". See
`.crew-handoff.json` -> `push_pr_ruling.OUTCOME`.

## shared-mode-access (#93) -- spurt 4 CLOSED GREEN on a human gate (cycle 7)

**Both P1s are CLOSED** (`7a4fa5c`), along with both cycle-7 P2s. P1-A was the
`validate_only` enrichment's half-mocked seam (now stubs `probe_project_access`
in `_stub_validate_only_env`/`_stub_agreement_env`, with a 4-case
`TestValidateOnlyProjectLockEnrichment`); P1-B was `project_discovery.py`'s
unknown-holder branch declaring "Stale lock detected" + "Close FieldWorks" from
bare lock existence, the exact inversion of `probe_project_access`'s documented
safe fallback (now mirrors `build_access_remedy`'s unknown-holder text). Suite
**1148 passed / 4 skipped** (baseline 1144/4; delta is exactly the 4 new tests);
`validate_integrity.py all` exit 0.

**The `pattern_audit_gate` now PASSES.** The mechanical enumeration
(`reviews/lock-site-inventory.md`, 38 sites: 26 in `src/`, 12 in `tests/`)
reproduced the 26/21/152 grep baseline exactly, rediscovered both known defects
independently, and found **two more** that three consecutive judgement-based
sweeps never named -- including a test that justified its assertion by citing a
dependency in another file that provably does not exist. The method is
vindicated; that table is a living artifact and must be re-run and diffed before
any future lock-related sweep claims completeness. Prose completeness claims stay
inadmissible.

**Deferred, deliberately:** the `check_project_locked` -> `find_lock_file`
rename (P3; contract now documented in the docstring, no issue filed -- do it as
a mechanical commit in the CP6 cleanup pass) and a new P3, that
`sweep_stale_locks()` runs at server startup with no `try/except` around its
per-lock loop. Both are in SPEC.md Section 8.

**Remaining human gates -- ONE. Two of the original three closed 2026-09-08:**
1. **The live FieldWorks session -- STILL OPEN, and now the only gate.**
   `specs/_archive/shared-mode-access/evidence/live-session-checklist.md` is a single
   ordered checklist for one sitting: pre-flight backup, CP4-a/b/c, CP3's
   sharing-off recipe check (both parts), and the three OPEN questions
   (writing systems, possibility lists, reversal indexes) that classify SPEC
   Section 3c. The binding item is 3 leg 3 -- a write with FLEx actually open
   appearing in the FLEx UI without a restart. If legs 1-2 pass and leg 3
   fails, STOP before item 5: that is the #96 commit-log staleness shape and
   CP4's "writes are expected to succeed" wording must be re-ruled before CP5
   is built on it. CP5-a is Session 2, after the gate code exists.
2. ~~**Push + PR authorization**~~ -- **CLOSED 2026-09-08**: pushed direct to
   `main` per the user's direction (see above).
3. ~~**Authorization to file two issues**~~ -- **CLOSED 2026-09-08, both
   FILED**: [#118](https://github.com/MattGyverLee/FlexToolsMCP/issues/118)
   (the fail-open probe -- `probe_project_access` reporting `verdict="free"`
   without ever inspecting a lock file; the interim `probed` flag has landed,
   the `verdict="unknown"` enum widening is the real fix; labels `bug`, `P1`)
   and [#119](https://github.com/MattGyverLee/FlexToolsMCP/issues/119) (the
   pre-existing `docs/TOOL-CONTRACT.md` vs `run_module` envelope gap; labels
   `bug`, `documentation`, `P2`). Both issue bodies carry the recorded
   rulings and the verified line references, so the rationale does not need
   relitigating.

**Next crew work needs none of the above:** CP5 T5.2-T5.6, a custom-fields-only
core against the amended SPEC, then CP6 docs plus the two P3 cleanups.

**Environment caveat found this cycle:** the installed `flexicon` resolves to
the *sibling source repo* at `D:\Github\_Projects\_LEX\flexicon\flexicon`
(editable install, `main` at `7e0fdf2`, past the 4.5.2 release), not a
site-packages wheel -- contrary to CLAUDE.md, which says flexicon is PyPI-only
and no longer a cloned sibling. Any "verified against flexicon 4.5.2" claim made
on this machine is really "verified against main@7e0fdf2". State the resolved
path explicitly in future live evidence.


## shared-mode-access (#93) -- spurt 5 CLOSED GREEN (cycle 8, 2026-09-08)

**The feature's last red gate went green.** CP2, CP3 and CP4 are all SIGNED OFF,
and CP4 was confirmed *live* against a real FieldWorks master (PID 40664,
sharing ON): `validate_only` returned `verdict=open_shared`, `blocking=false`,
11/11 gates, and the load-bearing human observation -- a peer write visible in
the FLEx UI after F5 with no FLEx restart -- PASSED. The live FieldWorks session
that has blocked this feature since spurt 3 is retired.

**Two fixes landed, one of them a genuine safety hole.**

- `a8cf35b` -- finding (k). `_pid_is_alive` now calls `GetExitCodeProcess`, so a
  freshly-dead PID whose kernel handle is still retained (the crash-reporter
  shape) no longer reports ALIVE. Confirmed by an independent throwaway-process
  reproduction: old code `True/True/True` at t=0/5/30 s on a dead PID, new code
  `False/False/False`. An earlier claim that (k) was reproduced live was
  **withdrawn** -- a *graceful* FLEx close deletes the `.fwdata.lock`, so the
  verdict correctly collapses to `free`; (k) needs a crashed or hard-killed
  holder.
- `ee53b11` -- **the Rung-3 write gate was BYPASSED on a live schema mutation.**
  A guarded `project.CustomFields.CreateField(...)` ran with
  `write_enabled=True, confirmed=False` and no lock, because
  `is_mutating_script` came back `false` for a method the API index marks
  `is_mutating: true`: the `project.<Accessor>.<Method>` facade idiom never
  reached the index lookup at all. Only flexicon's internal transaction guard
  stopped the write. Fixed with index-based `access_path` resolution plus a
  shared `compute_is_mutating_script()` behind *both* the confirmation preview
  and the real `needs_lock` gate. **This contradicts the earlier finding-(d)
  scope bound that this was "not a safety hole" -- that bound held for
  `SetGloss` and did not generalise. Do not re-adopt it.** Suite
  **1159 passed / 4 skipped** (baseline 1148/4, all +11 mapped to named tests);
  `validate_integrity.py` clean.

**CP5 is OPEN by the user's decision, and that is deliberate.** Rather than
implement a gate, the user adopted an interim conservative policy, now recorded
as a CP5 status block in `SPEC.md` (`502ab92`): **both writing-system and
custom-field operations are assumed to require exclusive access** -- as
documentation and review policy only, with nothing enforcing it in code. This
settles the scope question T5.1 left open: writing systems and custom fields are
both in CP5's scope from the start, not a custom-fields-only core with a
fast-follow row.

**CP5-a is WITHDRAWN, not blocked.** `CustomFieldOperations.CreateField` refuses
*unconditionally* with `FP_TransactionError` in Phase 1 transaction mode --
independent of FLEx state and of shared mode -- because `OpenProject()` holds a
non-undoable UnitOfWork open until `CloseProject()`. CP5-a's second leg ("close
FLEx, re-submit, succeeds") therefore cannot pass, and its first leg would pass
for entirely the wrong reason. **Class B (`silently_lost`, custom fields)
remains UNOBSERVED**; SPEC Section 3b rests on the liblcm-source derivation, not
on live evidence. Do not re-queue CP5-a as written.

**Section 3 was reclassified, and lex-lead ratified a deviation.** The table is
now 3a `refused` / 3a-ii `safe` / 3b `silently_lost` / 3c `crashes_holder` /
3d retired. The writing-system row went to a **new Class C**, not Class A as the
cycle-8 brief proposed: Class A is defined by its *mechanism* (LCM raises before
anything is written) and carries the entitlement "safe by construction, needs no
alarm". The WS write reached disk on both legs with nothing refusing it and then
crashed the live FLEx holder (`NullReferenceException`,
`WritingSystemListHandler.AddWritingSystemList`, `TextListeners.cs:286`). Filing
it under Class A would have attached "needs no alarm" to the one row that must
be REFUSED. **Classify by mechanism, never by outcome-similarity.**

**One new bug, unfixed, now OWNED.** The `flextools_health` `warnings` array is
computed once at server startup and frozen for the life of the process, so a
single response can contradict its own body -- it asserted a live FieldWorks
holder ("53 s old ... process still running") in a payload whose own
`verbose.project_access` read `verdict: "free"`, `holder: null`, with no lock
file on disk. Three sites: `server.py:1048-1050`, `diagnostic_health.py:245`,
and `validators.py:221` (so CP2/CP3 share the stale cache). Recorded as a P1 in
`SPEC.md` Section 8 and **assigned to the next spurt's programmer as the first
item of the CP6 cleanup pass**, ahead of the two P3s.

**`#93` was auto-closed TWICE in one day.** Both `7a4fa5c` ("closes #93 P1s")
and `ee53b11` ("closes #93 findings (a)/(d)") lead with a closing keyword;
GitHub ignores the qualifying words and closes the whole feature issue. The user
reopened it at 15:56Z, the `ee53b11` push re-closed it at 16:13Z, and lex-lead
reopened it again at cycle-8 close with an explanatory comment. **Standing rule:
reference it as a bare `(#93)` only -- no `closes`/`fixes`/`resolves` until CP5
and CP6 are both done.**

**Correction to a cycle-8 report:** the claim that main was "14 commits ahead of
origin/main, NOTHING PUSHED" is **false**. Verified at close:
`origin/main == local main == 502ab92`, 0 ahead / 0 behind. Everything is pushed.

**Issue filing: 13 drafted, roughly 5-6 genuinely new.** Nothing is filed;
drafts live in `specs/_archive/shared-mode-access/issues/DRAFT-issues.md`. Dedup found
the FlexToolsMCP `mutations_detected` draft is a near-duplicate of open
[#105](https://github.com/MattGyverLee/FlexToolsMCP/issues/105); flexicon
finding 2 recurs explicitly-declined scope in closed #183; findings 1, 7 and 9
overlap closed #100 / closed #179 / the open #262-#269-#270 cluster. Genuinely
new: flexicon 3, 4, 5, 6, 8 and FlexToolsMCP 1, 3, 4. Three further library
findings from this sitting are not yet drafted at all (see the handoff json's
`dedup_results_cycle8.three_more_not_in_the_13`) -- notably that
`ReversalIndexOperations` has **no method to create a reversal entry**, which
means Session 2 test 3 cannot be executed through flexicon.

**Ruling on #105: `ee53b11` does NOT close it.** Verified empirically at close
by running #105's own repros through `build_writeability_payload` /
`certify_script_readonly`: both of its `writeability` repros now report
`is_mutating_script: true` with a populated `mutations_detected`. But its third
evidence block is untouched -- `write_certification.mutating_calls_detected`
(`handlers/execution.py:4502`) filters `cert["mutating_calls"]` only and never
reads the new `cert["protected_calls"]`, so a guarded mutation still reports
`[]` alongside `is_certified_readonly: true` on a real run. Comment on #105 and
narrow it; keep it open. The comment is drafted but **not posted** -- outbound
issue writes need the user.

### Next pickup (spurt 6) -- CP6

1. **Item G, the stale-warnings P1** (SPEC Section 8, owner assigned). Recompute
   the sweep inside `_build_warnings()`, or give `startup_lock_warnings` a
   timestamp and short TTL; `validators.py:221` must pick up the same freshening.
2. The two P3 cleanups: `check_project_locked` -> `find_lock_file` (16
   occurrences, zero behaviour change) and the unguarded `sweep_stale_locks()`
   loop at `server.py:1048`.
3. `docs/SHARED-MODE.md` (T6.1-T6.4, T6.6, T6.7) -- it does not exist yet.

**Two items need the user, and they are the only reason this is not
`feature_complete`:**

- **Authorize the issue-filing batch** (~5-6 issues, not 13) plus the #105
  comment. Draft the three incidental library findings into the batch *first* so
  the user approves one complete list rather than two.
- **Restart the MCP server.** The crew cannot -- the sandbox classifier denies
  `Stop-Process` -- and the running server (PID 15852, started 10:39:09)
  predates both cycle-8 fixes, so no post-fix live verification is possible
  until the user restarts it.

**Machine state at close:** FieldWorks CLOSED. `Sena 3` project sharing ON
(as-found; the *user* set it -- leave it). No lock file on disk. `Sena 3`
UNMUTATED this cycle -- the user declined the wider live mutating group, so no
restore is needed.

---

## Write-gate bypass batch (branch `flexicon-project-bridge-mcp`) -- spurt closed on a human gate (cycles 1-2, 2026-09-10)

**Not a `flexicon-project-bridge` task.** That feature's own tasks T001-T025 are
all checked off in `specs/flexicon-project-bridge/tasks.md`; this batch is the
two write-gate **defects** cycle-1 QC and verification surfaced while reviewing
it. It is tracked only in `specs/flexicon-project-bridge/reviews/`, and it is
**UNCOMMITTED**: `src/flextoolsmcp/server/validators.py` (+183/-38) plus new
`tests/test_cycle2_step2b_finding_a_b.py`, on top of `def958a`.

**Both findings are implemented as ratified.**

- **Finding A -- Step 2b line-keyed self-suppression (`certify_script_readonly`,
  now :3841-3908).** The `_resolved_pairs` line-key set is *structurally gone*;
  each `ast.Call` is now decided on its own via `_resolve_receiver_ops_class`,
  so a call is skipped only because IT was authoritatively classified, never
  because of what shares its line. The old bug: any same-name/same-line regex
  hit -- including a **comment or string decoy** -- silently suppressed a real
  unresolved-receiver mutation. Cycle-1 QC chose Option 1 ("invert the
  question") over node-identity and composite-key; the addendum's **tightened**
  fallback (`_recv.id in _known_ops_classes`, backed by the new
  `_indexed_operations_class_names` at :2838) was adopted, so the three
  pre-existing naming-convention holes (`myOperations`, `ZzzOperations`, a
  `fooOperations` parameter) close too rather than being preserved.
- **Finding B -- binding-form blindness.** New `_BindingNode` union (:1204) and
  a **third** return list `bindings` from `_collect_assign_call_nodes` (:2654).
  The structural constraint held: `assigns` stays `List[ast.Assign]`, so Step 4b's
  `_find_cast_alias_property_writes(ast_assigns, ...)` (:3943) still receives
  bare `ast.Assign` only -- verified, it is the lone call site. All four
  facade/alias call sites now pass `assigns + bindings` (:1002, :3281, :3699,
  :4830). This closes the 2x2 cell where `annotated`/`walrus`/`with-as` bindings
  **without a usable index** were certified read-only at *high* confidence.

**Evidence, produced independently of the programmer** (orchestrator harnesses in
the session scratchpad: `verify_real_code.py`, `verify_no_overblock.py`,
`head_baseline.py`), run against the PATCHED module and the shipped
`flexicon_api_v4.7.0.json`, not a prototype:

- Suite **1336 passed / 8 skipped / 36 subtests** (baseline 1312 + 24 new), re-run
  independently and matching the programmer's numbers exactly.
- **All 12 attack vectors BLOCKED end-to-end through `certify_script_readonly`**
  (`certified=False`, `confidence=low`, `unknown_calls>=1`): same-line `;`,
  reversed order, comprehension, ternary, one-line `for`, trailing-comment decoy,
  string-literal decoy, bogus-ops comment decoy, plus J/K/L. The two-unresolved-
  calls-on-one-line case now yields **two** rows -- direct proof the self-
  suppression is gone.
- All five Finding-B binding forms blocked, including the index-less cell.
- **No over-block:** four legitimate resolvable shapes classify authoritatively
  (`unknown_calls=0`, `confidence=high`); ten read-only scripts across
  index/no-index (plain, facade, annotated, walrus, with-as) still certify True;
  a *guarded* case-K variant yields `unprotected=0`, so the tightening stays
  protection-checked.
- Fresh IDE diagnostics on `validators.py`: **empty**. The four
  `_parents is possibly unbound` pyright warnings near :5405/:5468 are
  **pre-existing** (9 occurrences in both HEAD and the working tree, untouched).

**Verification gate: PASS, and lex-verification is NOT applicable to this change
class.** These are pure static-analysis edits -- no live FLEx database, no LCM
write, nothing to `-restore`. The right evidence standard is suite parity +
end-to-end probes through the public entrypoint + no-over-block controls + a
pristine-worktree baseline, and all four exist above, produced by a party other
than the author. Re-dispatching lex-verification here would burn a cycle to
re-run the same suite.

**Contract question closed so QC need not re-litigate it:** the added
`"col": col_offset` key is contract-safe. `docs/TOOL-CONTRACT.md:102` lists
`mutating_calls` as an opaque `(list)`, and `UnprotectedWritesDetail`
(`src/flextoolsmcp/server/response_models.py:178`) types it
`Optional[List[Any]]` -- the `extra="forbid"` on that model constrains detail
*fields*, not row keys. The programmer's ~40-hit consumer audit found no exact-
key-set or full-dict assertion.

**One residual FALSE POSITIVE, confirmed PRE-EXISTING, not a regression.** A
script whose only mention of a mutating call sits in a **comment or docstring**
returns `is_certified_readonly=False` with `mutating_calls=1` when an index is
loaded (with `api_index=None` it correctly certifies True). Reproduced
identically in a pristine worktree at `def958a`. This is the out-of-scope
stripping defect Explore documented
(`reviews/cycle1-explore-strip-scope.md`) and the archivist has now drafted
(`reviews/cycle2-archivist-strip-issue.md`) -- so the follow-up is empirically
real, not theoretical. Its meta-finding matters: **do not "just call
`_strip_comments` more"** -- that helper eats real code on `t = "a#b"` and can
make `ast.parse` raise, which `certify_script_readonly` swallows at :3550
(`tree = None`), silently disabling Steps 1b/2b/4b. Converge on AST-ification or
a `tokenize`-based stripper.

### Next pickup -- the pre-commit QC gate

1. **lex-qc on the diff itself** (the only gate still genuinely open): the new
   `_BindingNode` union and the third return value threaded through four call
   sites; the documented `For` over-typing (issue #8) and its claimed disjointness
   from `detect_casting_needs`' `loop_element_types`; and the quality/coverage of
   the 24 new tests in `tests/test_cycle2_step2b_finding_a_b.py`. Skip
   verification and domain -- see above.
2. Optionally lex-simplify on the same diff: a Union alias + a 3rd tuple element
   is added structural surface, and `_collect_assign_call_nodes` now has three
   consumers with two different expectations.

**Two items need the user, and they are the only reason this batch is not
closed:**

- **Authorize the disposition of the uncommitted diff.** The user has NOT
  sanctioned a commit for this batch and asked to see it first. The Ralph
  standing prompt would otherwise auto-commit it -- hence this spurt stops on
  `needs_human` rather than `in_progress`.
- **Authorize filing the drafted stripping issue.** The draft is ready in
  `reviews/cycle2-archivist-strip-issue.md`; dedup found no match (nearest, #126
  and #131, are both open false-*negative* write-gate bugs, opposite direction).
  Only the user opens issues.

**Machine state at close:** no FLEx involvement at any point in this batch --
static analysis only. Nothing to restore.

## liblcm-core-coverage (#135 / #136) -- FEATURE COMPLETE (cycles 1-2, 2026-09-10)

Both issues landed and pushed to `origin main`:
`d50689f` (#135, ReflectionTypeLoadException type recovery) and
`98c0fa4` (#136, parameterized-accessor recovery). All gates green.

**147 members recovered across 26 types** -- an exact match to lex-qc's cycle-1
prediction, which is the strongest signal here: the fix landed the size the
analysis said it would, so nothing extra crept in. Verification confirmed the
change is **purely additive** (147 methods added, 0 removed); the raw `git diff`'s
1086 minus-lines are pure JSON key-order churn inside untouched entities, not
losses. Zero `get_Item`/`set_Item` duplicates across all 12 named entities.
ITsString gained exactly the 8 expected members. Field discipline is clean across
all 147 entries (not just the 8): zero `is_property`, and `index_param_type`
present iff `indexed==true`.

Signatures were checked against **live .NET reflection on the installed
FieldWorks 9 DLL**, not against source -- ground truth. That caught that the
cycle-2 prompt's `get_Properties(int ich)` was a typo in my own briefing: the real
parameter is `irun` (`ich` belongs to `get_PropertiesAt`/`get_RunAt`). The index
and the DLL agree; only the prompt was wrong. Server serves `get_Properties` in
the default summary view. Suite: **1394 passed / 8 skipped / 0 failed**.

Crew reports are committed under `specs/_archive/liblcm-core-coverage/reviews/`
(5 files, cycles 1-2), per the tracked-reviews convention.

### Two spinoffs, both deliberately left OUT of this feature (need the user)

> **Spinoff A: RESOLVED in release 2.12.0 (2026-09-10).** The user chose
> **delete v4.7.0** and made 4.8.0 the new `pyflexicon` floor, which settles the
> policy question below: with the floor at `>=4.8.0` no supported install can
> resolve 4.7.0, so keeping its index files serves no audience. The stale pip
> metadata was also fixed (`pip install -e . --no-deps` re-run on the flexicon
> checkout; `pip show pyflexicon` now reports 4.8.0). See the 2.12.0 CHANGELOG
> entry for the reviewed index diff.

**A. flexicon index 4.7.0 -> 4.8.0 supersede.** My cycle-2 briefing told the
programmer to restore the deleted `*_flexicon-v4.7.0.json` files because
`pip show pyflexicon` said 4.7.0. That instruction was wrong and the cycle-2
`refresh` correctly re-deleted them. Root cause: `flexicon.__file__` resolves to
`D:\Github\_Projects\_LEX\flexicon\flexicon` -- an **editable install of the
sibling repo**, whose tree is tagged `v4.8.0` ("chore(release): cut 4.8.0").
pip's recorded metadata is simply stale because the editable install was never
re-run after the bump. So **v4.8.0 is the real released version and the v4.8.0
index files are the correct ones.**

Not committed, on purpose: this is an unrelated index version bump and must not
ride along inside a liblcm bugfix spurt. It also carries a genuine policy choice
that is the user's, not the crew's -- v4.7.0 has never been superseded before, so
there is no precedent to follow: **delete v4.7.0** (clean, but a PyPI user still
on 4.7.0 eats a first-run lazy refresh) vs. **keep both** (additive, larger repo,
serves both audiences). Recommend also re-running `pip install -e` on the
flexicon checkout so the metadata stops lying to future tooling -- that stale
metadata is what misled this spurt in the first place.

**B. Pyright hygiene (optional, non-blocking).** `#136` added two new instances
(`liblcm_extractor.py:790,809`, "Public/Instance/DeclaredOnly is not a known
attribute of None") of a pythonnet-unavailable idiom that already exists
pre-change at `:332`, `:402`, `:922`. Consistent with the file, not a regression;
a real fix is one typed helper/assert across all five sites. Plus three trivial
unused-variable warnings in `tests/test_issue136_indexed_accessor_recovery.py`
(`_pythonnet_available` L105, `non_public` L97/L100). Nothing fails. Worth one
small issue only if the user wants pyright clean.

**Also still dirty, and NOT ours:** `reports/upstream-flexicon-docstring-findings.*`
(217 -> 139 findings) is uncommitted fallout from the earlier `5330f25` scanner
change, left over from the previous campaign. Untouched by this spurt.

**Machine state at close:** no FLEx writes at any point -- static analysis and
read-only reflection only. Nothing to restore.
