# QC review of #492 fixture hardening
The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

Ticket #492 reviews as PASS, 88/100, with no P0 or P1 findings. The age guard is sound on a single machine because LCM stamps `DateCreated` with `DateTime.Now`, local time. Residual risks are P2 only: DST, cross-timezone collaborators, and the never-exercised delete path.

I did not run the mock helper file; this is a static review.

**Score: 88/100. Verdict: PASS.**

**P0:** none.

**P1:** none.

**P2:**
1. **Age guard fragility**, `test_issue92_write_path_e2e.py:158,163`. Two cases can make a fresh seed look at least 30 minutes old: a collaborator in a UTC-ahead timezone stamping `DateCreated`, or the spring-forward DST hour. Fix: raise `SWEEP_MIN_AGE_MINUTES` to something like 240, since seed lifetime is a few minutes. Also skip entries where `age < 0` or `x.DateCreated.Kind` is not Local or Unspecified.
2. **Orphan window**, `:277-295`. The seed write is not wrapped in `run_with_contention_retry`, and the asserts at `:291-294` sit before the `try`. A seed that lands but whose GUID cannot be parsed is never cleaned up. The next session's sweep would catch it, but only after 30 minutes. Fix: retry the seed on contention, and enter the `try` before the GUID asserts, or best-effort delete by marker.
3. **Delete path has no mock test.** `_delete_by_guid_code` (`:169-180`) and `_SWEEP_SCAN_CODE` are untested as strings. Fix: assert the generated code contains the sorted GUID set and the `startswith('TEST_seed_')` re-check, and that an empty selection yields no delete.
4. **Setup reads are unretried.** The `before` count read at `:273` has no contention retry, unlike cleanup.
5. **Scan cost.** `GetHeadword` runs per entry in `_SWEEP_SCAN_CODE` (`:160-164`). That is fine at 252 entries but slow on a large Target.

**Point-by-point:**
1. **Age-guard time basis: verdict is no Kind-safe comparison required for same-machine use, with P2-1 as hardening.**
   - The expression is `(DateTime.Now - x.DateCreated).TotalMinutes` at `:158,163`.
   - liblcm stamps `DateCreated` with local `DateTime.Now`, not UTC. Evidence: `D:/Github/_Projects/_LEX/liblcm/src/SIL.LCModel/DomainImpl/OverridesCellar.cs:142,358,376,546,1253` (constructors), `:225,:345` (reset paths), and `LcmCache.cs:487`.
   - The programmer's 81.3 min live reading is consistent with this.
   - Forcing `ToUniversalTime()` on an Unspecified-Kind value would add no safety, because .NET treats Unspecified as local.
   - The danger case you described (UTC-stored, UTC-positive offset) does not apply on this machine.
2. **Sweep delete path: verdict OK.**
   - It deletes by GUID set only, and re-checks the prefix in-module before `Delete` (`:174-178`).
   - It does not run when the selection is empty: `:240-243` returns before the write.
   - A `None` headword is handled by `or ''` (`:161`, `:147`).
   - The prefix check uses `GetHeadword`, which is the default vernacular writing system's headword. A mismatched writing system would only under-select, not over-select.
   - Every failure path warns and returns (`:236,249,255`), so the session is never blocked.
   - The delete path itself has not run live because no residue existed, so it is untested; see P2-3.
3. **Teardown: mostly OK.**
   - The absence asserts (`:337-342`) are the only hard state post-conditions, and they sit outside `finally`.
   - Counts are print-only (`:336`).
   - The `deleted TEST_ entry` message assertion (`:328-332`) is a third hard check on top of absence. It is redundant and brittle. Recommend dropping it, since the absence check already proves the outcome.
4. **Retry scope: OK.**
   - Retries fire only on the `project_locked` or `held_by_other` codes (`:98,109,112`) or the verdict text (`:114-118`), with waits of 15/30/60 seconds (`:97`).
   - Non-contention errors return at once (`:130-131`), and success is never contention (`:107`).
   - Worst case is 105 s per call, so about 17 minutes of sleeping across the sweep and four tests (about 14 minutes for the four tests' cleanup and absence calls, plus about 3.5 minutes for the sweep). That is acceptable for a rare contention case.
5. **Mock coverage: every claimed boundary has a test.**
   - Age 30 versus 29.99 is `test_issue92_fixture_helpers.py:19`.
   - Fresh seed ignored is `:24`.
   - Non-TEST entries ignored is `:27`.
   - `TEST_` but not `TEST_seed_` ignored is `:31`.
   - Non-contention errors not retried is `:94`.
   - The 15/30/60 list is pinned at `:92`.
   - The gap is the generated-code strings (P2-3).
6. **General QC: clean.**
   - Style, naming and docstrings are good, and there is no dead code.
   - The module only touches this run's seed or aged `TEST_seed_` entries.
   - It leaves no residue on Target beyond the P2-2 window.
   - `seed_gloss` is only used as the headword and gloss, so the marker match is safe.
   - Importing the live module from the mock test is safe, since `pytestmark` does not leak into the helper file.

**Files reviewed** (the e2e file and the helpers file are both under `D:/Github/_Projects/_LEX/FlexToolsMCP/tests/`):
- `test_issue92_write_path_e2e.py`
- `test_issue92_fixture_helpers.py`
- `D:/Github/_Projects/_LEX/FlexToolsMCP/specs/arch-deepening-2026-12/reviews/cycle14-492-lex-programmer.md`
- `D:/Github/_Projects/_LEX/liblcm/src/SIL.LCModel/DomainImpl/OverridesCellar.cs`

I did not read the `CAMPAIGN.md` "Live-test assumptions" paragraph or the cycle 13 QC file; the review rests on the task text and the programmer's report.

**Pattern audit gate:** N/A. This is test-only and not a bugfix.
**Live-LCM evidence gate:** N/A for production code. The programmer's report cites a live run of 4 passed on Target with pre and post state of 252 entries and 0 `TEST_` headwords, but I did not find or check a `specs/.../evidence/live-*.md` artifact or `tests/live_status.json`.
