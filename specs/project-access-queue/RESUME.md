# Where to pick up (2026-12-16)

Session closed by the user in the middle of cycle 6. Issues: #512 (T100), #513 (parse workers),
#514 (filing), #515 (docs, final gate). #499 is closed. #500 is open, with its fix on main.

## State
- main (05628fe) has this branch up to 13a59fb, through PR #511, plus ea095d6. Parse workers in the
  queue are on main WITHOUT a live test.
- **On this branch, NOT on main:** 57425b6 (a project open in FieldWorks is no longer reported as an
  abandoned mutex; the hint no longer says to stop python.exe) and 3a29a26 (plain wording, launch
  flag). Merging to main needs the user's yes.
- Checked at 3a29a26: the queue, turn, contract and parse worker test files, 379 passed, exit 0.
  The last FULL mock suite was at 25788a6 (6568 passed, exit 0), before B2, the merge of main and D.
- CI on main: one Ubuntu failure, tests/test_flexicon_index_drift.py, because pyflexicon 4.14.0 is
  not on PyPI yet. The user accepts it for now.

## Next, in order
1. The rest of programmer D's brief: reviews/cycle6-plan.md lines 276-300, with what is left in
   reviews/cycle6-lex-programmer-d.md: test gaps A-P1a/b/c, T-P2a/b and the p1_1 timing; then T022
   (`queued` stage), T100, the full suite and validate_integrity.
2. Live gate for CP3 and CP2's gaps: cycle6-plan.md lines 307-337. Also its "Needs a live check" items
   from reviews/cycle6-lex-programmer-b2.md.
3. Final QC: cycle6-plan.md lines 342-358.
4. Back to lex-lead for cycle 7 = CP4, filing (#514); then CP5, close-out (#515).

The T097 to T099, T020, T021, T023, T024, T026 and T028 boxes in tasks.md are still open on purpose:
they are built, but CP2 and CP3 do not close before the live gate.

## Setup
- The scratch Python C:\tmp\paq-venv-4131 and the tree C:\tmp\paq-500-main were deleted. The plans
  name them: recreate the Python with `python -m venv`, then `pip install -r requirements.txt` and
  the test packages. Until 4.14.0 is on PyPI, install pyflexicon 4.13.1 by hand. Set PYTHONPATH to
  this worktree's src.
- Running tests can rewrite src/flextoolsmcp/index/liblcm files: revert them, never commit them.
- Standing rules: never open Claude-Swahili; never stop a process you did not start; live work only
  on Target, Sena 3 or disposable copies; push only to this branch.
