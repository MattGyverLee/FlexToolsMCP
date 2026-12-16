# Cycle 6, lex-domain: wording, clear rule, sharing OFF (refs #499)

Returned as text at 25788a6; saved by the main session, reformatted only. Notes from the main
session are at the end.

NOT READ by the reviewer: SIL.Core's GlobalMutex and SimpleFileLock (not in the liblcm tree, so it
does not know what ReleaseLock deletes or how a mutex is "cleared"), IUndoStackManager.Save,
LcmCache dispose, project_queue.py beyond a grep, execution.py, runner_detach.py, worker_loop.py
beyond CommitLogFilling. Read in full: SharedXMLBackendProvider.cs; XMLBackendProvider.cs 100-730;
ProjectLockingService.cs; project_turn.py 100-260; summary.py; project_change.py.

## 1. Wording: CHANGE NOW (small)
- "Try again in a minute" is untrue when the holder is a parse run (hours): project_turn.py:203,
  :234, :244. "request" (:202, :244, :400) is programmer talk.
- Replace :244 with: "Project 'X' is being used by {a script | a parse run, which can take a long
  time | a grammar check}. I waited 60 seconds. Your script did not run and nothing in the project
  was changed." Add "Try again in a minute." only for kind run_module, grammar_scan, filing. For
  parse, step 1 = "A parse run is using this project. flextools_parse_status shows it;
  flextools_parse_cancel stops it."
- Progress (:400): "Waiting for another script or parse run to finish with project X (1 ahead of
  you)".
- The FieldWorks, TurnReleased and machine-wide texts are fine. "In use by python (process 77)" is
  OK as the technical tail.

## 2. Clear rule (T026): ACCEPT; CAN WAIT on the torn-write case
- Live peers are kept: CheckExitedPeerProcesses (Shared:288-331) puts live pids in m_peerProcesses.
  StartupInternal rebuilds the metadata only when none are alive (:87-88, :96-97). With our readers
  alive the opener joins them at FileGeneration (:100).
- Readers hold nothing to lose and the opener cannot write to them. When the log is full a
  non-master's Commit throws, but the master skips the log record and still writes to disk
  (:448-454). The reader then stalls, which is exactly CommitLogFilling.
- A dead master with Current > File (died after :481, before the async write at :499): Master is
  emptied by RemovePeer (:333-338). Startup makes the opener master (:102-106) and its first Commit
  or its shutdown applies the log records (:390-409, :142-157). Blocking on Current != File would
  only stop that repair. Do not add that gate.
- Torn metadata: SaveMetadata (:240-244) overwrites in place, so a death mid-save can leave a length
  prefix over mixed bytes. TryGetMetadata (:219-232) returns false only for a missing or zero prefix;
  bad content throws, the open fails, nothing is lost. A stable tear that decodes cleanly but omits a
  live peer that is not ours (FLEx) would later make that peer throw at Peers[m_peerID] (:393, :483).
  Any opener hits the same bytes, so the new rule does not add this. "Two agreeing reads" cannot
  detect a tear that stays the same. Note it in AS-BUILT.

## 3. Sharing OFF (T023): ACCEPT with one CHANGE NOW
- A read-only close writes nothing: ShutdownInternal (XMLBackendProvider:337-348) only runs
  CompleteAllCommits, then UnlockProject, which releases only if m_fileLock != null (:390-397).
  UnlockCurrentProject has already released and nulled it, so the close cannot remove a lock file
  that FLEx made later. The write time is touched only in WriteCommitWork / CopyTempFileToOriginal
  (:699-711), only after a write.
- CHANGE NOW: do not unlock if work could still be written. Check that the startup version ==
  ModelVersion (:449, :515: a pending migration writes) and that there are no uncommitted changes;
  otherwise keep the lock. After the unlock a write has no lock and only the weak mtime guard
  (:523-529).
- What FLEx shows: nothing. The lock is free (:371-377), so it opens, edits and saves normally. Its
  data is not at risk. If our close did try to write, a changed mtime stops it (:524-529), but a
  dialog appears (ReportProblem :492).
- Our check compares only the .fwdata stamp, so an edit FLEx has not yet written can read as
  "unchanged". Say that in the docs.

## 4. Never detach a run_module read with sharing OFF: ACCEPT
- The reason is right. UnlockCurrentProject itself runs Save and CompleteAllCommits
  (ProjectLockingService:40-41). Any later save by caller code goes through WriteCommitWork with no
  lock and only the mtime check, and shares the .tmp and .bak names with FLEx (:535, :686).
- With sharing ON detaching is safe: a committing peer re-locks as master (Shared:420-427), and the
  commit log is guarded by the mutex.
- Keeping the lock is worse only for a long read run: FLEx cannot open the project meanwhile. The
  cost is bounded by timeout_seconds. CAN WAIT.

## 5. Texts: CHANGE NOW
- The current warning ("out of date ... for example an edit in FieldWorks") is vague, and in
  project_change.py:29-35 the check can be a false positive from any edit.
- PROJECT_CHANGED_WARNING, replacement: "The project was edited after the parser loaded it, and those
  edits are not included in this result. If you have just fixed a rule or an entry, this result still
  reflects the old version. To check your fix, wait until no parse is running on this project (or
  cancel it with flextools_parse_cancel), then check the word again."
- CommitLogFilling (worker_loop.py:53-56), replacement: "This run stopped because the project was
  edited too heavily while it was running (for example by a large script or import in another
  program). The words checked before this point are saved. Start the run again; it will read the
  project as it is now. If it stops again, wait until the large edit has finished."
- "Wait a minute" is dropped because a rerun opens a fresh copy.
- Check that "words checked are saved" is true for a single-word check. If not, say "No result was
  recorded."

## Main session's notes

- Q3, the guard. In source, UnlockCurrentProject calls Save() and CompleteAllCommits() BEFORE it
  unlocks (ProjectLockingService:40-42), so pending work, a pending migration included, would be
  written while our lock is still held. Nobody has read what Save() does when nothing changed. The
  guard is cheap insurance: if the startup version differs from ModelVersion, or that cannot be read,
  stay attached. It needs a check BEFORE UnlockCurrentProject, because a read-only worker should not
  cause a write at all.
- Q1 and Q5: the texts are suggestions; check each against the code before using it, for example
  "your script" when the caller asked for a grammar check, and "the words checked are saved" for a
  single word.
