# Cycle 1 domain review: writes_committed

(Written by lex-domain, which has no write tool; saved here by the main session.
Main-session notes are at the end.)

Paths: EX = worktree execution.py (live file; c74a89a could not be diffed).
UOW = liblcm UnitOfWorkService.cs. US = UndoStack.cs. FP = flexicon
FLExProject.py.

**Q1: CONFIRMED that SaveOnIdle can save mid-run. #302's "false" is UNSAFE.**
- UOW:175-177 starts a 1 s timer whose SynchronizingObject is
  ui.SynchronizeInvoke.
- HeadlessLcmUI returns SingleThreadedSynchronizeInvoke (headless_ui.py:102).
  Its InvokeRequired is always false (SingleThreadedSynchronizeInvoke.cs:58-61).
- A System.Timers.Timer with InvokeRequired false runs the handler directly on a
  thread-pool thread. This is .NET framework behaviour, not in these sources.
- LastActivityTime is set once at construction and never touched
  (headless_ui.py:98,136), so the 2 s activity gate (UOW:258) stops blocking
  after about 2 s.
- The other gates are the 10 s gap since the last save (UOW:255) and state ==
  ReadyForBeginTask (UOW:240). Between per-operation units the state is
  ReadyForBeginTask, so a save can happen mid-script.
- Saved bundles stay in the undo stack. RecordSaved only zeroes the unsaved
  counter (US:134-137), so the count includes saved units, as wanted.
- Consequence: if a later save fails, or a conflict makes CloseProject raise
  FP_ConflictingSaveError (headless_ui.py:162), earlier units may already be on
  disk. classify_teardown_failure still says false for "save" and "pre_close"
  (teardown_recovery.py:130-131).
- pre_close is also nearly unreachable: _maybe_refresh_from_disk swallows every
  Exception (EX:3572), so close_started is set True right after (EX:3983).

**Q2: PARTLY WRONG. Reading the count before refresh is wrong.**
- Refresh() with a pending reconciliation calls RevertToSavedState
  (UOW:392-433). That undoes every unsaved unit, so the script's unsaved work is
  discarded.
- Undone bundles move to the redo stack and the count drops (US:633). A count
  read before refresh would still say >0 after the work was thrown away.
- Fix: read the count after refresh and immediately before CloseProject.
- Undo by the script lowers the count, so it is safe.
- A conflicting save under HeadlessLcmUI raises and lands in the close-failed
  path.
- Cannot tell from source how foreign changes merged by ChangeReconciler
  (UOW:430) affect the count. Needs a live check.

**Q3: CONFIRMED null is right for count 0, with a gap in the current code.**
- The count only sums undo bundles (US:971-978). Writes in the non-undoable
  stack are not counted. Custom-field and writing-system writes may not be
  either (not confirmed in source).
- A script that calls SaveChanges() keeps its bundles, so the count stays >0. A
  script that calls CloseProject() makes the later read fail: null. Commit()
  clears the stacks (US:744-755), leaving count 0: null.
- Gap: the count at EX:3910-3917 runs only after Main returns, so a script that
  raises never gets one. The read must move into the finally block.

**Q4: CONFIRMED false is safe.** OpenProject failure returns at EX:3703-3712,
before any script or write. Set it false explicitly there. Also set it false if
the exec of MODULE_CODE or the setup fails before Main starts. [See note 1.]

**Rule changes**
1. Read the count after _maybe_refresh_from_disk, just before CloseProject, in
   the finally block.
2. Change #302 "save" and "pre_close" from false to null when the script
   started. Keep false only for open failure or a script that never started.
3. TOOL-CONTRACT.md ~225 needs the same wording change.

**Live checks** (Target, Sena 3 or a temporary sandbox only)
- A write script that sleeps about 15 s between two creates, then crashes. Check
  disk to confirm SaveOnIdle committed the first.
- Open the same project in FLEx, cause a conflict, run a write script. Check the
  count after refresh.
- A script that edits a custom field and a writing system; check the count.
- A script that calls SaveChanges() itself.

**Plain wording**
- true: "Some of your script's changes were saved to the project, even though
  the run reported a problem. Do not run it again until you have checked what is
  already there."
- null: "We cannot tell whether any changes were saved. Look at the project
  before running it again."
- false: "The script never got to change anything, so it is safe to run again."

## Main-session notes

1. Q4's last sentence is unsafe as written. A bare script (no `Main`) does its
   writes during `exec(MODULE_CODE)`, so a failure inside that exec must not be
   `false`. "Script started" has to be set immediately before the exec.
