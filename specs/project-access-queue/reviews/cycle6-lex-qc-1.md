# Cycle 6, lex-qc: CP2 fixes, parse worker turn, queue (refs #499)

Read-only review at 25788a6; nothing run. Saved by the main session from the returned text,
reformatted only. Main session's notes at the end. P0: none.

## Part A: CP2 fixes: approve, with test gaps (for programmer D)

1. T097: sound. `_rd_note_project_change` (runner_detach.py:101-132) never raises, never touches
   success, adds nothing for unknown, unchanged or never-detached. Called before close on both
   runners (execution.py:4107, 5642); reaches the caller via :4755 and `_scan_change_note`,
   including the failed-scan path (grammar_health.py:403).
   - **A-P1a (proved)** tests/test_run_module_queue.py:1153-1158 replaces `ns["read_commit_state"]`
     with a lambda. The embedded read_commit_state, _read_commit_state_once, _int_member and
     _get_storer are never executed except live. A bad embed raises NameError, which the check
     swallows, so T097 would silently do nothing. Fix: run the real embedded text against a fake
     cache plus a fake `System` module.
   - **A-P1b (proved)** No test runs the GENERATED runner with a "changed" state; moving the note
     after the emit would still pass. Fix: a FAKE_GENERATION env in FAKE_FLEXICON; assert the
     runner's stdout JSON carries the field, for a read and for a scan.
2. T098: no path where nothing launched but the answer says "may have been saved", except the window
   between execution.py:4651 (flag set) and launch_scope. A-P2: set `_runner_may_have_launched`
   immediately before run_script_async, inside the scope.
   - **A-P1c (test)** test_the_embedded_block_defines_every_name_it_relies_on (:1257) only checks
     that the tuple names exist. It does not fail if the embedded text uses a name that is not
     embedded. Fix: ast-walk each embedded function's loaded globals against ns plus builtins.
3. T099, statements that can be untrue:
   - A-P2 project_turn.py:150-157: for a busy `<project>_Mutex` the story names the .fwdata.lock
     holder, a different object. If FieldWorks is open but our own detached reader or another
     server's runner holds the mutex, the text says "open in FieldWorks. Close it there": wrong
     advice.
   - A-P2: "opening or closing a FieldWorks project" is asserted for any live holder of the machine
     mutex, including a long-held one.
   - A-P2 project_turn.py:119, worker_turn.py:385-405: the worker's project_busy (fixed 300 s) says
     "raise queue_timeout_seconds", which no parse tool accepts.
4. Sharing-OFF detach in a runner: cannot happen.

## Part B: parse worker (for programmer B2)

1. Deadlock: none found. `WorkerPool.get` no longer waits on an open. With sharing OFF the worker's
   kept turn makes an own-server run_module wait up to its timeout, where it was refused at once
   before: a wait, not a deadlock; falls under T023.
2. Turn release: every path covered.
   - **B-P2a (proved)** If acquire_turn_sync raises QueueError (worker_turn.py:292), or write_holder
     or the mutex wait raises after "queued" was announced, neither "released" nor "acquired" is
     sent. The client's `_turn_queued` stays True (worker_client.py:572-586), queued_seconds() grows
     for ever, and _await_answer and measure._wait_out_queue never time out. Fix: in `_take`, send
     "released" in a finally when announced and no "acquired" was sent.
3. Exactly once:
   - B-P2b (proved) open_project returns probe.answered only on success. On a raise,
     _answer_everything_pending(in_hand) re-answers words already answered as cancelled and controls
     already answered busy (worker_loop.py:466,469,516). The client drops the duplicate. Fix: put
     the answered set on the exception and skip it.
   - The popped word cancelled during the wait is answered once (:827).
4. Open failure: ends the batch at once, with the right text (worker_client.py:991).
5. Filing and sandbox: no turn; filing still opens before ready (worker_filing.py:764). Only shared
   change: the base loop answers an open failure per request instead of raising.
6. Queued time: left out of client timeouts and the measurement. parser_parameters (timeout None,
   wait "run") has no bound while another server holds the project: by design (D6.4).
   - **B-P1 (proved from code)** resolve with only_if_indexed opens no more than on main, but can now
     wait behind another request. worker_loop.py:576-609: the resolve parks, the open runs first
     (:580, turn wait), and only then is index_ready False answered. The index is always None right
     after an open (:417), so on a closed project the answer is known in advance. try_word's courtesy
     proposal (try_word.py:526-533, timeout=15) uses _await_answer, which excludes queued time, so it
     can block try_word for up to 300 s only to say "not ready". Fix: in _drain_resolves answer
     only_if_indexed immediately with index_ready False when the backend is not open or the index is
     None, and make _anything_wants_open skip them.

## Part C: queue and decoder (for programmer B2)

1. Decoder: None for malformed, unknown-field, duplicate or out-of-range input. C-P2a (suspected): a
   torn write that is stable across two reads, with an old short length prefix, could give a shorter
   peers list. Mitigate with a third agreeing read.
2. Clear rule:
   - **C-P1, for the wiring.** Registration is per process, not per open (the file lives until exit;
     close() is optional). A worker that detached once, idle-closed, then reopened ATTACHED would
     still count as a registered reader. Fix: register only on outcome "detached", and close() in
     _close_project.
   - Nothing in src registers yet, so detached readers block clearing: the safe direction. Pid reuse
     also errs on the safe side.
   - C-P2b: an empty peers list with the section present allows clearing (project_queue.py:1392-1411).
     A process mid-open that is not yet in Peers is not seen.
3. .reader files disturb neither tickets, status nor FIFO order.

## Two-server tests after 9f85d01 (for programmer D)

- write-then-write, read-waits-for-write and reads-overlap-when-detached each fail on broken code.
- T-P2a test_two_servers_a_write_waits_for_a_reads_open (:938) passes if the write waits for the
  read's WHOLE run. Fix: R holds its run with run_until="W start"; assert W start < R end.
- T-P2b the attached test (:960) has only 0.5 s after the ticket; a loaded machine could false-pass a
  broken "marker ignored" server. Fix: 2 s after the ticket.

## Main session's notes

- B-P1 and B-P2a: confirmed in the code. Treat B-P2a as a P1: it removes the 60 s and 30 s client
  timeouts for that worker from then on.
- T-P2a and T-P2b are my own test edits; the findings are right.
