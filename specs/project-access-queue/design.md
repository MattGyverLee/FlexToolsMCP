# project-access-queue: design

Issue #499. Branch `project-access-queue`. Written 2026-12-15 (cycle 1), revised
after cycle 1: D2, D3, D4, D6, question 3.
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
- If the queue itself fails (directory not writable, API error), the run goes
  ahead without it, with a warning. The existing in-process write lock stays as
  the inner lock for writes.
- `FLEXTOOLSMCP_PROJECT_QUEUE=off` disables it.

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

1. `IUndoStackManager.StopSaveTimer()`
2. `ProjectLockingService.UnlockCurrentProject(cache)`

Both are public LCM API that FieldWorks itself calls. LCM has read the whole
project into memory by then, so the read carries on from that snapshot.

- Sharing OFF: `.fwdata.lock` is released, so others can open the project.
- Sharing ON: the process stops being Master. Step 1 is needed because LCM's
  idle-save timer runs in read-only processes too, about every 10 s. It calls
  `Commit`, which takes an empty Master slot even with nothing to save
  (`UnitOfWorkService.cs:174-263`, `SharedXMLBackendProvider.cs:419-434`).

**From source only. The cycle 2 live probe (T008) must pass before anything is built
on it.** Fallback if it fails: sharing ON, reads hold the turn to open and close;
sharing OFF, open to close, and a parse batch yields between words (the cycle 1
design, commit 9378085). If detach fails at run time, the same fallback applies,
without the yields.

| Opener | Holder | Turn held |
|---|---|---|
| run_module write | server, inherited by runner | whole run |
| run_module read, grammar scan | server, not inherited | until open and detached |
| parse and measurement workers | the worker | until open and detached |
| filing worker, sharing ON | the worker | open and close |
| filing worker, sharing OFF | the worker | whole job |
| sandbox / GenerateHCConfig | none (works on a copy; still takes the machine-wide mutex) | - |

So a quick read waits only for another process's open, or for a write run. It
overlaps a long parse in both modes, and the parse never has to yield.

**Filing, sharing OFF**, cannot detach: its writable open is bound to the run and
may last hours. Others get `project_busy` AT ONCE, naming the filing run.

**Costs**
- A read is a snapshot. It does not see edits made after it opened, and a batch
  never changes grammar part-way. Today a shared read picks up foreign edits about
  every 10 s, from a timer thread, while it is parsing. If `.fwdata` changed during a
  run, the run record says so.
- A worker kept open across runs (#235) could serve an old snapshot. It must reopen
  when `.fwdata` changed since its open, before a new run starts.
- FLEx can open an unshared project while one of our reads is running. Today it is
  refused. A worker that then needs to reopen cannot until FLEx closes.
- Overlapping reads each load the whole project: more CPU and memory.
- Reads wait for a whole write run, not just its open and close. Writes must be
  serialised with each other anyway, and a read during a write could miss its edits.
- On shared projects an attached reader pins the commit log (default 400 MB).

**What is serialised, and how it is proven**

| | Sharing ON | Sharing OFF |
|---|---|---|
| Opens by different servers | serialised | serialised |
| Write runs | serialised for the whole run | serialised for the whole run |
| Read against write run | read waits for the write; a write waits for the read's open | the same |
| Two read bodies | overlap | overlap |

Proof: two server processes, each step time-stamped. Serialised pairs must not
overlap and the second result carries `queue`. Overlapping pairs must overlap. Mock
tests first, then live on Target (ON) and Sena 3 (OFF).

## D3. Where run_module takes the turn

Before the early access probe (execution.py ~4145), unless
`needs_lock and not confirmed`. That case always returns
`confirmation_required`, so it never launches and must not wait. The existing
`_decision` is then fresh for everything that reads it: the exclusive-access
gate, `shared_mode`, the backup's `live_peer` and the own-worker step.

- **Writes** release right after `run_script_async` returns, and in the outer
  `finally`.
- **Reads** release when the runner signals that it is open and detached, or when it
  exits, whichever is first. The signal is a marker file named in the runner's
  environment. It says whether detach succeeded; if not, D2's fallback applies. The runner cannot release the turn itself: the venv launcher would
  keep an inherited copy open. If the server dies during those seconds the turn
  frees early; the worst case is one failed read open.
- `validate_only` never waits; it reports the queue state.

## D4. The mutexes: a check, not a second queue (question 1)

A machine-wide turn of our own would duplicate SIL's mutex and would miss
FLEx and older servers. Instead the turn holder, before launching or opening,
checks both mutexes (zero-wait, every 500 ms) until free. Only turn holders
poll, so at most one poller per project. This wait counts as queue time.

- **Abandoned `<ProjectName>_Mutex` (O1 settled).** Clear it, for reads and writes
  alike, only when no FieldWorks process is running, any lock holder is dead, and
  `.fwdata` exists. Otherwise do not open: keep checking until the queue limit, then
  `project_busy` with reason `lcm_mutex`. A missing `.fwdata` beside a `.bak` is
  reported as such.
  - Why reads too: every open may rebuild and save the shared metadata
    (`SharedXMLBackendProvider.cs:71-118`). With FLEx attached but not Master, that
    would drop FLEx's peer entry and break its next save.
  - A detached reader is alive but holds no lock, so it does not stop the clearing.
    It never commits, and its close only removes its own peer entry, so a metadata
    reset should not harm it. T009 checks this.
- The machine-wide writing-system mutex is still cleared as today (#302).
- Checking without permission to clear takes ownership of an abandoned mutex for a
  moment, then Windows marks it abandoned again. Accepted: a waiter gets the same
  "abandoned" answer it would have got anyway.
- The check is advisory. Another process can take the mutex between the check
  and the open, and that wait still counts against `timeout_seconds`. With one
  opener per project this is normally seconds.
- **Close watchdog for read runners**: the 60 s limit c74a89a gave workers, but only
  once the runner has detached. Without that, ending a read could lose other
  processes' edits (#500). Write runners never get one: their close commits.

## D5. Waiting, fairness and limits (question 2)

- FIFO, no priorities between processes.
- `queue_timeout_seconds` on run_module: default 300 for read runs and 60 for
  write runs, range 0-3600; 0 = do not wait. Writes wait less because an abandoned
  request still runs later (below), and a resubmit would then write twice. Separate from `timeout_seconds`, which starts only at launch.
- At the limit: `project_busy` (new, 50th code), retryable, nothing executed. It
  carries the holder, waited seconds, number ahead, reason (`project_turn` or
  `lcm_mutex`) and next steps.
- A result that waited carries `queue: {waited_seconds, ahead_at_start, reason}`,
  timeouts included. One that did not wait is unchanged.
- While waiting, progress notifications say so, if the client sent a token.
- Cancelling the tool call drops the ticket. A client that gives up WITHOUT
  cancelling leaves the request queued, and it will still run. This matters for
  confirmed writes; TOOL-CONTRACT.md must say so.
- Parse runs wait without a limit as stage `queued`, visible in
  `flextools_parse_status` and cancellable. Control requests and filing use 300 s.

## D6. Worker changes (question 4: no deadlock)

Rule: **no process waits for a turn while holding one, and no in-process lock is
held while waiting for a turn.**

1. Workers open the project before `ready` today, inside `WorkerPool._lock`
   (shared by ALL projects) and a 60 s startup limit. Waiting there would block
   every project and could deadlock a run_module releasing its worker. So workers
   send `ready` first and open on the first request.
2. An open failure is then answered per request, and must still reach the caller
   as the startup error does now. `_parse_one` calls `_ensure_project_open`
   outside its `try`; a failure there kills the worker loop. Fix this too.
3. The worker sends `turn` messages (`queued`, `acquired`). Time spent queued does
   not count against client timeouts (engine/agent 60 s, parameters 30 s, scope
   300 s, `filing_setup` 120 s) or the measurement bound. Otherwise a queued
   measurement would be killed and reported as too slow.
4. The wait loop keeps answering cancel, shutdown and stdin-closed.
5. A detached worker closes WITHOUT the turn, so nothing is added to the 5 s limit in
   `ParseWorkerClient.aclose`. LCM's own mutexes can still push a close past it; the
   kill is then safe for data, though it can leave a mutex abandoned.
6. Filing's last save never depends on a turn: save first, then wait at most 30 s
   for the turn, then close anyway.
7. Filing's confirmed gate takes a short server-held turn for its probe and backup
   only. It releases it before the gate re-check, which needs the read worker. That
   re-check must use a fresh open, not an old snapshot.

Order for run_module writes: turn outside, `get_project_write_lock` inside.

## D7. Servers running older code (question 5)

They do not join. Against them, new servers behave as today: a write sees
`held_by_other` and is refused; a read open on an unshared project fails with the
existing diagnosis. The mutex check (D4) does see them. Remedy: restart old
sessions. Put this in the CHANGELOG.

## Question 3: can reads run in parallel?

Yes, once detached, in both modes. Opens are still one at a time.

**D-U1, settled by the user's steer (2026-12-15):** "My hope is that queuing will
only be important for parser things which can take minutes. Hopefully other requests
like grabbing data will pass quickly enough that we won't have to worry about
queuing outside of Flex." Reads therefore do not hold the turn for the whole run.

## #500: edits that a killed read-only worker could lose

Sharing ON. The mechanism holds in source: a commit by a non-Master reaches only the
shared log, and the log vanishes with its last handle. One part of the issue is
wrong. It says a read-only worker writes the log out only at close. The idle-save
timer should do it about every 10 s, so the exposure should be about the last 10 s
of other processes' edits, or longer if the timer is starved. T008 measures it.

- Fix: detach. A process that is never Master has nothing of anyone's to lose.
- Not covered: a WRITE runner killed at `timeout_seconds` while it is Master.
- If it reproduces, the fix goes to main as its own small change, once the user
  approves; this branch then picks it up. It does not depend on the queue.

## Settled questions

- **O1**: see D4. lex-domain's "safe for a read" covered only the case with nobody
  attached.
- **O2**: the bare name `<.fwdata stem>_Mutex`, session-local, no escaping. A process
  in another Windows session is not seen.

## Standing rules this changes

`tests/test_parse_no_edit_blocking.py` (FR-061/SC-020) is amended in the same
commit as the worker change: in both sharing modes a running batch holds neither
the turn nor `.fwdata.lock`, so an edit waits only for the batch's open.

## Not doing

Queueing sandbox runs; priorities between sessions; waiting for FLEx to close;
finding out why the original `Dispose` hung.
