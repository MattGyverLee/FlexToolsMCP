# Cycle 5, lex-domain: queued run_module (refs #499)

Returned as text at eab953b; saved by the main session, reformatted only. The reviewer read
project_turn.py, models.py, design.md and LCM source, but NOT execution.py or runner_detach.py,
so Q1 and Q3 rest on the strings in the first two files plus the design.
**Read the main session's notes at the end before acting on Q3 and Q4.**

1. CHANGE NOW (wording only). "turn", "LCM mutex", "ahead in line" and "held by run_module" will
   not be followed by a linguist. Suggested:
   - Turn: "Project 'X' is being used by another FLExTools request (a parse run / a script that
     edits data). Nothing was run and nothing was changed. Try again in a minute."
   - Mutex: "Project 'X' is open in another program (FieldWorks, FLExTools or another AI session).
     Nothing was run and nothing was changed. Close that program, or retry."
   - Progress: "Waiting for another request to finish with project X (1 ahead)".
   - Drop the raw "LCM mutex <name>" from the message; keep it in the detail.
   - next_steps item 3: "wait longer (queue_timeout_seconds, at most 3600)".
   - The queue_timeout_seconds description is accurate but too dense. Lead with one plain
     sentence, then the cancel warning.
2. ACCEPT. 60 s for writes is fine because a resubmit could write twice. 300 s for reads is
   sensible but long when a write holds the turn: make sure progress messages appear.
3. CHANGE NOW. An assistant edits a word and then checks it in a second read, or a read overlaps
   another session's write that landed after the open: both would show old data. The result should
   say "Read from a copy taken at <time>; edits made since are not shown." Only when `.fwdata` or
   the commit-log generation changed, as design D2 says.
4. CHANGE NOW. Worse than before in sharing OFF, mixed in sharing ON.
   - ON: `Commit` finds Master empty, calls `base.LockProject()`, becomes Master and writes
     `.fwdata` through `PerformCommit` and the log (SharedXMLBackendProvider.cs:419-427, 478-485).
     It throws if another process holds `.fwdata.lock`.
   - OFF: `UnlockProject` (XMLBackendProvider.cs:390-397) only releases `m_fileLock`. A later
     commit saves `.fwdata` with no lock, so FLEx can open it and both write.
   - `StopSaveTimer` (UnitOfWorkService.cs:183-186) stops only the idle save. An explicit unit of
     work still commits.
   - Before, the read held the lock or Master role, so FLEx was refused. Recommend failing a
     read-only script's first unit of work after the detach, or at least warning.
5. ACCEPT. Another spelling gives another mutex and metadata, so our Master slot is empty.
   `base.LockProject()` (SharedXMLBackendProvider.cs:102-106, XMLBackendProvider.cs:371-375) then
   fails, because `.fwdata.lock` ignores case on NTFS, and throws `LcmFileLockedException`. That is
   before `SaveMetadata` at line 113, so nothing is written.
6. CHANGE NOW. "FieldWorks is open" should say close it or work in a copy; "another AI session"
   should say wait or retry. Today's mutex text blurs the two. They cannot be told apart there
   unless the lock holder's pid and process name can be shown. Otherwise say "another program or
   session" and list both remedies.

## Main session's notes (checked in source)

- Q3, first example: a second run_module read opens the project afresh, after the write has given
  up its turn, so it should see the edit. Live test 2 checks this. The second example (an edit
  landing during a detached read) is real and is what D2 covers. The wiring report does not list
  a "project changed" warning for run_module reads: confirm whether it is missing.
- Q4, sharing OFF: does not apply to CP2. `runner_detach.py` detaches with sharing ON only and
  reports `not_shared` otherwise, so the read keeps its lock and turn until exit. It matters for
  CP3 if sharing-OFF reads ever detach.
- Q4, sharing ON: a late commit first reconciles others' changes
  (SharedXMLBackendProvider.cs:395-417), and refuses on a real conflict. The read-only run could
  also commit this way before the detach existed. Live test 10 compares with origin/main; the
  ruling should wait for it.
