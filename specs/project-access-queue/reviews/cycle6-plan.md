# Cycle 5 synthesis and cycle 6 plan (#499)

**State:** pushed at cdf7b79. `design.md`, `tasks.md` and `.crew-handoff.json` are updated.

**One thing you did not ask for:** I merged 9b10ee5 (the five #500 commits) into this branch as 802e9ca.
- It changed no file; the tree hash is the same before and after.
- Main and `C:\tmp\paq-500-main` are untouched.
- If main later takes those exact commits through a merge commit or fast-forward, merging main here is conflict-free. If main squashes or cherry-picks them, resolve conflicts in those files to this branch's side.

## 1. Verdicts

- **CP1 closes.**
- **CP2 does not close yet, but it is close.** The live gate is green, with no P0 or P1. CP3 does not wait for these three fixes:
  1. **T097:** detached reads must say when the project changed after they opened it. The design promised this and CP2 missed it.
  2. **T098:** a write refused by `TurnReleasedError` must not say "may have been saved".
  3. **T099:** the wording.

## 2. Rulings

| Item | Ruling |
|---|---|
| QC P2-1, TurnReleasedError | Fix, T098 |
| QC P2-2, serialiser | Fix, T098 |
| QC P2-3, tests | Add the TurnReleasedError test only. Your note on the wrong bullet stands, and live T3 covers the marker |
| QC P2-4, embedded detach code | Add the completeness test, T098 |
| CP1 P2-3, a read skips the mutex wait after a QueueError | Accepted; now stated in design D1 |
| Domain Q1 and Q6, wording and FLEx versus others | Change, T099. Name the program when the lock file names a live one, otherwise list both remedies. A busy machine-wide mutex must not be described as "this project is open" |
| Domain Q2, 60 s and 300 s limits | Accept |
| Domain Q3, snapshot warning | Change, T097. You are right on the first example; the second is real |
| Domain Q4, late commit by a read-only script | Sharing ON: no change (T10, plus LCM merges others' changes first). **Sharing OFF: run_module reads and the grammar scan will never detach; only parse workers will.** LCM would save with no lock there, and FLEx could then no longer save its own work |
| Domain Q5, another spelling | Accept |
| Gaps to close in cycle 6 | `lcm_mutex` busy, queued read progress, abandoned-mutex clear, three servers, sharing-OFF detach |
| Gaps accepted | Larger projects, the 60 s limit on the scan runner, kills at the instant of open or close |
| Real FLEx window | By hand at CP5 (T044). No agent starts FieldWorks, because it could join the user's running one |

**The sharing-OFF ruling still meets the user's steer.** Nothing waits for a read-only parse run. The cost is that, with sharing OFF, two run_module reads run one after the other.

**New finding, T100 (from reading the code, not reproduced).** A restricted `try_word` turns morphs into object numbers in one request and parses in another, and the idle worker closes between them. LCM renumbers objects on every open. Main has this fault with a gap of milliseconds. Once workers queue, a write can run in the gap and the word could be tested against the wrong morphs. Fixed in cycle 6.

**Dependence on #500:** nothing in cycle 6 needs it on main. T028 no longer waits for it either.

## 3. Remaining cycles

Two after this one: cycle 7 (CP4, filing) and cycle 8 (CP5, close-out). I expect one more for fixes, because CP3 rewrites the worker's wait loop. What could add one:
- a P0 or P1 in the worker changes;
- the commit-log decoder not matching LCM live;
- #500 reaching main in a changed form.

## 4. Questions for the user

No new ones. The yes or no on the five #500 commits is still open and blocks nothing here. At CP5 they will be asked for a short check with a real FLEx window.

## 5. Notes for you when executing

- **Pre-commit stashes unstaged files during every commit.** With several agents in one worktree, that can lose edits. So in group 1, B1 and C each make their own worktree; only A uses this one.
- **After group 1:** run `git pull` here before group 2.
- **Groups 2 and 4:** save the QC and domain texts to the paths named in their prompts, but commit them only after lex-verification has returned. Group 3 reads those files, so save them before it starts.

```dispatch_plan
cycle: 6
rationale: close CP2 with three small fixes while parse workers join the queue; parallel programmers get separate files and worktrees, later ones run one at a time
groups:
  - mode: parallel
    tasks:
      - subagent_type: lex-programmer
        description: CP2 fixes T097 T098 T099
        prompt: |
          You are programmer A, cycle 6, FlexToolsMCP #499: a per-project queue so that requests from several MCP server processes wait their turn before they reach FieldWorks/LCM.
          Worktree: C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue, branch project-access-queue. Pull first.
          Read specs/project-access-queue/design.md (D2, D3, D5; it is the authority), tasks.md (T097-T099), reviews/cycle5-lex-qc-cp2.md and reviews/cycle5-lex-domain.md, including the notes at the end of both.

          YOUR FILES, and only these: src/flextoolsmcp/server/handlers/execution.py, handlers/grammar_health.py, project_turn.py, runner_detach.py, models.py; docs/TOOL-CONTRACT.md; tests/make_golden.py and the golden files it writes; tests/test_run_module_queue.py; tests/test_project_turn.py. Two other programmers work at the same time in their own worktrees on parse/* and project_queue.py. Do not edit those, nor parse/lcm_storer.py or parse/project_change.py. Do not edit CHANGELOG.md.

          T097. A run_module read, or a grammar scan, that DETACHED (sharing ON) works on a snapshot. Just before its close, also when the script failed, compare the commit log's CurrentGeneration with the peer's own Generation.
          - Embed the existing functions from parse/lcm_storer.py (CommitState, _int_member, _read_commit_state_once, read_commit_state) through runner_detach.build_detach_source, as the detach code is. Do not write a second copy.
          - Changed: the result carries project_changed_since_open: true and a warning such as: "This result comes from a copy of the project read at 14:32:05. The project has changed since then and those changes are not included. Run it again to see them." Use the real local time of the open. Do not reuse PROJECT_CHANGED_WARNING; its text is about parse runs.
          - Unchanged: no field. Unknown: no field and no warning; TOOL-CONTRACT says that a missing field is not a promise that nothing changed.
          - The check never raises and never changes success. Reads that did not detach, and writes, skip it.
          - Prove that the field and the warning survive to the caller through handle_run_module and through handle_flextools_grammar_health, not only in the runner.

          T098.
          - TurnReleasedError (raised by turn.launch_scope()) must give an error that says nothing was launched and nothing was written, with no "may have been saved" and no writes_committed. Add a test through handle_run_module.
          - _with_queue_block: use the same serialiser as json_response.
          - Test: exec the text of build_detach_source() in an empty namespace; assert that it defines every name in _WORKER_FUNCTIONS and every newly embedded name; that a detach on a fake SHARED cache returns "detached"; and that a fake sharing-OFF cache returns "not_shared". Runners must never detach with sharing OFF (design D2).

          T099, wording for a linguist. "turn", "LCM mutex", "ahead in line" and "held by run_module" leave every message, progress text and next step. The technical names stay in the detail fields.
          - Turn: "Project 'X' is being used by another request (a script). Waited 60 s. Nothing was run and nothing was changed. Try again in a minute." Kinds: run_module = a script, grammar_scan = a grammar check, parse = a parse run, filing = a run that files parse results.
          - Project mutex: if project_access.read_lock_holder names a LIVE process, name it. FieldWorks: "Project 'X' is open in FieldWorks. Close it there, or work on a copy." Any other name: name it, then wait or retry. If it cannot be named: "in use by another program, such as FieldWorks or FLExTools, or by another AI session", with both remedies. Keep the hint about a running parse (flextools_parse_status, flextools_parse_cancel).
          - Machine-wide mutex (project_queue.MACHINE_WS_MUTEX): never say that this project is open. Say that a program on this computer is opening or closing a FieldWorks project, and to try again in a minute.
          - Progress: "Waiting for another request to finish with project X (1 ahead)".
          - Step 3: "wait longer (queue_timeout_seconds, at most 3600)".
          - queue_timeout_seconds description: one plain sentence first, then the warning that giving up without cancelling leaves the request queued and it will still run, then the defaults. Cut the rest.
          - Regenerate the golden and update the TOOL-CONTRACT text.

          One commit per task. Run your own test files, tests/test_response_contract.py and scripts/validate_integrity.py server. Do NOT run the full suite; a later task does.

          CONSTRAINTS
          - Live work only on Target, Sena 3 or disposable copies of Sena 3; writes only on copies. NEVER open Claude-Swahili: other sessions are working in it. Delete your copies. Writing-system edits reach the machine-wide store: use a private-use tag and remove it.
          - Never stop or kill a process you did not start. Never hold the real mutex C:_ProgramData_SIL_WritingSystemRepository_3 for more than a few seconds.
          - Python: C:\tmp\paq-venv-4131\Scripts\python with PYTHONPATH = the src folder of the worktree you work in. Child processes need PYTHONPATH and FLEXTOOLSMCP_QUEUE_DIR. Do not use or change D:\Github\_Projects\_LEX\FlexToolsMCP\.venv. Do not touch C:\tmp\paq-500-main.
          - Tests: -m pytest -q -m "not requires_flex" <path>; report pytest's own exit code (no pipe after pytest). Live tests: FLEXLIBS_REQUIRE_LIVE=1 with the real mutex check on (tests/conftest.py sets FLEXTOOLSMCP_LCM_MUTEX_CHECK=off; unset it).
          - Commit by explicit path, push to project-access-queue only, "refs #499", never "closes". If the push is rejected, commit everything, git pull --rebase, push again. No --no-verify, no bare git stash, no force push. ASCII console output, no emoji. Do not post to GitHub. `git log --date=format:...` crashes here; use %cr.

          REPORT: write specs/project-access-queue/reviews/cycle6-lex-programmer-a.md, at most 400 words: commits, what a caller now sees (quote the new messages), tests with exit codes, departures, what needs a live check. Commit and push it. Return two lines and the path.
        expected_artifact: commits for T097-T099 and a 400-word report file
      - subagent_type: lex-programmer
        description: Parse workers take the turn T020 T021
        prompt: |
          You are programmer B1, cycle 6, FlexToolsMCP #499: a per-project queue so that requests from several MCP server processes wait their turn before they reach FieldWorks/LCM. run_module already uses it. You make the parse workers use it.
          WORKTREE. Others commit at the same time, and the pre-commit hook stashes unstaged files, so make your own: from C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue run `git fetch` and `git worktree add --detach C:/tmp/paq-c6-b1 origin/project-access-queue`. Work only there. To deliver: commit, `git fetch`, `git rebase origin/project-access-queue`, `git push origin HEAD:project-access-queue`. When done, `git worktree remove C:/tmp/paq-c6-b1`.
          Read specs/project-access-queue/design.md (D1, D2, D4, D5, D6; it is the authority), tasks.md (T020, T021), server/project_turn.py and server/project_queue.py (acquire_turn_sync, wait_for_lcm_mutexes_sync, TurnHandle).

          YOUR FILES, under src/flextoolsmcp/server/parse/: worker_main.py, worker_loop.py, worker_client.py, worker_backend.py, worker_real_backend.py, runner.py, measure.py and a new worker_turn.py; plus handlers/parse/* where an error must be passed through, and the tests for all of these. Do not edit project_queue.py, project_turn.py, execution.py, runner_detach.py, models.py, stages.py, lcm_storer.py, project_change.py or CHANGELOG.md. runner_detach.py cuts the text of _undo_stack_manager, _unlock_current_project and detach_from_shared_project out of worker_real_backend.py: do not change those three. Put new logic in worker_turn.py and keep the edits elsewhere small.

          T020, ready before open.
          1. The worker sends `ready` first and opens on the first request. WorkerPool._lock covers all projects, so nothing under it may wait for a turn.
          2. _parse_one, _drain_resolves and _drain_controls each call _ensure_project_open outside their try; a failure there kills the loop. Fix all three. Every pending request gets the error and the worker stays alive, closed, and can try again.
          3. The caller must still read "Failed to open project ..." as it does today. Test try_word, a batch, a measurement, check_engine, resolve_scope, the restriction resolve and the filing preflight reads.
          4. An error without a code counts as ONE bad word in a batch (runner._is_word_error). An open failure must end the run at once, not once per word.

          T021, the turn.
          1. Around the open only: take the turn, wait for the LCM mutexes with open_name = the worker's project name (the handlers already give it the on-disk spelling), open, detach, release. Write the holder record (kind "parse", run id). Use no limit while a run wants the project.
          2. If it stays attached: sharing ON, release after the open and close without the turn, as today; sharing OFF, keep the turn until the project is closed. (Sharing OFF does not detach yet; the next programmer adds it.) Ask the backend for both facts.
          3. Only the real read backend takes a turn. FilingWorker/FilingBackend inherit from these classes and must behave exactly as today until CP4. Sandbox mode opens no project. The stub takes no turn unless a test asks for it.
          4. Honour FLEXTOOLSMCP_PROJECT_QUEUE=off and FLEXTOOLSMCP_LCM_MUTEX_CHECK=off as project_turn._default_mutex_checker does. Add a test that a stub worker under conftest never calls check_mutexes.
          5. While waiting, the worker still answers cancel, shutdown and stdin-closed. acquire_turn_sync and wait_for_lcm_mutexes_sync only call is_set() and wait(t) on cancel_event, so a small object with those two methods can do this work on the main thread at each poll. Cancelling the run that waits answers its word at once; if other requests still want the project, go on waiting for them. Shutdown and stdin-closed end the wait at once, answer everything pending with an error, and the worker exits well inside the 5 s of aclose. No ticket may remain.
          6. A control request that has waited 300 s for the project gets project_busy (the detail of project_turn.ProjectBusy), even while a run goes on waiting. Check that each handler passes that code through.
          7. QueueError: go ahead with a warning in the log (a read).
          8. Messages to the server: {"type": "turn", "state": "queued" | "acquired" | "released", "run_ids", "ahead", "holder", "reason", "waited_seconds", "stalled"}. "queued" only when it really waits, repeated about every 5 s. Copy "stalled" from the queue's on_wait info; another programmer is adding that key, so treat it as False when absent. ParseWorkerClient._dispatch drops unknown types: route `turn` to the client and to the listeners of all its runs. The next programmer turns it into a run stage.
          9. Client timeouts (_request: 60 s engine and agent, 30 s parameters, 300 s scope) do not count time spent queued.
          10. measure.py: parser_parameters is now what opens the project, and its errors are swallowed. Make the measurement wait for the open first, with no limit but the caller's cancel, then start its clock. If the first word reopens the project, time queued there must not count towards the bound either.

          TESTS. New tests/test_parse_worker_turn.py with real child processes: a held turn delays the open, then the run completes; cancel while queued; shutdown while queued; a worker killed while it holds the turn frees it; another project's worker is not blocked meanwhile; run_module releasing its own worker does not deadlock with a queued worker; queued time is excluded from client timeouts and from the measurement. tests/test_parse_no_edit_blocking.py must pass unchanged. Run all tests/test_parse_*.py, tests/test_issue223*.py, tests/test_issue235*.py, tests/test_issue239*.py, tests/test_filing*.py and tests/test_sandbox*.py. Do not run the full suite.
          At least two commits, T020 then T021. If you must stop early, stop at a task boundary and say what is left.

          CONSTRAINTS
          - Live work only on Target, Sena 3 or disposable copies of Sena 3; writes only on copies. NEVER open Claude-Swahili: other sessions are working in it. Delete your copies. Writing-system edits reach the machine-wide store: use a private-use tag and remove it.
          - Never stop or kill a process you did not start. Never hold the real mutex C:_ProgramData_SIL_WritingSystemRepository_3 for more than a few seconds.
          - Python: C:\tmp\paq-venv-4131\Scripts\python with PYTHONPATH = the src folder of the worktree you work in. Child processes need PYTHONPATH and FLEXTOOLSMCP_QUEUE_DIR. Do not use or change D:\Github\_Projects\_LEX\FlexToolsMCP\.venv. Do not touch C:\tmp\paq-500-main.
          - Tests: -m pytest -q -m "not requires_flex" <path>; report pytest's own exit code (no pipe after pytest). Live tests: FLEXLIBS_REQUIRE_LIVE=1 with the real mutex check on (tests/conftest.py sets FLEXTOOLSMCP_LCM_MUTEX_CHECK=off; unset it).
          - Commit by explicit path, push to project-access-queue only, "refs #499", never "closes". No --no-verify, no bare git stash, no force push. ASCII console output, no emoji. Do not post to GitHub. `git log --date=format:...` crashes here; use %cr.

          REPORT: write specs/project-access-queue/reviews/cycle6-lex-programmer-b1.md, at most 500 words: commits, the final `turn` message shape, how the wait loop stays responsive, tests with exit codes, departures, what needs a live check. Commit and push it. Return two lines and the path.
        expected_artifact: commits for T020 and T021 and a 500-word report file
      - subagent_type: lex-programmer
        description: Clear rule and stalled notice in the queue
        prompt: |
          You are programmer C, cycle 6, FlexToolsMCP #499: a per-project queue so that requests from several MCP server processes wait their turn before they reach FieldWorks/LCM.
          WORKTREE. Others commit at the same time, and the pre-commit hook stashes unstaged files, so make your own: from C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue run `git fetch` and `git worktree add --detach C:/tmp/paq-c6-c origin/project-access-queue`. Work only there. To deliver: commit, `git fetch`, `git rebase origin/project-access-queue`, `git push origin HEAD:project-access-queue`. When done, `git worktree remove C:/tmp/paq-c6-c`.
          Read specs/project-access-queue/design.md (D1, D4; it is the authority) and tasks.md (T026, T022).

          YOUR FILES, and only these: src/flextoolsmcp/server/project_queue.py, a new src/flextoolsmcp/server/commit_log_reader.py, tests/test_project_queue.py, new tests/test_commit_log_reader.py and tests/test_commit_log_reader_live.py. Another programmer is building on acquire_turn_sync, wait_for_lcm_mutexes_sync, the async versions and TurnHandle right now: their signatures and behaviour stay as they are; only add.

          WHY. A script killed while it holds <open_name>_Mutex leaves it abandoned. It may be cleared only when no LCM process is attached, which today means that the section <open_name>_CommitLogMetadata is absent. Our parse workers will stay attached, detached from the lock, for hours, so one killed script would stop every later one until the parse ends.

          1. commit_log_reader.py: read the section without LCM or pythonnet (OpenFileMapping and MapViewOfFile through ctypes, read only). It holds one protobuf-net message written with SerializeWithLengthPrefix(Base128, field 1). Source: D:\Github\_Projects\_LEX\liblcm\src\SIL.LCModel\Infrastructure\Impl\CommitLogMetadata.cs and SharedXMLBackendProvider.cs:219-243. Return the generations, the master and the list of peers (guid, pid, generation), or None. Any byte that does not decode, an unknown field, a bad length or an empty message gives None, never a partial answer. Remember that protobuf leaves out zero values. It never raises and never writes.
          2. Registry: register_detached_reader(project, fwdata_path=None) creates a file such as <pid>-<rand>.reader in the project's queue directory with FILE_FLAG_DELETE_ON_CLOSE, so it vanishes with its process, and returns an object with close(). registered_reader_pids(project, ...) lists the live ones. Ticket listing and queue_status must ignore these files. If registering fails, say so and carry on: an unregistered reader only blocks clearing.
          3. project_mutex_clear_decision: a present section no longer blocks when the metadata decodes AND every attached pid is either dead or a registered reader. Everything else stays: lock holder, missing .fwdata, unknown section. Otherwise block, with a blocker that says who is attached (pids) or that it could not be read. Use the existing liveness check from project_access; a pid whose state is unknown counts as alive.
          4. `stalled` (D1): with max_wait=None, a waiter that has at least two tickets ahead while the turn has been FREE for 60 s gets "stalled": True in its on_wait info. It still never skips two. Make the 60 s changeable for tests.

          TESTS. Mock and multi-process tests for all four, with byte samples you build by hand from the format. Live test (marked as tests/test_commit_log_section_live.py is) on a disposable copy of Sena 3 with sharing ON and two attached processes: the decoded pids and generations must equal what LCM itself reports by reflection (parse/lcm_storer.py shows how), for attached and detached readers, and after one has closed. Decoding must match live, not only your own samples. Run tests/test_project_queue.py, tests/test_project_turn.py and your new files. Do not run the full suite.

          CONSTRAINTS
          - Live work only on Target, Sena 3 or disposable copies of Sena 3; writes only on copies. NEVER open Claude-Swahili: other sessions are working in it. Delete your copies. Writing-system edits reach the machine-wide store: use a private-use tag and remove it.
          - Never stop or kill a process you did not start. Never hold the real mutex C:_ProgramData_SIL_WritingSystemRepository_3 for more than a few seconds.
          - Python: C:\tmp\paq-venv-4131\Scripts\python with PYTHONPATH = the src folder of the worktree you work in. Child processes need PYTHONPATH and FLEXTOOLSMCP_QUEUE_DIR. Do not use or change D:\Github\_Projects\_LEX\FlexToolsMCP\.venv. Do not touch C:\tmp\paq-500-main.
          - Tests: -m pytest -q -m "not requires_flex" <path>; report pytest's own exit code (no pipe after pytest). Live tests: FLEXLIBS_REQUIRE_LIVE=1 with the real mutex check on (tests/conftest.py sets FLEXTOOLSMCP_LCM_MUTEX_CHECK=off; unset it).
          - Commit by explicit path, push to project-access-queue only, "refs #499", never "closes". No --no-verify, no bare git stash, no force push. ASCII console output, no emoji. Do not post to GitHub. `git log --date=format:...` crashes here; use %cr.

          REPORT: write specs/project-access-queue/reviews/cycle6-lex-programmer-c.md, at most 350 words: commits, the functions the worker must call, the live comparison (numbers), tests with exit codes, departures. Commit and push it. Return two lines and the path.
        expected_artifact: decoder, registry, clear rule, stalled notice, and a 350-word report file
  - mode: parallel
    tasks:
      - subagent_type: lex-qc
        description: QC of CP2 fixes and worker turn
        prompt: |
          Code review, read only, FlexToolsMCP #499 (a per-project queue for several MCP server processes). Worktree: C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue, at its current state; nobody is editing it. You have no shell and cannot write files: return your review as text.
          Read specs/project-access-queue/design.md (D1-D6, the authority), tasks.md, and reviews/cycle6-lex-programmer-a.md, -b1.md and -c.md. Then read the code; do not rely on the reports.

          PART A, CP2 fixes (server/handlers/execution.py, project_turn.py, runner_detach.py, grammar_health.py). Say "CP2 fixes: approve" or list what blocks.
          1. T097: can the check raise, change success, or claim "unchanged" after a failed read? Does the field reach the caller on success, on a script failure and from the scan?
          2. T098: is there still a path where nothing was launched but the answer says changes may have been saved? Does the completeness test fail if an embedded name is missing?
          3. T099: is any statement untrue in a case you can construct, for example the machine-wide mutex, a dead lock holder, or our own parse as the one attached?
          4. Can a runner still detach with sharing OFF? It must not.

          PART B, the parse worker (parse/worker_turn.py, worker_loop.py, worker_main.py, worker_client.py, worker_real_backend.py, runner.py, measure.py).
          1. Deadlock: does any process wait for a turn while it holds one, or while it holds WorkerPool._lock or another in-process lock? Trace run_module releasing its own worker while that worker is queued.
          2. Is the turn released on every path: open fails, detach fails, cancel, shutdown, stdin closed, exception in the mutex wait?
          3. Is every request answered exactly once, above all the word already popped when its run is cancelled during the wait?
          4. Does an open failure end a batch at once and still say "Failed to open project"?
          5. Are the filing worker and the sandbox worker unchanged?
          6. Is queued time really left out of client timeouts and the measurement bound?

          PART C (project_queue.py, commit_log_reader.py).
          1. Can the decoder return a partial or wrong list of pids instead of None?
          2. Can the clear rule clear while an unknown live process is attached? Consider pid reuse and a reader that is attached but not yet registered.
          3. Do .reader files disturb tickets, status or FIFO order?

          For every part, name tests that would pass on broken code. For each finding give P0, P1 or P2, file:line, proved or suspected, and the smallest fix. Do not list things that are fine beyond one line per question. At most 800 words.

          CONSTRAINTS (the crew's rules; most do not apply to a read-only review)
          - Do not edit, run or open anything. Nobody in this crew opens the project Claude-Swahili, stops a process they did not start, holds the machine-wide mutex C:_ProgramData_SIL_WritingSystemRepository_3, uses D:\Github\_Projects\_LEX\FlexToolsMCP\.venv or touches C:\tmp\paq-500-main. Report any code or test that would.
          - Do not post to GitHub. Plain ASCII, no emoji.
        expected_artifact: review text in three parts; the main session saves it as reviews/cycle6-lex-qc-1.md
      - subagent_type: lex-domain
        description: Domain check of wording, clear rule, sharing OFF
        prompt: |
          Domain review, read only, FlexToolsMCP #499 (a per-project queue so that several AI sessions do not collide in FieldWorks/LCM). Worktree: C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue. LCM source: D:\Github\_Projects\_LEX\liblcm\src\SIL.LCModel. You have no shell and cannot write files: return text.
          Read specs/project-access-queue/design.md (D2, D4, D5, D6, the authority), reviews/cycle6-lex-programmer-a.md, -b1.md and -c.md, and server/project_turn.py for the actual messages. Last time you did not read execution.py and runner_detach.py; read the parts the reports name.

          1. WORDING (T097, T099). Read every new message as a linguist who does not program. Is anything unclear, or untrue in some case? Give replacement text, not advice.
          2. CLEAR RULE (T026). An abandoned <project>_Mutex may now be cleared while processes are attached, if every attached pid is dead or is one of our registered, detached, read-only parse workers. Check in SharedXMLBackendProvider.cs (StartupInternal, ShutdownInternal, CheckExitedPeerProcesses, Commit): what can the next opener do to those workers, and can it cost anybody data? Consider a process that died half way through saving the metadata or the commit log.
          3. SHARING OFF (T023, not built yet). Our parse worker will stop the save timer and call ProjectLockingService.UnlockCurrentProject right after a read-only open, then work from memory for up to hours and close. Check XMLBackendProvider.cs: does its close ever write .fwdata, touch its time, or remove a lock file that another program made later? What does a FLEx user see who opens and edits the project meanwhile, and is anything of theirs at risk?
          4. The ruling that run_module reads NEVER detach with sharing OFF, because the caller's code could save with no lock (XMLBackendProvider.WriteCommitWork). Is the reason right? Is there a case where keeping the lock is worse for the user?
          5. Single word checked during a batch: suggest final text for the "project changed" warning and for the message when a run stops because too much changed (T028; see PROJECT_CHANGED_WARNING in parse/project_change.py and CommitLogFilling in parse/worker_loop.py).

          For each: ACCEPT, CHANGE NOW or CAN WAIT, with the source lines that prove it. At most 600 words.

          CONSTRAINTS (the crew's rules; most do not apply to a read-only review)
          - Do not edit, run or open anything. Nobody in this crew opens the project Claude-Swahili, stops a process they did not start, holds the machine-wide mutex C:_ProgramData_SIL_WritingSystemRepository_3, uses D:\Github\_Projects\_LEX\FlexToolsMCP\.venv or touches C:\tmp\paq-500-main.
          - Do not post to GitHub. Plain ASCII, no emoji.
        expected_artifact: rulings on five questions; the main session saves it as reviews/cycle6-lex-domain.md
      - subagent_type: lex-verification
        description: Full mock suite after group 1
        prompt: |
          Run the full mock test suite once, FlexToolsMCP #499. Worktree: C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue, branch project-access-queue, after `git pull`. Change no file. Reviewers are reading this tree, so do not check out anything else.
          1. Record `git rev-parse HEAD` and confirm that the tree is clean.
          2. Run: C:\tmp\paq-venv-4131\Scripts\python -m pytest -q -m "not requires_flex" tests. It takes about 14 minutes, longer than a foreground command may run: start it in the background, send the output to a file under C:\tmp, and write pytest's own exit code to a second file right after it (no pipe).
          3. If anything fails, re-run that test file alone, twice, and say whether it fails every time. Then give the first error line and the commit that most likely caused it. Do not fix it.
          4. Run scripts/validate_integrity.py server.
          5. Check for leftovers: no worktree C:/tmp/paq-c6-b1 or C:/tmp/paq-c6-c, no project copies named CP4-Scratch-* and no parse worker processes from these runs. Report leftovers. Remove only what you made yourself.

          CONSTRAINTS
          - Live work only on Target, Sena 3 or disposable copies of Sena 3 (this task needs none). NEVER open Claude-Swahili: other sessions are working in it.
          - Never stop or kill a process you did not start. Never hold the real mutex C:_ProgramData_SIL_WritingSystemRepository_3 for more than a few seconds.
          - Python: C:\tmp\paq-venv-4131\Scripts\python with PYTHONPATH = this worktree's src. Child processes need PYTHONPATH and FLEXTOOLSMCP_QUEUE_DIR. Do not use or change D:\Github\_Projects\_LEX\FlexToolsMCP\.venv. Do not touch C:\tmp\paq-500-main.
          - Do not commit or push in this task. No bare git stash. ASCII console output, no emoji. Do not post to GitHub. `git log --date=format:...` crashes here; use %cr.

          RETURN as text, at most 200 words: the SHA, counts, pytest's exit code, the integrity result, failures, leftovers.
        expected_artifact: suite result as text; the main session saves it as reviews/cycle6-mock-suite-1.md
  - mode: sequential
    tasks:
      - subagent_type: lex-programmer
        description: Sharing-OFF detach, registry wiring, follow-ups
        prompt: |
          You are programmer B2, cycle 6, FlexToolsMCP #499: a per-project queue so that requests from several MCP server processes wait their turn before they reach FieldWorks/LCM. You are the only one editing now.
          Worktree: C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue, branch project-access-queue. Pull first.
          Read specs/project-access-queue/design.md (D2, D4, D6, "Standing rules", #500; it is the authority), tasks.md, reviews/cycle6-lex-programmer-b1.md and -c.md, cycle6-lex-qc-1.md (parts B and C), cycle6-lex-domain.md and cycle6-mock-suite-1.md.

          Do these in order, one commit each. If you must stop early, stop between two and say what is left.

          1. FINDINGS. Fix every P0 and P1 in parts B and C, failures from the mock suite in the parse code, and P2s that take a few lines. List any you leave, with the reason. If a finding is wrong, show why instead of changing code. Part A belongs to the next programmer.
          2. T023 and T024 together, in ONE commit.
             - The parse and measurement workers detach with sharing OFF too, for the backend named XMLBackendProvider only; any other or unreadable backend stays attached. Use the same three steps in the same order, with the same close-and-reopen when the unlock fails. Put it in a new function or module that calls _undo_stack_manager and _unlock_current_project. Do NOT change detach_from_shared_project or those two: runner_detach.py embeds their text, and run_module runners must never detach with sharing OFF (design D2).
             - Detached means that the turn is released right after the open, in both modes.
             - Stale snapshot: at the first word of a new run, or for a control request, with no OTHER run open, reopen the project unless project_changed() is exactly False. While another run is open, keep the snapshot; the existing warning covers it. A run must never change grammar part-way. Reopening drops everything that _ensure_project_open drops today.
             - Amend tests/test_parse_no_edit_blocking.py and the tests/test_issue223*.py files: in both sharing modes a running batch holds neither the turn nor .fwdata.lock, so an edit waits only for the batch's open. Make the test fail if the worker keeps either one.
             - D6.8: find everything that decides "our own worker is busy" from the lock file (parse/own_worker.py, handlers/parse/filing.py, handlers/execution.py) and check what it now does when a busy worker holds no lock. Change it only where the result would be wrong; explain each one.
          3. T026 wiring. After a successful detach with sharing ON the worker calls register_detached_reader, and closes the registration after the project is closed. Never register an attached worker. run_module reads do not register.
          4. T028. Log once per worker when the commit-log guard cannot read its values. Use the texts from cycle6-lex-domain.md question 5 for CommitLogFilling and PROJECT_CHANGED_WARNING, unless they are untrue in some case; then say so. Update the tests that quote them.

          Do not edit stages.py or models.py, and do not edit CHANGELOG.md. Run all tests/test_parse_*.py, test_issue223*, test_issue235*, test_issue239*, test_filing*, test_sandbox*, test_project_queue.py, test_commit_log_reader.py and test_run_module_queue.py. Not the full suite.

          CONSTRAINTS
          - Live work only on Target, Sena 3 or disposable copies of Sena 3; writes only on copies. NEVER open Claude-Swahili: other sessions are working in it. Delete your copies. Writing-system edits reach the machine-wide store: use a private-use tag and remove it.
          - Never stop or kill a process you did not start. Never hold the real mutex C:_ProgramData_SIL_WritingSystemRepository_3 for more than a few seconds.
          - Python: C:\tmp\paq-venv-4131\Scripts\python with PYTHONPATH = this worktree's src. Child processes need PYTHONPATH and FLEXTOOLSMCP_QUEUE_DIR. Do not use or change D:\Github\_Projects\_LEX\FlexToolsMCP\.venv. Do not touch C:\tmp\paq-500-main.
          - Tests: -m pytest -q -m "not requires_flex" <path>; report pytest's own exit code (no pipe after pytest). Live tests: FLEXLIBS_REQUIRE_LIVE=1 with the real mutex check on (tests/conftest.py sets FLEXTOOLSMCP_LCM_MUTEX_CHECK=off; unset it).
          - Commit by explicit path, push to project-access-queue only, "refs #499", never "closes". No --no-verify, no bare git stash, no force push. ASCII console output, no emoji. Do not post to GitHub. `git log --date=format:...` crashes here; use %cr.

          REPORT: write specs/project-access-queue/reviews/cycle6-lex-programmer-b2.md, at most 450 words: commits, each finding and what you did, the D6.8 list, tests with exit codes, departures, what needs a live check. Commit and push it. Return two lines and the path.
        expected_artifact: commits for the findings, T023+T024, T026 wiring and T028, and a 450-word report file
      - subagent_type: lex-programmer
        description: Run stage queued, restricted word, full suite
        prompt: |
          You are programmer D, cycle 6, FlexToolsMCP #499: a per-project queue so that requests from several MCP server processes wait their turn before they reach FieldWorks/LCM. You are the only one editing now.
          Worktree: C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue, branch project-access-queue. Pull first.
          Read specs/project-access-queue/design.md (D1, D2, D5, D6; it is the authority), tasks.md, reviews/cycle6-lex-programmer-a.md, -b1.md and -b2.md, cycle6-lex-qc-1.md (part A), cycle6-lex-domain.md and cycle6-mock-suite-1.md.

          In this order, one commit each. If you must stop early, stop between two and say what is left.

          1. CP2 FINDINGS. Fix every P0 and P1 in QC part A, every CHANGE NOW on wording in the domain review, and P2s that take a few lines. If a finding is wrong, show why instead of changing code.
          2. T022, run stage `queued`. The stage list is a published, closed set of seven; this adds an eighth on purpose. Edges: starting -> queued; queued -> starting when the turn is taken; queued -> failed or cancelled. Not for filing runs (CP4).
             - Drive it from the worker's `turn` messages. Only a real wait shows it. All runs waiting on that worker show it.
             - flextools_parse_status and the first answer of try_word and parse_text say what the run waits for, in the same plain words as project_turn.py ("a script", "a parse run"), how many are ahead and how long so far. With `stalled`, add that the requests ahead look frozen and that the run can be cancelled.
             - Check every place that tests for STARTING or LOADING_GRAMMAR (runner.py about 862 and 911, run_log.py about 237) and every list of stage names: tool_definitions.py, models.py, diagnostic/render.py, docs/PARSER-GUIDE.md, docs/TOOL-CONTRACT.md, tests/test_parse_stages.py. No run may stick in `queued`, whatever order the messages arrive in.
             - The check before a batch starts (check_engine, resolve_scope) may now wait up to 300 s inside the tool call. Send progress messages while it waits, as run_module does, and return project_busy at the limit.
          3. T100, restricted words. try_word at level restricted resolves the caller's morphs to object numbers (HVOs) in one request and parses in a second one. The idle worker closes between them, and LCM renumbers on every open. First write a test with the stub that shows whether the project is reopened between the two. Then fix it: the worker gives each open an id; `resolved` returns it; a restricted parse says which open its numbers belong to; on a mismatch the morphs are resolved again on the current open and the parse uses the new numbers. A morph that no longer resolves gives the existing parse_morph_unresolved refusal, with no parse. The answer shows the numbers really used. Never parse unrestricted instead. Keep it small.
          4. FULL SUITE: -m pytest -q -m "not requires_flex" tests, about 14 minutes, so in the background, with pytest's own exit code written to a file. Fix what this cycle broke. Then run scripts/validate_integrity.py server.

          Do not edit CHANGELOG.md (a later task). Do not change detach_from_shared_project, _undo_stack_manager or _unlock_current_project.

          CONSTRAINTS
          - Live work only on Target, Sena 3 or disposable copies of Sena 3; writes only on copies. NEVER open Claude-Swahili: other sessions are working in it. Delete your copies. Writing-system edits reach the machine-wide store: use a private-use tag and remove it.
          - Never stop or kill a process you did not start. Never hold the real mutex C:_ProgramData_SIL_WritingSystemRepository_3 for more than a few seconds.
          - Python: C:\tmp\paq-venv-4131\Scripts\python with PYTHONPATH = this worktree's src. Child processes need PYTHONPATH and FLEXTOOLSMCP_QUEUE_DIR. Do not use or change D:\Github\_Projects\_LEX\FlexToolsMCP\.venv. Do not touch C:\tmp\paq-500-main.
          - Tests: -m pytest -q -m "not requires_flex" <path>; report pytest's own exit code (no pipe after pytest). Live tests: FLEXLIBS_REQUIRE_LIVE=1 with the real mutex check on (tests/conftest.py sets FLEXTOOLSMCP_LCM_MUTEX_CHECK=off; unset it).
          - Commit by explicit path, push to project-access-queue only, "refs #499", never "closes". No --no-verify, no bare git stash, no force push. ASCII console output, no emoji. Do not post to GitHub. `git log --date=format:...` crashes here; use %cr.

          REPORT: write specs/project-access-queue/reviews/cycle6-lex-programmer-d.md, at most 450 words: commits, each finding and what you did, what a user sees while a run is queued (quote it), whether the reopen between resolve and parse was real, suite counts with the exit code, departures. Commit and push it. Return two lines and the path.
        expected_artifact: commits for the CP2 findings, T022 and T100, a full-suite result, and a 450-word report file
  - mode: parallel
    tasks:
      - subagent_type: lex-verification
        description: CP3 live gate and CP2 gaps
        prompt: |
          Live verification, FlexToolsMCP #499, T025: a per-project queue so that requests from several MCP server processes wait their turn before they reach FieldWorks/LCM. Cycle 6 made the parse workers join it.
          Worktree: C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue, branch project-access-queue. Pull first. Change no product code: report faults, do not fix them. A reviewer is reading this tree at the same time.
          Read specs/project-access-queue/design.md (D2, D4, D5, D6, the authority), reviews/cycle5-lex-verification.md (method and harness) and the four reviews/cycle6-lex-programmer-*.md reports. Extend tests/live_support/queue_server.py and queue_live.py; put the new tests in tests/test_parse_queue_live.py. Load the API index before every run_module call, or the gates pass wrongly. Prove saved edits in the real .fwdata AND from a fresh open.

          Disposable copies of Sena 3, sharing ON and OFF where it says both. Three repetitions, unless marked x1.
          1. Both modes. Server A runs a batch long enough to overlap. From server B, a run_module read and a confirmed write both get in and finish while the batch is still parsing. The edit is saved and survives the batch's close. The batch finishes and reports project_changed_since_open. During parsing the batch holds neither the turn nor .fwdata.lock.
          2. Both modes. Two servers run batches on one project: the opens do not overlap, the parsing does.
          3. Both modes. A write holds the turn: a parse shows stage `queued` with what it waits for, starts afterwards and sees the edit. Cancel while queued: it ends at once and leaves no ticket. Close the server while queued: the worker is gone within 5 s and leaves no ticket.
          4. Both modes. Kill a parsing worker (your own) after another process's edit was saved: the edit survives. Kill a worker while it opens: the next request gets in.
          5. OFF. A writer opens while our worker is detached. The worker then closes. The writer's .fwdata.lock is still there, .fwdata was not touched by that close, and the writer's later save succeeds.
          6. OFF. run_module reads and the grammar scan stay attached (marker "attached"), and the turn is held to their exit.
          7. ON (T097). A write lands during a detached run_module read: the read's result has project_changed_since_open and the warning with the time. With no write: no field. A second read started after the write: no field, and it sees the edit. The same for the grammar scan, x1.
          8. ON (T026). Your own child process takes <copy>_Mutex and is killed, so that it is abandoned. With only a registered, detached worker attached: the next run_module clears it and works, and the worker finishes its batch. With an unregistered reader attached: project_busy, reason lcm_mutex, and nothing is cleared.
          9. ON. Your child holds <copy>_Mutex alive. A run_module READ with a progress token through a real stdio server gets waiting messages whose value never falls, then project_busy with reason lcm_mutex. Quote the message. Never use the machine-wide mutex for this.
          10. Measurement (try_word with bound_seconds) started while a write holds the turn: queued time does not count, and the word is not reported as too slow. x1 in each mode.
          11. Restricted try_word while another server's write, which adds entries, lands between the resolve and the parse: the answer is for the right morph, or a refusal; never another morph. Compare with the same call in a quiet project.
          12. Three servers, three confirmed writes: served in order, no overlap, all three edits saved. x1 in each mode.
          13. ON. A read-only script, after the detach, makes a change in its own unit of work (the gate-evading form of cycle 5's T10) and then calls the save of IUndoStackManager, while another process's edit has just been saved. The other edit must survive. Compare with origin/main from a git archive under C:\tmp, deleted afterwards. x1.
          14. Regression, x1: tests/test_project_queue_live.py, tests/test_commit_log_section_live.py, tests/test_commit_log_reader_live.py, tests/test_parse_live.py and tests/test_parse_live_cp3.py, _cp4.py and _cp5.py. Scenario s11 of cp5 is known to fail on origin/main 144c844 too.
          At the end: no copies, no processes of yours and no extra worktrees are left; Target, Sena 3 and their .fwdata hashes are unchanged.

          If a test fails, first find out whether the test or the product is wrong. A product fault: keep the evidence, give the smallest way to reproduce it, and go on with the rest.

          CONSTRAINTS
          - Live work only on Target, Sena 3 or disposable copies of Sena 3; writes only on copies. NEVER open Claude-Swahili: other sessions are working in it. Delete your copies. Writing-system edits reach the machine-wide store: use a private-use tag and remove it.
          - Never stop or kill a process you did not start. Never hold the real mutex C:_ProgramData_SIL_WritingSystemRepository_3 for more than a few seconds. Never start FieldWorks.
          - Python: C:\tmp\paq-venv-4131\Scripts\python with PYTHONPATH = this worktree's src. Child processes need PYTHONPATH and their own temporary FLEXTOOLSMCP_QUEUE_DIR, shared by the servers of one test. Do not use or change D:\Github\_Projects\_LEX\FlexToolsMCP\.venv. Do not touch C:\tmp\paq-500-main.
          - Tests: -m pytest -q <path> with FLEXLIBS_REQUIRE_LIVE=1 and the real mutex check on (tests/conftest.py sets FLEXTOOLSMCP_LCM_MUTEX_CHECK=off; unset it and assert that it is absent in every child). Report pytest's own exit code (no pipe after pytest). Run anything longer than 10 minutes in the background.
          - Commit by explicit path, push to project-access-queue only, "refs #499", never "closes". No --no-verify, no bare git stash, no force push. ASCII console output, no emoji. Do not post to GitHub. `git log --date=format:...` crashes here; use %cr.

          REPORT: write specs/project-access-queue/reviews/cycle6-lex-verification.md, at most 900 words: one table row per test (mode, expected, observed, result, repetitions), exit codes, faults, what was not tested, and two verdicts: "T097 seen live: yes/no" (this closes CP2) and "CP3 live gate: pass/fail". Commit and push it and the tests. Return two lines and the path.
        expected_artifact: live tests and a 900-word report with verdicts for CP2 and CP3
      - subagent_type: lex-qc
        description: Final QC of CP2 and CP3
        prompt: |
          Code review, read only, FlexToolsMCP #499 (a per-project queue for several MCP server processes). Worktree: C:\Users\thoua\.paseo\worktrees\0a7xmgfx\project-access-queue. A verifier is adding live tests there (tests/test_parse_queue_live.py, tests/live_support/*): ignore those files; product code is not changing. You have no shell and cannot write files: return text.
          Read specs/project-access-queue/design.md (the authority), tasks.md, reviews/cycle6-lex-qc-1.md, cycle6-lex-domain.md, cycle6-lex-programmer-b2.md and -d.md. Then read the code.

          1. For each finding in cycle6-lex-qc-1.md and each CHANGE NOW in cycle6-lex-domain.md: fixed, rightly rejected, or open.
          2. Sharing-OFF detach: only the parse and measurement workers, only for XMLBackendProvider. Can a run_module runner, the scan or the filing worker reach it? Is the text that runner_detach.py embeds unchanged?
          3. Reopening a stale snapshot: can a run change grammar part-way? Can anything from the old open (object numbers, index, baseline) be used on the new one? Can it reopen for ever?
          4. Restricted words: is there any path on which numbers from one open reach the parser on another, or on which a failed resolve becomes an unrestricted parse?
          5. Stage `queued`: can a run stick in it, skip to a terminal stage by an edge that does not exist, or lose a cancel? Try messages in an unlucky order: `acquired` after the first stage message, `cancelled` while queued, the worker dying while queued.
          6. Registration of detached readers: never while attached; gone after the close and after a kill.
          7. D6.8: is there still code that takes "no lock file" to mean "our worker is idle" and does harm with it, above all filing during a batch with sharing OFF?
          8. Tests that would pass on broken code.

          Verdicts: "CP2 fixes: approve / not yet" and "CP3: approve / fix first". Per finding: P0, P1 or P2, file:line, proved or suspected, smallest fix. Say which findings CP4 (the filing worker joins the queue) should take instead. At most 700 words.

          CONSTRAINTS (the crew's rules; most do not apply to a read-only review)
          - Do not edit, run or open anything. Nobody in this crew opens the project Claude-Swahili, stops a process they did not start, holds the machine-wide mutex C:_ProgramData_SIL_WritingSystemRepository_3, uses D:\Github\_Projects\_LEX\FlexToolsMCP\.venv or touches C:\tmp\paq-500-main. Report any code or test that would.
          - Do not post to GitHub. Plain ASCII, no emoji.
        expected_artifact: verdicts on CP2 and CP3; the main session saves it as reviews/cycle6-lex-qc-2.md
on_return: re-invoke /lex-lead (cycle 6 synthesis, plan for cycle 7 = CP4) with each report's FILE PATH and 2-line summary, not the body; include the user's answer on #500 if it has come
```