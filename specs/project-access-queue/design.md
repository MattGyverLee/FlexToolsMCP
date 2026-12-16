# project-access-queue: design

Issue #499. Branch `project-access-queue`. Written 2026-12-15 (cycle 1), revised
after cycle 1 (D2, D3, D4, D6, question 3), cycle 2 (D1-D6, #500), cycle 3 (D2, D4, #500)
cycle 4 (D1, D2, D3, D4, D5) and cycle 5 (D2-D6).
Line numbers are from c74a89a and will drift.

## Problem

Each Claude session runs its own server process. Requests to one FieldWorks
project from several servers reach LCM at once and block inside it, spending
the script's timeout on waiting.

LCM has TWO named mutexes that matter:

| Mutex | Scope | Held during |
|---|---|---|
| `C:_ProgramData_SIL_WritingSystemRepository_3` | every project on the machine | parts of open and close |
| `<ProjectName>_Mutex` | one project, sharing ON only | open (`SharedXMLBackendProvider.StartupInternal` reads the whole project inside it), each commit, and close |

The abandoned-mutex error in #499's body comes from the second one
(`StartupInternal`). Our `clear_stale_ws_mutex` knows only the first, which is
why `stale_ws_mutex_cleared` stayed false. That provider is used only when
sharing is on, so the project in the issue body was shared.

With sharing OFF, even a read-only open takes `.fwdata.lock`, so a second open
of any kind fails (docs/SHARED-MODE.md).

## Terms

- **Turn**: the right to open a project. At most one holder per project,
  machine-wide.
- **Ticket**: a place in the line for a turn.

## D1. Primitive: `server/project_queue.py`

- Root: `%LOCALAPPDATA%\flextoolsmcp\project-queue\`, overridden by
  `FLEXTOOLSMCP_QUEUE_DIR`. Not `~/.flextoolsmcp`: `test_envelope_sweep.py`
  watches that. Every test sets the override, including for child processes.
- One directory per project, keyed by a hash of the normalised `.fwdata` path
  (`get_project_fwdata_path`), or of the case-folded name if there is none.
- `turn.lock`: opened with share mode 0. Open handle = turn held.
- `<time_ns>-<pid>-<rand>.ticket`: opened with FILE_FLAG_DELETE_ON_CLOSE, so it
  disappears when its process dies. Sorted names give FIFO order.
- `holder.json`: an ordinary advisory file, written atomically by the holder
  after it takes the turn: server pid, runner/worker pid, kind (`run_module`,
  `grammar_scan`, `parse`, `filing`), op or run id, start time. Never script
  text. Trusted only while `turn.lock` is held. It survives a server crash, so
  a turn kept alive by an orphan runner can still be named.
- A waiter takes the turn when its ticket is first and `turn.lock` opens. If the
  first ticket has not taken a FREE turn for 10 s (frozen process), the next may.
- Windows uses ctypes. POSIX (smoke tests only) uses `fcntl.flock`.
- Polling runs off the event loop.
- If the queue cannot be joined at all (directory not writable, API error), the run
  goes ahead without it, with a warning. The existing in-process write lock stays as
  the inner lock for writes.
- If it fails AFTER joining, it retries, then raises `QueueError`: somebody else may
  hold the turn. Writes (run_module, filing) stop with `project_busy`, reason
  `queue_error`, nothing executed. Reads, parse runs included, go ahead with a
  warning and without the mutex wait: that is what they do today, and a read cannot damage
  anything.
- **The spelling rule: one string, `open_name`.** LCM builds its mutex, section and
  commit-log names from the exact string passed to `OpenProject`, and Windows object names
  are case-sensitive (seen live for mutex and section, T084 and T090).
  - An opener fixes `open_name` once, opens with it, and passes the same string to the mutex
    wait and the clear rule. Those build both names from it and never look the spelling up
    again. The argument is required, and the mutex name alone cannot be overridden.
  - Our openers all use `on_disk_project_stem(...)`. That is the string FLEx should have too,
    since it opens files found on disk (not tested with a real FLEx window). If the on-disk
    spelling cannot be read, the caller's string is used for the open AND the check, with a
    warning.
  - `open_name` is only for opening and for LCM's names. The queue key, the access probe, the
    backup and the in-process write lock keep the project name they use today.
  - An outside program that opened `sena 3` has its own mutex, section and commit log. We do
    not see its mutex as busy, and LCM would not either. `.fwdata.lock` ignores case, so two
    Masters are still impossible: while it is Master, our open fails with "locked" and
    nothing is written, even with sharing on (from source: `SharedXMLBackendProvider.
    StartupInternal`, `XMLBackendProvider.LockProject`). Our "project changed" warning would
    miss its edits. All of this is so today; nothing here makes it worse.
- With `max_wait=None`, a waiter behind two frozen tickets is told so (`stalled`, after
  60 s of a free turn). It never skips two. Built with its first caller (T022).
- `FLEXTOOLSMCP_PROJECT_QUEUE=off` disables it, the D4 wait included.

**Crash release (writes).** The server takes the turn and the runner INHERITS the
handle (`STARTUPINFO.lpAttributeList["handle_list"]`). Prototyped 2026-12-15: with
the server killed, the turn stayed held until the runner exited, even through the
venv launcher; the waiting ticket vanished at once; an unrelated child did not
inherit it. So a closed session whose runner is still writing keeps its turn, and
a dead one never does. Reads do NOT inherit it (D3).

## D2. Who holds the turn, and for how long

**Rule: a read holds the turn only until its project is open and DETACHED. A write
holds it for the whole run.** The same in both sharing modes.

**Detach** means, right after a read-only open:

1. Check `IUndoStackManager.HasUnsavedChanges`. If true, do not detach: step 3 would
   save those changes. Log it.
2. `IUndoStackManager.StopSaveTimer()`
3. `ProjectLockingService.UnlockCurrentProject(cache)`

If step 3 fails, the process may still be Master with no save timer, and LCM has no
public way to restart it. So close the project and open it again without detaching.

All are public LCM API; FieldWorks itself calls 2 and 3. LCM has read the whole
project into memory by then, so the read carries on from that snapshot.

- Sharing OFF: `.fwdata.lock` is released, so others can open the project.
- Sharing ON: the process stops being Master. Step 2 is needed because LCM's
  idle-save timer runs in read-only processes too, about every 10 s. It calls
  `Commit`, which takes an empty Master slot even with nothing to save
  (`UnitOfWorkService.cs:174-263`, `SharedXMLBackendProvider.cs:419-434`).

**Confirmed live**: both modes with a stand-in reader (cycle 2); the real worker, run_module
reads and the grammar scan with sharing ON (cycles 4 and 5). Not tested: real FLEx, larger
projects. If detach is skipped or fails at run time, a run_module or scan read keeps the turn
until its process exits. A worker that stays attached gives the turn up after its open with
sharing ON and closes without it, as it does today; with sharing OFF it keeps it to the close.

**Sharing OFF: only our parse workers detach (CP3, T023). run_module reads and the grammar scan
never do** (ruled after cycle 5; this replaces "runners and workers together").
- A run_module read runs the caller's own code. With sharing ON a late save by that code is
  safe: LCM takes the lock and merges others' changes first. With sharing OFF a process that has
  let go of the lock still saves, with no lock (`XMLBackendProvider.WriteCommitWork` checks only
  the file's time). FLEx, open at that moment, could then no longer save its own work.
- The parse worker runs only our code, which never saves. Its close cannot remove a later
  program's lock: `UnlockProject` does nothing once the lock has been given up.
- Cost: with sharing OFF, two run_module reads run one after the other, and a parse waits for a
  run_module read before it opens. Neither ever waits for a parse run, which is the user's aim.

| Opener | Holder | Turn held |
|---|---|---|
| run_module write (`write_enabled`, see D3) | server, inherited by runner | whole run |
| run_module read, grammar scan, sharing ON | server, not inherited | until open and detached |
| run_module read, grammar scan, sharing OFF | server, not inherited | whole run |
| parse and measurement workers | the worker | until open and detached |
| filing worker, sharing ON | the worker | open and close |
| filing worker, sharing OFF | the worker | whole job |
| sandbox / GenerateHCConfig | none (works on a copy; still takes the machine-wide mutex) | - |

So a quick read waits only for another process's open, or for a write run. It
overlaps a long parse in both modes, and the parse never has to yield.

**Filing, sharing OFF**, cannot detach: its writable open is bound to the run and
may last hours. Others get `project_busy` AT ONCE, naming the filing run.

**A restricted word must be parsed on the open that resolved it (T100).** `try_word` at level
`restricted` first turns the caller's morphs into object numbers, then sends the parse as a
separate request. LCM renumbers objects on every open, and an idle worker closes between the
two. Today the gap is milliseconds. Once the worker queues to reopen, a write can run inside the
gap, and the numbers can then mean other morphs, with no error. The worker names each open; a
restricted parse says which open its numbers come from, and a mismatch resolves again.

**Costs**
- A read is a snapshot. It does not see edits made after it opened, and a batch
  never changes grammar part-way. Today a shared read picks up foreign edits about
  every 10 s, from a timer thread, while it is parsing. If `.fwdata` changed during a
  run, the run record says so.
- A worker kept open across runs (#235) could serve an old snapshot. At the first word of a new
  run, with no OTHER run open, it reopens unless the change check says "unchanged". While
  another run is open it cannot reopen; the result then carries the warning.
- FLEx can open an unshared project while one of our reads is running. Today it is
  refused. A worker that then needs to reopen cannot until FLEx closes.
- Overlapping reads each load the whole project: more CPU and memory.
- Reads wait for a whole write run, not just its open and close. Writes must be
  serialised with each other anyway, and a read during a write could miss its edits.
- On shared projects a detached reader pins the commit log (409,600,000 bytes). See
  below.

**Commit log (sharing ON).** While a detached reader is attached, LCM cannot discard
other processes' changes from the log. When it is full, the Master still saves to
`.fwdata`, but every other process's save fails with an error
(`SharedXMLBackendProvider.Commit`). Example: FLEx, if it opened after our filing worker.
The risk grows with the amount changed, not with time, so there is **no time limit and
no re-open part-way**. The reader checks `LogLength` at word boundaries. At 50% of the
log it ends the run early through the normal failed-run path, keeps the results so far,
says the project changed too much and that the run should be started again, and closes. That covers our own large writes,
FLEx and other programs alike, and a run still never mixes two grammars. Workers already
close when no run is open (#223); a detached worker must never be kept open idle.
run_module reads are bounded by `timeout_seconds` and are not watched.

**Snapshot results say so.** If the project changed after the open, the result warns, and
says it describes the project as it was at the open. Sharing ON: compare the log's
`CurrentGeneration` with our own peer's `Generation`, because an edit can reach `.fwdata`
10 s late or more. Sharing OFF: compare the size and time of `.fwdata` with those noted
just before the open. A failed read means "unknown", never "unchanged". **The same holds for a
detached run_module or scan read (T097, missed in CP2)**: just before its close the runner
compares the two generations, and a change adds `project_changed_since_open: true` and a warning
that gives the time of the open. With sharing OFF those reads keep the lock, so nobody else can
change the project. This matters most for a single word checked during a batch, right after an edit meant to fix it.

**Writing systems and custom fields.** A writing-system edit made by another process while
a reader is attached survives the reader's close, in both modes (T085, 3 of 3 each), so no
`AcceptChanges()` is needed. A custom field should survive too, from source: LCM loses one
only when a process that is not Master adds it, a writer beside a detached reader IS the
Master, and the reader never commits. T090 tests it live. So our own detached worker is no
reason to refuse either kind of script. FLEx being open still is.

**What is serialised, and how it is proven**

| | Sharing ON | Sharing OFF |
|---|---|---|
| Opens by different servers | serialised | serialised |
| Write runs | serialised for the whole run | serialised for the whole run |
| Read against write run | read waits for the write; a write waits for the read's open | the same |
| Two run_module reads | overlap | one after the other |
| Parse run against any other run, once the parse has opened | overlap | overlap (from CP3) |

Proof: two server processes, each step time-stamped. Serialised pairs must not
overlap and the second result carries `queue`. Overlapping pairs must overlap. Mock
tests first, then live on Target (ON) and Sena 3 (OFF).

## D3. Where run_module takes the turn

Before the early access probe (execution.py ~4214), unless
`needs_lock and not confirmed`. That case always returns
`confirmation_required`, so it never launches and must not wait. The existing
`_decision` is then fresh for everything that reads it: the exclusive-access
gate, `shared_mode`, the backup's `live_peer` and the own-worker step.

- **"Write" means `write_enabled=True`, not `needs_lock`.** A write-enabled script that
  certifies read-only still opens writable and can commit (#99). It keeps the turn for the
  whole run, its runner inherits it, and it never detaches.
- **Writes** release right after `run_script_async` returns. Every run also releases in the
  outer `finally`, which covers the refusals between the turn and the launch
  (`requires_exclusive_access`, `project_locked`, own worker busy) and a cancelled call.
- The logic lives in a new module, `server/project_turn.py`; execution.py only calls it. The
  launch options reach `run_script_async` through a ContextVar, so its signature and its two
  call sites stay as they are (about 30 test fakes copy that signature).
- Both the turn and the D4 mutex wait come before the probe and the backup, so before
  `_runner_may_have_launched = True` (~4509). Every `project_busy` is returned from there,
  and never carries `writes_committed`, not even as null.
- The runner opens with `open_name` (D1), the same string D4 checks. It is worked out once,
  before the runner script is written.
- **Reads** release when the runner signals that it is open and detached, or when it
  exits, whichever is first. The signal is a marker file named in the runner's
  environment. It says whether detach succeeded; if not, or if it never appears, the turn
  is kept until the runner exits. The runner cannot release the turn itself: the venv launcher would
  keep an inherited copy open. If the server dies during those seconds the turn
  frees early; the worst case is one failed read open.
- **The detach code is embedded in the runner script**, like the teardown and output helpers.
  The text is taken with `inspect.getsource` from the #500 functions, so there is one copy.
  Importing their module in the runner would add about 1.1 s to every read and load the
  server's own packages into the user's script.
- Warnings from the queue, the spelling lookup (D1) and the mutex wait go into the run's
  `warnings`. Nothing else reports a spelling that could not be confirmed.
- `validate_only` never waits; it reports the queue state.

## D4. The mutexes: a check, not a second queue (question 1)

A machine-wide turn of our own would duplicate SIL's mutex and would miss
FLEx and older servers. Instead the turn holder, before launching or opening,
checks both mutexes (zero-wait, every 500 ms) until free. Only turn holders
poll, so at most one poller per project. This wait counts as queue time.

- **Abandoned `<ProjectName>_Mutex`.** Clear it, for reads and writes alike, only when the
  shared section `<ProjectName>_CommitLogMetadata` does not exist (no LCM process is
  attached), any lock holder is dead, and `.fwdata` exists. Otherwise do not open: keep
  checking until the queue limit, then `project_busy` with reason `lcm_mutex`. A missing
  `.fwdata` beside a `.bak` is reported as such.
  - The section check replaces "no FieldWorks process is running", which missed FLExTools
    and other hosts. T084 saw it work on a live process, sharing ON.
  - **Both names come from `open_name` (D1).** A program that opened `sena 3` never meets
    `Sena 3_Mutex`, so clearing that one cannot harm it, and a live Master under any
    spelling still blocks clearing through `.fwdata.lock`.
  - Why at all: if the dead process left the metadata unreadable, the next open rebuilds
    it and drops every attached process, whose next save then fails.
  - **Our own detached readers also block clearing, until T026.** The section says that
    somebody is attached, not who. Parse runs stay attached for hours, so one killed script
    would stop every later one until the parse ends. T026 adds the exception: clear when the
    metadata can be read in full and every attached pid is either dead or a registered detached
    parse worker of ours, from any session.
    - The list of pids is in the section itself: one protobuf message (`CommitLogMetadata.cs`),
      small enough to decode without LCM. Any byte that does not decode means "do not clear".
    - A parse worker registers after it has detached, with a file that vanishes with its
      process, like a ticket. Attached but not yet registered therefore blocks: the safe side.
    - run_module reads do not register. They last minutes.
    - Nobody can attach meanwhile: attaching needs the abandoned mutex.
- The machine-wide writing-system mutex is still cleared as today (#302).
- Checking without permission to clear takes ownership of an abandoned mutex for a
  moment, then Windows marks it abandoned again. Accepted: a waiter gets the same
  "abandoned" answer it would have got anyway.
- It runs right after the turn is taken, before the access probe and the backup. So a
  timeout there can never be reported as "changes may have been saved".
- The check is advisory. Another process can take the mutex between the check
  and the open, and that wait still counts against `timeout_seconds`. With one
  opener per project this is normally seconds.
- **Close watchdog for read runners**: the 60 s limit c74a89a gave workers, but only
  once the runner has detached (so with sharing ON only). Without that, ending a read could lose other
  processes' edits (#500). Write runners never get one: their close commits.

## D5. Waiting, fairness and limits (question 2)

- FIFO, no priorities between processes.
- `queue_timeout_seconds` on run_module: default 300 for read runs and 60 for
  write runs, range 0-3600; 0 = do not wait. Writes wait less because an abandoned
  request still runs later (below), and a resubmit would then write twice. Separate from `timeout_seconds`, which starts only at launch.
- At the limit: `project_busy` (new, 50th code), retryable, nothing executed. It
  carries the holder, waited seconds, number ahead, reason (`project_turn`,
  `lcm_mutex` or `queue_error`) and next steps.
- The limit covers the turn and the mutex wait together.
- A result that waited carries `queue: {waited_seconds, ahead_at_start, reason}`,
  timeouts and refusals included. One that did not wait is unchanged.
- While waiting, progress notifications say so, if the client sent a token. The progress value
  must not fall when the run's own heartbeat starts.
- **Words for the user (T099).** Say "being used by a script / a parse run / a grammar check",
  not "turn", "LCM mutex" or "held by run_module"; the technical names stay in the detail. For
  reason `lcm_mutex`, name the program when the lock file names a live one: for FieldWorks, close
  it or work on a copy; for anything else, wait or retry. If it cannot be named, list both. A
  busy MACHINE-WIDE mutex says nothing about this project: say that some program on this computer
  is opening or closing a FieldWorks project.
- `project_busy` is not a fault in the script, so it does not count towards the retry-loop
  detector.
- Cancelling the tool call drops the ticket. A client that gives up WITHOUT
  cancelling leaves the request queued, and it will still run. This matters for
  confirmed writes; TOOL-CONTRACT.md must say so.
- Parse runs wait without a limit as stage `queued`, visible in
  `flextools_parse_status` and cancellable. This adds an eighth member to the published stage
  list. Edges: `starting` -> `queued`; `queued` -> `starting` when the turn is taken, or `failed`
  or `cancelled`. Only a worker that really waits reports it. Control requests and filing use 300 s.

## D6. Worker changes (question 4: no deadlock)

Rule: **no process waits for a turn while holding one, and no in-process lock is
held while waiting for a turn.**

1. Workers open the project before `ready` today, inside `WorkerPool._lock`
   (shared by ALL projects) and a 60 s startup limit. Waiting there would block
   every project and could deadlock a run_module releasing its worker. So workers
   send `ready` first and open on the first request.
2. An open failure is then answered per request, and must still reach the caller
   as the startup error does now. `_parse_one`, `_drain_resolves` and `_drain_controls` all call
   `_ensure_project_open` outside their `try`; a failure there kills the worker loop. Fix all
   three. It must also end a batch at once: an error with no code counts as one bad word, so a
   project that will not open would be recorded once per word.
3. The worker sends `turn` messages (`queued`, `acquired`). Time spent queued does
   not count against client timeouts (engine/agent 60 s, parameters 30 s, scope
   300 s, `filing_setup` 120 s) or the measurement bound. Otherwise a queued
   measurement would be killed and reported as too slow. The measurement's first request
   (`parser_parameters`) is now what opens the project, and its errors are swallowed: it must
   wait for the open before the clock starts.
4. The wait loop keeps answering cancel, shutdown and stdin-closed. Shutdown ends the wait at
   once; it does not drain a queued run. A control request that has waited 300 s gets
   `project_busy`, even while a run goes on waiting.
5. A detached worker closes WITHOUT the turn, so nothing is added to the 5 s limit in
   `ParseWorkerClient.aclose`. LCM's own mutexes can still push a close past it; the
   kill is then safe for data, though it can leave a mutex abandoned.
6. Filing's last save never depends on a turn: save first, then wait at most 30 s
   for the turn, then close anyway.
7. Filing's confirmed gate takes a short server-held turn for its probe and backup
   only. It releases it before the gate re-check, which needs the read worker. That
   re-check must use a fresh open, not an old snapshot.
8. A detached worker holds no `.fwdata.lock`, so "our own worker is busy" can no longer
   be read from that file. Anything that still needs to know must ask the runner.

Order for run_module writes: turn outside, `get_project_write_lock` inside.

## D7. Servers running older code (question 5)

They do not join. Against them, new servers behave as today: a write sees
`held_by_other` and is refused; a read open on an unshared project fails with the
existing diagnosis. The mutex check (D4) does see them. Remedy: restart old
sessions. Put this in the CHANGELOG.

## Question 3: can reads run in parallel?

Yes: parse runs in both modes once detached, run_module reads with sharing ON. Opens are still
one at a time.

**D-U1, settled by the user's steer (2026-12-15):** "My hope is that queuing will
only be important for parser things which can take minutes. Hopefully other requests
like grabbing data will pass quickly enough that we won't have to worry about
queuing outside of Flex." So nothing waits for a read-only parse run to finish.

## #500: edits that a killed read-only worker could lose

**Reproduced in cycle 2**: sharing ON, our reader opened first, another process's edit was
lost in 6 of 9 early kills, and a third process's next save failed in 2 of 3. The window is
about 10 s before the kill. Not seen through the real `aclose()` in 3 tries.

**Change for main, independent of the queue (CP1b):**
- `parse/worker_real_backend.py`: the read worker (parse and measurement) detaches after
  opening, **sharing ON only**, decided from the backend type in use. One helper, reused
  by CP2. The c74a89a docstring is corrected.
- The "project changed" warning above, along the path `engine_changed_midjob` already
  takes (worker_loop, worker_client, runner, record, summary, run_log). Without it, a
  word checked after a fix could silently show the old grammar. A separate commit.
- Tests and one CHANGELOG entry.
- Kill limits (5 s, 60 s) stay. Once detached, a kill loses nothing. The kill was never the
  root cause; being Master was.
- Sharing OFF is left for CP3: no other process can have the project open there today, so
  nothing can be lost, and detaching changes FR-061 and filing.

**Visible side effects.** Today, when our worker is Master, its lock file reads as
`held_by_other`, so run_module writes are refused while a parse runs. The edits at risk are
therefore mostly FLEx's. Detached, there is no lock file:
- run_module writes get in during a parse (FR-061's promise);
- confirmed filing is no longer refused during a batch. The filing worker re-checks the
  grammar on its own fresh load, and (T088) the active parser;
- a change of active parser during a batch is no longer noticed by the batch itself. The
  general warning still fires;
- run_module may add a writing system or a custom field during a batch (see D2);
- `flextools_health` reports the project as `free` during a batch. It only reads lock files
  and never deletes one.

**Scope for main after cycle 3.** Added to T080 and T087, all because #500 makes the case
reachable or because the fault is in the new code itself:
- T088: the filing worker refuses when the active parser is not HermitCrab. Shown live:
  with the project switched to XAmple mid-batch, 138 HermitCrab analyses were still filed.
- T089: "unknown" is never recorded as "unchanged"; clearer warning text.
- T027: the 50% commit-log guard. Measured: 8-14 KB per word filed, so 5,000 words use
  10-17% of the log and about 30,000-50,000 during ONE parse run would fill it. That
  crosses the 10% line set here in cycle 2, and the failure it prevents is another
  program's save. If it needs more than the existing failed-run path, it waits and the
  user is told.

Not added: a limit on how often the change check runs (0.6 ms per word), a block on
writing-system and custom-field scripts, and the remaining P2s. `False` and `None` from the
change check look the same to a caller once T089 is in, so a skipped detach needs nothing.

**Not covered:** run_module and scan READS killed at their timeout (CP2, T015); a WRITE
killed while Master; real FLEx as the other process.

**Test trap found in cycle 3.** The live probe called run_module without loading the API
index, so the writing-system script was not recognised as a write and passed a gate that
would have refused it. Every live run_module test must load the index first.

**Separate fault found, not part of this feature.** Even with the index loaded, the
exclusive-access gate recognises `project.WritingSystems.Ensure` but not the singular
`project.WritingSystem.Ensure`, which flexicon also accepts. Such a script passes the gate
while FLEx has the project open. flexicon's own run-time guard may still stop it; not
tested. It needs its own issue.

**CP3 edits the same files.** It does not wait for the answer on #500. Every file the five commits
touch is byte-identical here and at 9b10ee5, so merging 9b10ee5 into this branch changes no file
and makes it a common ancestor (T101). If main later takes those same commits, unsquashed and not
re-picked, main merges here without conflicts. If it takes them in another form, conflicts in
those files are resolved to this branch's side. `detach_from_shared_project` itself is not changed.

Branch route: built here as commits that touch no queue file and apply cleanly to
origin/main. If the user agrees they are cherry-picked to main and this branch merges main;
if not, they ship with this branch. Nothing else in the plan changes.

## Settled questions

- **O1**: see D4.
- **O2**: the bare name `<.fwdata stem>_Mutex`, session-local, no escaping. A process
  in another Windows session is not seen.

## Standing rules this changes

`tests/test_parse_no_edit_blocking.py` (FR-061/SC-020) is amended in the same
commit as the worker change: in both sharing modes a running batch holds neither
the turn nor `.fwdata.lock`, so an edit waits only for the batch's open.

## Not doing

Queueing sandbox runs; priorities between sessions; waiting for FLEx to close;
finding out why the original `Dispose` hung.
