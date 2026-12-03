# cycle4-474 programmer report

Status: DONE for #474 test; file-level PARTIAL (2 pre-existing tests fail on empty Target).
Commit: 867e8b1 (pushed, closes #474).

Live (Target, FLEXLIBS_REQUIRE_LIVE=1): new test `1 passed`; full file `2 failed, 1 passed`.
The 2 failures are the pre-existing setgloss/applysyncable tests: Target has 0 lexical
entries -> IndexError on entries[0] (environment precondition, not a regression; not weakened).

Pre/post (after reopen): 'TEST_474_pre_26840e0d' -> 'TEST_474_pre_26840e0d' (unchanged).
Test seeds its own TEST_ entry (Target empty), tracks by GUID (Hvo unstable across reopen),
deletes it in finally. Cleanup verified: Target entry count 0. Leaked TEST_dbg entries from
my debug runs were also deleted (count 0).
Mock suite: 5731 passed, 3 skipped, 120 deselected.
Evidence: specs/arch-deepening-2026-12/evidence/live-1a-P-A2.md
Index guard: clean after every run and commit.
Note: to make the other 2 pass, Target needs >=1 entry with a sense.
