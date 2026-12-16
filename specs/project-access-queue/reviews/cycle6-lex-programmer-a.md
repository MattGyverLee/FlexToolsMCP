# Cycle 6, programmer A: T097, T098, T099 (refs #499)

## Commits (branch project-access-queue)
- aadca9e T097 detached read says when the project changed after it opened
- f322a26 T098 honest TurnReleasedError, one serialiser, complete-block test
- T099 plain wording (commit follows these two in the log)

## What a caller now sees
- T097: `project_changed_since_open: true` plus a warning: "This result comes from a copy of the project read at 14:32:05. The project has changed since then and those changes are not included. Run it again to see them." Unchanged or unknown: nothing. Reads that did not detach, and writes, skip it. The commit-state reader is the existing lcm_storer text, embedded by build_detach_source (no second copy). Checked just before the close, also on a failed script. Proven through handle_run_module and handle_flextools_grammar_health (also on a failed scan).
- T098: TurnReleasedError -> "Nothing was launched and nothing was written: this request had already given up its place in line for the project before the script could start. Run it again." No writes_committed. `_with_queue_block` uses json_response.
- T099: "Project 'X' is being used by another request (a script). Waited 60 s. Nothing was run and nothing was changed. Try again in a minute." FieldWorks: "Project 'X' is open in FieldWorks. Close it there, or work on a copy." Other live holder: "...in use by python (process 77)". Unnamed: "...another program, such as FieldWorks or FLExTools, or by another AI session." Machine-wide mutex: "A program on this computer is opening or closing a FieldWorks project." Progress: "Waiting for another request to finish with project X (1 ahead)". Step 3: "To wait longer, raise queue_timeout_seconds (at most 3600)."

## Tests (exit codes)
- test_project_turn, test_response_contract, test_run_module_queue, test_rejection_payloads, `-k "not two_servers"`: exit 0.
- validate_integrity.py server: OK. make_golden.py: golden up to date.
- `-k two_servers`: exit 1, only test_two_servers_reads_do_not_overlap_when_the_marker_says_attached (KeyError 'queue'). It fails the same way on a clean archive of HEAD before my changes, so it is not mine. Other two_servers tests failed once on timing (0.079 > 0.1) under load, then passed.

## Departures
- The runner puts the warning text in `project_changed_warning`; the server moves it into `warnings` (the field stays). Mutex naming uses project_access private helpers (_pid_is_alive, _is_fieldworks_process_name).
- Edited tests/test_run_module_queue.py assert_nothing_ran to the new wording.
- Not done: the "may have been saved" wording elsewhere in generic errors.

## Needs a live check
- T097 on a real shared project: a second process saves while a detached read runs; the read must report the change (own Generation must not advance on a detached peer). Also that the check does not read as "changed" on an untouched project.
- FieldWorks named when it really holds the project mutex.
