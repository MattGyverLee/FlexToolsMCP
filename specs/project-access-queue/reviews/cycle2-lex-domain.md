# Cycle 2: lex-domain review of detach and mutex clearing

Saved by the main session from lex-domain's returned text (it cannot write files).
Source only; nothing was run. S = read in source, I = inferred. SharedXML =
SharedXMLBackendProvider.cs, XMLBackend = XMLBackendProvider.cs.

**Verdicts: rule 1 (detach) ACCEPT WITH CHANGES; rule 2 (clearing) ACCEPT WITH CHANGES.**

## Rule 1: detach

**a. Can it write or become Master again? Not by itself; only through a later Save.**
- Ways back to Master: Commit (SharedXML:420-427, even with nothing to commit),
  LockProject (340-355), RenameDatabase (XMLBackend:778-789). The timer is the only
  automatic caller (UnitOfWorkService.cs:176, 226-261) and StopSaveTimer stops it
  (183). Dispose never commits: ShutdownInternal (SharedXML:127-198) writes only if
  Master == self; the non-shared path only unlocks (XMLBackend:337-348). S.
- Hole: `UnlockCurrentProject` calls `Save()` first (ProjectLockingService.cs:40). If
  open left pending changes (`PrepareCache`, LcmCache.cs:310), they are written. Stop
  the timer first, and report if anything was pending. I.
- Stray `Save()` calls, e.g. ProjectBackupService.cs:60, would re-take Master (shared)
  or write without a lock (non-shared, guarded only by the mtime check, XMLBackend:523). S.
- Dispose calls `WritingSystemManager.Save()` (LcmCacheIDisposableInterfaceImpl.cs:122;
  WritingSystemManager.cs:412-425). Same as today, but the stale window is now hours.
  Whether it writes only changed writing systems is libpalaso behaviour, not seen. I.
- Smallest fix: before Dispose, `ws.AcceptChanges()` on every writing system (as
  LcmCache.cs:332 does), so Save is a no-op. I.

**b. Later loading: none for project data.** `.fwdata` is read once in
`ReadInSurrogates` (XMLBackend:169-261; SharedXML:108) and again only to write (543). S.
Writing-system LDML and the settings stores (XMLBackend:157-166) can be read lazily, so
those can mix old and new. I.

**c. FLEx opening an unshared project mid-parse: mostly good.** The user is not refused
and the reader holds no lock. Harms: results describe a stale lexicon, and the Dispose
writing-system save in (a). Result should carry `project_changed_during_run: true`, the
`.fwdata` mtime and size at open and at the end, and say the snapshot dates from open
and the run should be repeated. mtime is the main signal. I.

**d. Sharing on: a live peer is counted** by OtherApplicationsConnectedCount
(SharedXML:54-69, SharedBackendServices.cs:25). In FieldWorks that makes Send/Receive
loop on Retry/Cancel (FLExBridgeListener.cs:314), refuses adding custom fields
(XWorksViewBase.cs:715), warns in single-user dialogs
(SharedBackendServicesHelper.cs:27,44; FwXWindow.cs:1291) and refuses rename
(SharedXML:639). Same as today while a run is open; worse only if a detached worker is
kept alive across runs (#235). S.

**g. Commit log can fill: real, and a change from today.** S.
- Size 409,600,000 bytes, about 390 MiB (LcmSettings.cs:25, SharedXML:28). FieldWorks
  can override it from the registry (FieldWorks.cs:2664-2668); a mismatch between
  processes is a separate risk.
- Records are purged only up to the minimum peer Generation (SharedXML:518, 614). A
  reader's Generation advances only inside Commit (393), which the timer does about
  every 10 s today. A detached reader never advances it.
- When full: a non-Master writer throws (448-454); a Master silently skips the record
  (450-453) and other peers then throw "most recent unseen commit could not be found"
  (535-536).
- Exposure: bytes of objects changed since detach. Hours of normal editing is KB to
  tens of MB; a bulk import or mass edit during the parse could approach 400 MB. Rare
  but severe.
- Smallest fix, sharing on only: (1) never keep a detached worker alive while idle;
  (2) cap a detached run, e.g. 30 minutes, then re-open for a fresh snapshot or use the
  fallback that keeps the timer running; (3) do not call UnlockCurrentProject
  repeatedly as a tick: it reconciles foreign changes into the snapshot and briefly
  takes Master. The real fix is in LCM (SharedXML:419-434).

## Rule 2: clearing an abandoned mutex

**Premise.** Clearing does not touch shared memory. StartupInternal rebuilds metadata
only if it is unreadable or no other peer is alive (SharedXML:84-97). The hazard is an
owner that died mid-write: TryGetMetadata fails, the new metadata drops all peers and
the opener becomes Master (96-106), and a live FLEx then hits KeyNotFound at its next
Commit (393, 483, 499). S.

**e. Our detached reader is harmless there.** At close it is not Master, so it writes
nothing; RemovePeer on a missing key is a no-op; the delete is Unix only
(SharedXML:127-179). Only an accidental Commit would fail. S.

**f. Yes, a hole.** A FLExTools GUI, script host or Paratext plugin may be attached,
not Master, holding no lock and not named FieldWorks. S.
- Smallest fix: replace "no FieldWorks process" with a check for the named shared
  section `<Project>_CommitLogMetadata` (`MemoryMappedFile.OpenExisting`). Absent: no
  LCM process is attached, so clearing is safe. Present: do not clear, except for pids
  known to be our own detached workers. Better: read the peer pids in the metadata. I.

## Required changes
- Rule 1: the sharing-on policy in g; AcceptChanges before Dispose; report pending
  changes at detach; the changed-during-run flag in the result.
- Rule 2: the section-existence test replaces the FieldWorks process check; same rule
  for reads and writes; correct the stated reason.

## Main session notes for lex-lead (not lex-domain's)
- g(2) conflicts with the cycle 1 synthesis decision that a batch never changes grammar
  part-way. Capping and re-opening brings that back. Needs a ruling. An alternative to
  weigh: watch how much the project changes and end or warn, instead of a fixed time.
- The exact OS name of the `_CommitLogMetadata` section is inferred, not checked.
- "Except pids known to be our own" needs other servers' workers to be identifiable,
  not only this server's.

## User input for the cycle 3 synthesis (exact words, after seeing the summary above)

"yes, if the MCP is managing edits and releases cleanly in the same project, the only
long-running unknowns will be processes from FLEx or other projects."

Main session reading, not the user's words: treat MCP-to-MCP access as known and
coordinated through the queue, and keep the safeguards (change watching, the attached
check, the log-full risk) for programs outside it. Two conditions must hold first:
- "releases cleanly" is not true today: aclose kills after 5 s (#500);
- servers running older code do not join the queue, so they count as outside programs.
A large write by one of our own servers during a parse can also fill the log, but the
queue can see that one coming.
