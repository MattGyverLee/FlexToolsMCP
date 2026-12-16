# Cycle 5 live verification: run_module queue (T017, refs #499)

Branch project-access-queue at 01aaf67 (code under test: 2f6a9bf and earlier; no product code changed).
Python: C:\tmp\paq-venv-4131 with PYTHONPATH = this worktree's src. FLEXLIBS_REQUIRE_LIVE=1 on every run.
Every pytest exit code below is pytest's own (written with `echo EXIT=$?` right after pytest, no pipe).

Tests: `tests/test_project_queue_live.py` (marked requires_flex). Harness: `tests/live_support/queue_server.py`
(one child = one "server process": loads the API index, then calls the real `handle_run_module` /
`handle_flextools_grammar_health` in-process) and `tests/live_support/queue_live.py`.
Disposable copies of Sena 3 (`CP4-Scratch-Q...`), sharing ON (`projectSharing="true"`) and OFF, all deleted
at the end (checked: none left). One temporary `FLEXTOOLSMCP_QUEUE_DIR` per test, shared by all children
of that test; the real one under %LOCALAPPDATA% was never used.

## Setup facts (asserted, not assumed)
- Real mutex check ON. `tests/conftest.py` sets `FLEXTOOLSMCP_LCM_MUTEX_CHECK=off` in the pytest process;
  the live tests remove it (autouse fixture, monkeypatch.delenv, asserted absent) and `child_env()` pops it
  for every child. Every child logs its `start` line with `mutex_check_env=None` and the test fails if any
  does not. Proof the real checker ran: each child's timeline has `mutex_wait_begin ... custom_checker=False`
  and `mutex_probe name='<open_name>_Mutex' state=free|missing` plus the machine-wide
  `C:_ProgramData_SIL_WritingSystemRepository_3` (state only; `OpenMutex`, never held more than a moment).
- For T13 (existing tests, which have no delenv) a tiny pytest plugin outside the repo
  (`C:\tmp\paq-live-plugin\paq_realmutex.py`, `-p paq_realmutex`, `trylast` configure) pops the variable after
  conftest; it printed `FLEXTOOLSMCP_LCM_MUTEX_CHECK=None` at start.
- API index loaded before every run_module call (`index_loaded entities=125` stamp in every child; the
  stdio servers print "Loaded APIs: ... Flexicon 4.13.1 (125 entities)").
- Source loaded by every child: `...\project-access-queue\src\flextoolsmcp\__init__.py` (stamped per child);
  T10 "main" children loaded a `git archive origin/main` copy (144c844) under C:\tmp (deleted after), not
  C:\tmp\paq-500-main. The venv launcher was `sys.executable` for servers and runners.
- Timeline stamps per step: `start`, `index_loaded`, `queued`, `acquired`, `mutex_wait_begin/probe/end`,
  `script_start` (= project open; carries the opened-marker `detached`/`attached`), `script_end`, `released`,
  `returned`, `ended`. Timelines are printed with `-s` and saved to C:\tmp\paq-live-evidence\*.txt.
- A write through a REAL stdio server needs the discovery gate: the first run returns
  `api_discovery_required` (inline discovery; nothing executed), the retry runs. In-process children do not
  hit it. T8 retries once and says so.

## Results

| Test | Mode | Expected | Observed | Result | Reps |
|---|---|---|---|---|---|
| T1 two confirmed writes | ON, OFF | no overlap; both edits in .fwdata and on a fresh open; 2nd result has `queue` | B script_start >= A script_end; both TEST_ entries in .fwdata and in a fresh-process read of headwords; B `queue {waited 11.0-12.2 s, ahead 0, project_turn}`, A none | PASS | 3 ON + 3 OFF |
| T2 read during write | ON, OFF | read waits, then sees edit | R script_start >= W script_end; read found the entry; R `queue.waited_seconds` > 1 | PASS | 3 + 3 |
| T3 two long reads | ON | overlap after first opens | first read marker `detached`; second script_start before first script_end | PASS | 3 |
| T3 two long reads | OFF | one after the other | first read marker `attached`; second starts after first script_end (turn kept to exit, CP2 behaviour) | PASS | 3 |
| T4 write during long detached read | ON | write gets in after read's open; edit survives read's close; read returns result | R `released` ~5.0 s (right after open/detach), W `acquired` ~8.5 s while R still sleeping (R ended ~40 s); edit in .fwdata before R closed, still there after, and in a fresh read; R success, no `teardown_warning` | PASS | 3 |
| T5 queue time excluded | ON, OFF | waits longer than own `timeout_seconds` (20), then succeeds | holder ~32 s; B `queue.waited_seconds` > 20, success, edit in .fwdata | PASS | 3 + 3 |
| T6 queued write times out | ON, OFF | `project_busy`, no `writes_committed`, edit not in .fwdata | `project_busy` reason `project_turn`, waited 5.08-5.14 s for `queue_timeout_seconds=5`; no `writes_committed` key at any depth; B never reached script_start; marker absent from .fwdata 4 s after A ended | PASS | 3 + 3 |
| T7a kill server, runner alive | ON, OFF | next caller gets the turn only after runner exits | chain (ON, rep 1): launcher 40276 -> server python 11240 -> runner launcher 17280 -> runner python 12500. Killed 40276 and 11240 only (by pid, all started by the test). Runner launcher and runner python stayed alive ~35 s; B stayed queued (no `acquired`) the whole time; B `acquired` within one poll (0.1-0.5 s, my liveness poll is ~0.3 s) of the runner python's exit; A's edit was still saved by the orphan runner (in .fwdata) | PASS | 3 + 3 |
| T7b kill server and runner | ON, OFF | turn frees at once | killed all four pids (launcher, server, runner launcher, runner python); B `acquired` 0.30-0.75 s after the kill, B then opened the project after a killed Master (stale lock/mutex) and succeeded (`queue.waited` ~3.2-3.5 s) | PASS | 3 + 3 |
| T8 two real stdio servers, progress token | ON, OFF | queued messages arrive; progress never falls | B got 5 notifications: `Queued for the project: 0 ahead (held by run_module)` x3 then heartbeat; values 0.1, 5.3, 10.3, 15.3, then 30.3 (heartbeat after the queue wait): never falls; B ran after A; edit saved | PASS | 3 + 3 |
| T9 kill detached read runner after an edit | ON | edit survives | R detached (marker `detached`), W saved its edit (in .fwdata 0.1-0.2 s after W returned), then all four pids of R killed; marker still in .fwdata 5 s later and in a fresh read | PASS | 3 |
| T10 raw LCM unit of work, write_enabled=False | ON, OFF | not worse than origin/main | Plain script (`set_String` visible): gate `unprotected_writes` refuses it on BOTH trees, nothing runs. Script spelled to dodge the static gate (`getattr(..., "set"+"_"+"String")`): runs on both trees, the raw unit of work completes, and the edit does NOT reach .fwdata on either (not after 12 s in ON, not in OFF). Branch == main | PASS (no worse) | 3 (ON, OFF, plain + evading each) |
| T11 names | ON | `<open_name>_Mutex` exists while a run is open, under the spelling given to OpenProject | caller passed `cp4-sCRATCH-qon-...` (swapped case), on-disk stem `CP4-Scratch-QON-...`: during the run `<stem>_Mutex` and `<stem>_CommitLogMetadata` exist, the caller's spelling variants do not; the queue's mutex check logged `open_name='<stem>'`; both gone afterwards | PASS | 3 |
| T11 names | OFF | (observation) | LCM created neither `<stem>_Mutex` nor `_CommitLogMetadata` with sharing OFF; the check still used the stem | PASS (observed) | 3 |
| T12 open/close read-only on real projects | n/a | both work | real Target: 0 entries, real Sena 3: 1462 entries; open+close ok, no `.fwdata.lock` left, `.fwdata` sha1 and size unchanged. No lock file existed on either beforehand (nothing open in another program) | PASS | 3 each |
| T13 existing live tests | OFF (issue92 copy), own copies (commit log) | pass | tests/test_issue92_write_path_e2e.py + tests/test_commit_log_section_live.py: 6 passed, exit 0, real mutex check (plugin), temp queue dir | PASS | 1 |
| T14 grammar scan | ON | detaches, normal result, a write gets in | scan `released` ~4.9 s (after open/detach); W `acquired` after that, W's whole script ran (8.9-10.1 s) while the scan was still running (scan returned 12.7-13.6 s); scan result has `checks_run`/`findings`, no `project_busy`; edit in .fwdata and in a fresh read | PASS | 3 |
| T15 60 s close watchdog | ON | result still reaches caller | script replaced `project.CloseProject` with an endless sleep after a detached open (marker `detached`); run returned `success: true` with `teardown_warning {type: CloseTimeout, writes_committed: False}` 62 s after script_end; real 60 s wait, no real hang | PASS | 3 |

Totals: pass 1 (T7, T8, T10, T11, T12, T15): 15 passed, exit 0; pass 2: 15 passed, exit 0; pass 3: 15 passed,
exit 0 (logs C:\tmp\paq-live-pass{1,2,3}.log). Repetition run of T1-T6, T9, T14 (REPS=3): 39 passed, exit 0
(C:\tmp\paq-live-reps.keep). T13: 6 passed, exit 0.
Failures met on the way, all in my tests, none in product code: (a) T4 first draft read a stamp the still-running
read had not written; (b) T11 OFF asserted a mutex that LCM does not create with sharing OFF (design says ON);
(c) T8 first draft hung waiting for A because a real stdio server answers `api_discovery_required` to the first
write; (d) T10 first draft used a property `ILangProject.Name` that does not exist, and a git-bash path.

## Findings worth a look (none blocks)
1. Orphan write runner keeps the turn through the venv launcher (T7a): confirmed live. The inherited handle
   sits in the runner launcher AND the runner python; B only got the turn when the runner was gone.
2. T7a timing resolution: B's `acquired` precedes my "runner gone" observation by up to 0.5 s because the
   liveness poll (`tasklist`) is that coarse; it cannot say whether the turn freed with the launcher or the
   python process (they die together). It does show 30+ s of refusal while the runner lived.
3. A read-only run that gets past the static gate and opens its own unit of work changes nothing on disk,
   on either tree, in both modes. The static `unprotected_writes` gate is what stops the plain form.
4. Sharing OFF: LCM makes no `<stem>_Mutex`; the D4 check is a no-op there (state `missing`/`free`).
5. A write through a real stdio server needs one `api_discovery_required` round trip first. Not a queue issue.

## CP2 live gate: pass
Every claim T1-T15 was observed in real .fwdata files, with the real mutex check on, in both sharing modes
where the design says both; run counts above; exit codes 0; no disposable copies left.

## Not tested
- A real FLEx window open on the project (queue vs a human); a project opened under a different spelling by FLEx.
- Sharing OFF detach (CP3, T023): OFF reads correctly keep the turn to exit; nothing detaches there.
- The 60 s watchdog on the grammar-scan runner, and on a genuine (unforced) hang; T15 forced it on a
  run_module read only, by replacing `CloseProject` after the detached open.
- T9 with sharing OFF (no detach exists there); T7 only through write runners (reads do not inherit the turn).
- Kill timing at the exact instants of open/close (only mid-script kills); abandoned `_Mutex` clearing path
  (T7b opened after a killed Master and succeeded, but the clear branch is not asserted separately).
- T8 queued READ progress, and `queue_error`/`lcm_mutex` busy reasons (project_busy tested for `project_turn` only).
- Larger projects than Sena 3, and more than two servers.
