# Cycle 1: lex-domain ruling (O1 and batch yields)

Saved by the main session from lex-domain's returned text (it cannot write
files). Lightly condensed. The last section is the main session's, not lex-domain's.

**Summary.** Clearing an abandoned `<ProjectName>_Mutex`: (a) read-only open SAFE;
(b) write, nobody attached SAFE WITH CONDITION; (c) write, FLEx attached UNSAFE.
Batch yields: warn in the results when the project changed; do not stop the batch.

## Question 1

### What the source shows
`SharedXMLBackendProvider.cs` unless noted.

- Commit (377-488) holds the mutex while it writes the log record (470-474). It
  enqueues the XML write (479 -> `XMLBackendProvider.cs:457-467`) and saves
  metadata only at 481-485. The XML write runs later on CommitThread, taking the
  mutex in WriteCommitWork (490-502): temp file, then Move .fwdata to .bak, then
  Move temp to .fwdata (`XMLBackendProvider.cs:686-690`).
- A death before 485 leaves the log record or XML half done with metadata not
  advanced. The next Commit's check (423) compares only CurrentGeneration and
  FileGeneration, so it can miss this.
- Startup (71-118): if TryGetMetadata fails (219-232) it sets createdNew=true (92)
  and builds fresh metadata (96-97), dropping existing peers and the Master. It
  also resets if all peers are dead (86-88).
- Metadata is saved non-atomically (240-244).
- Dead peers are removed in CheckExitedPeerProcesses (288-331); RemovePeer clears
  Master (336).
- GlobalMutex is not in liblcm; no abandoned handling there.

### Inference
A named mutex and the shared memory vanish when the last handle closes. An
abandoned mutex therefore means some other process still has it open: FLEx, or a
hung process.

- **(a) SAFE.** Possible misread: after a torn metadata page the read comes from
  `.fwdata`, which may lack the dead process's last unflushed commit. Say so in
  the result.
- **(b) SAFE WITH CONDITION.** The mutex should not exist if nobody is attached. If
  it does, a hung process has it open: check that no process still holds the
  project. Also check that `.fwdata` exists; a `.bak` without a `.fwdata` means the
  crash fell between the two Moves. Refuse and report that.
- **(c) UNSAFE.** FLEx's shared memory is live and the dead peer may have left it
  inconsistent. A torn metadata read would make our open reset FLEx's peer and
  Master records. Keep `project_busy`. Clearing repairs nothing.

## Question 2 (inference; no source)

Record each yield with a changed/unchanged flag (hash, or size and mtime, before
and after). Warn in the results only when `.fwdata` changed, and mark the first
word parsed after each changed reload. Do not stop the batch. Wording:

> Project data changed during this run. Words from #N onward were parsed against a
> different grammar or lexicon than earlier words. Do not compare this run with
> others, or re-run affected words after the edits.

Give an unchanged run a plain "no change detected".

## Main session check: (a) needs a ruling for FLEx attached

Read in the source, not tested. `StartupInternal` (71-118) does not branch on
read-only: every open registers itself as a peer, may take Master, and calls
`SaveMetadata`. So the hazard given for (c), an open resetting FLEx's records after
a torn metadata read, applies equally to a READ open while FLEx is attached. (a) was
not asked or answered for that case.

A limit on the hazard: after a reset, Master is empty, so the open calls
`base.LockProject()` before `SaveMetadata`. If FLEx is Master and holds the
`.fwdata` lock, that call should fail before anything is saved. If FLEx is attached
but is NOT Master, it would not.

Also, a read open that becomes Master writes unseen foreign changes to `.fwdata` at
close (`ShutdownInternal`). Relevant to giving read runners a close watchdog that
exits mid-close (design D4): "read-only" does not guarantee that close writes nothing
when sharing is on. The same question applies to the worker watchdog in c74a89a.

## Main session finding: killing a read-only worker can lose other processes' edits

From source only, NOT reproduced. Sharing ON.

- Only the Master peer writes `.fwdata`. A non-Master commit goes to the shared
  commit log and stops there (`SharedXMLBackendProvider.cs` 478-479 runs
  `PerformCommit` only for the Master).
- The Master writes those edits out at its own next commit (390-409) or at close
  (`ShutdownInternal`). A read-only worker never commits, so for it: only at close.
- Any open can become Master, read-only included (`StartupInternal`).

So if a parse worker opened the project first, a later run_module write sits in the
log until that worker closes. If the worker is ended before then:
- with no other peer attached, the log should vanish with the last handle and the
  edit is lost, though run_module reported success;
- with another peer attached, its next commit throws "inconsistent state" (423-424).

This applies to the c74a89a close limit, whose docstring says "Nothing can be lost",
and to every other forced end of a worker (`ParseWorkerClient` calls
`_kill_process_tree` in two places). Not checked: how often those kills happen, or
what session exit does. Needs a live repro on Target or a sandbox, and a ruling
before D4's runner watchdog is built.

Filed as #500.
Likelier trigger than the 60 s limit: `ParseWorkerClient.aclose` kills after
`_GRACEFUL_SHUTDOWN_SECONDS = 5.0`. Used by `flextools_parse_release`, the write
gate's release of an idle worker, and server shutdown. Once workers wait for a turn
or a mutex to close (D6.5), 5 s is even easier to exceed. A worker closes by itself
when its queue empties (#223), so the exposure is writes made during a parse or
during that close.
