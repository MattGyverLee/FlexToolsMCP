# Cycle 4: lex-programmer, T088 / T089 / T027 (refs #500)

## Commits
Branch project-access-queue (pushed):
- 0ae186b T088 filing parser check
- fe01e35 T089 unknown is never unchanged, clearer text
- 25a64ae T027 commit-log guard (+ CHANGELOG #500 entry)

Tree for main: C:\tmp\paq-500-main (detached, NOT pushed), HEAD 9b10ee5, on origin/main 144c844:
- 238683e (420fa8b), 456f94a (7935ddd), 3d6350e (T088), 65df8bb (T089), 9b10ee5 (T027)
- One CHANGELOG conflict, both bullets kept, main's first.
- Diff vs origin/main: no project_queue.py, handlers/execution.py, queue test or conftest.

## Tests
- Whole mock suite in the main tree: 6302 passed, 4 skipped, exit 0 (12 min).
- Branch, targeted (filing_claims, issue239, project_change, worker_detach, commit_log_guard, cp1_boundary): all passed. Branch full suite not run.

## What a caller sees
- T088, active parser XAmple at the filing worker's open: 0 words filed, run state refused_midrun, error_code parser_engine_mismatch (detail unchanged), stop_note present, claim released. HC unchanged.
- T027, log over 50%: the word is not parsed; error_code runtime_error, error_type CommitLogFilling, message "too much changed ... results so far are kept ... wait a minute and start the run again". A batch ends failed, earlier results kept. A single word returns the same error.
- T089: project_changed_since_open is True or absent; None is stored, False never. New warning text.

## T027 notes
- LogLength and SharedXMLBackendCommitLogSize are read in the existing _read_commit_state_once (one Invoke, test_cp1_boundary passes). Both are carried on CommitState, outside equality.
- Runs on every word, as a separate call, not behind _observe_project_change.
- Two runs sharing the worker: both trip on their own; no close while any run is open; closes on the last run_end; a later run reopens (tested).

## Departures
- T027 source is about 77 added lines including docstrings and the exception class, over the 60 guide; kept because it is self-contained and droppable (one commit).
- NOT verified live: the reflection names (m_settings, SharedXMLBackendCommitLogSize, LogLength as field or property). A wrong name reads as unreadable, so the guard silently does nothing. T090 must confirm it fires.
- The T089 test checks meta.json and responses, not a live unknown check.
