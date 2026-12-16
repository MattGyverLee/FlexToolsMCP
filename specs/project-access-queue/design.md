# project-access-queue: design

Issue #499. Branch `project-access-queue`. Written 2026-12-15 (cycle 1).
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

**Crash release.** The server takes the turn and the runner INHERITS the handle
(`STARTUPINFO.lpAttributeList["handle_list"]`). Prototyped 2026-12-15: with the
server killed, the turn stayed held until the runner exited, even through the
venv launcher; the waiting ticket vanished at once; an unrelated child did not
inherit it. So a closed session whose runner is still writing keeps its turn,
and a dead one never does.

## D2. Who holds the turn, and for how long

| Opener | Holder | Sharing ON | Sharing OFF |
|---|---|---|---|
| run_module, read or write | server, inherited by runner | whole run | whole run |
| grammar scan | server, inherited by runner | whole run | whole run |
| parse worker (try_word, parse_text, control requests) | the worker | open and close only | open to close, in slices |
| measurement worker | the worker | open and close only | open to close |
| filing worker | the worker | open and close only | whole job |
| sandbox / GenerateHCConfig | none | - | - |

- The sandbox generator opens an `LcmCache` on a COPY, so it needs no turn. It
  still takes the machine-wide mutex.
- **Sharing ON, open and close only**: workers already coexist with run_module
  there, and FR-061/SC-020 promises a parse batch does not block an edit. An edit
  now waits only for the batch's open or close.
- **Sharing OFF, slices**: today a write is refused while our own batch runs. Now
  the batch yields. At a word boundary, if another ticket is waiting and the slice
  is older than max(30 s, 3 x the last open + grammar load), the worker closes the
  project, gives up the turn and rejoins at the back. It never yields when nobody
  waits. Each yield is recorded in the run record, with whether the `.fwdata`
  changed meanwhile. One long word cannot be interrupted.
- **Filing, sharing OFF**: its one writable open is bound to the run, so it
  cannot yield and may run for hours. Others get `project_busy` AT ONCE, naming
  the filing run, instead of waiting out the limit first.
- Sharing is read once per open and kept for that open.

## D3. Where run_module takes the turn

Before the early access probe (execution.py ~4145), unless
`needs_lock and not confirmed`. That case always returns
`confirmation_required`, so it never launches and must not wait. The existing
`_decision` is then fresh for everything that reads it: the exclusive-access
gate, `shared_mode`, the backup's `live_peer` and the own-worker step. Release
right after `run_script_async` returns, and in the outer `finally`.
`validate_only` never waits; it reports the queue state.

## D4. The mutexes: a check, not a second queue (question 1)

A machine-wide turn of our own would duplicate SIL's mutex and would miss
FLEx and older servers. Instead the turn holder, before launching or opening,
checks both mutexes (zero-wait, every 500 ms) until free. Only turn holders
poll, so at most one poller per project. This wait counts as queue time.

- An ABANDONED mutex is cleared on purpose: acquire and release in one call.
  This covers `<ProjectName>_Mutex`, which nothing clears today. Whether that is
  safe before a WRITE is open question O1.
- The check is advisory. Another process can take the mutex between the check
  and the open, and that wait still counts against `timeout_seconds`. With one
  turn per project this is normally seconds.
- A read-only RUNNER gets the same 60 s close watchdog c74a89a gave workers. It
  prints its result before exiting. Write runners never do: their close commits.
  c74a89a covers parse workers only, not runners and not filing's `final_commit`.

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
5. Sharing ON, idle close: try for the turn on each idle tick; new work cancels the
   close. At shutdown, close without the turn after 2 s.
6. Filing's last save never depends on a turn: save first, then wait at most 30 s
   for the turn, then close anyway.
7. Filing's confirmed gate takes a short server-held turn for its probe and backup
   only. It releases it before the gate re-check, which needs the read worker.

Order for run_module writes: turn outside, `get_project_write_lock` inside.

## D7. Servers running older code (question 5)

They do not join. Against them, new servers behave as today: a write sees
`held_by_other` and is refused; a read open on an unshared project fails with the
existing diagnosis. The mutex check (D4) does see them. Remedy: restart old
sessions. Put this in the CHANGELOG.

## Question 3: can reads run in parallel?

Sharing OFF: no, LCM refuses. Sharing ON: yes once open, but each open reads the
whole project under `<ProjectName>_Mutex`. Reads are queued for the whole run.

**D-U1, for the user; does not block cycles 1-2.** On shared projects a long
read-only run_module now makes other sessions wait, where today they overlap.
- A (default, as asked): reads queue for the whole run.
- B: on shared projects, reads hold the turn only to open and close. Needs a
  signal from the runner when the project is open, and later reads still compete
  for CPU and memory.

Recommendation: A. It is what was asked for and fixes the incident. B can be
added later without changing the contract.

## Open questions

- **O1**: Is clearing an abandoned `<ProjectName>_Mutex` safe before a write while
  FLEx is attached? The dead process may have left the commit log half-written.
  Cycle 1, lex-domain. Until answered: clear for reads, refuse writes with
  `project_busy`.
- **O2**: Exact OS name and namespace of `<ProjectName>_Mutex` as `GlobalMutex`
  creates it. The class is in SIL.Core, not in liblcm. Cycle 1, lex-programmer.

## Standing rules this changes

`tests/test_parse_no_edit_blocking.py` (FR-061/SC-020) is amended in the same
commit as the worker change: sharing ON, a running batch body holds no turn;
sharing OFF, a waiting edit gets in within one slice plus one word.

## Not doing

Queueing sandbox runs; priorities between sessions; waiting for FLEx to close;
finding out why the original `Dispose` hung.
