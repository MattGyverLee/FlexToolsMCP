# Cycle 3 QC review (new hunks only)

(Written by lex-qc, which has no write tool; condensed and saved here by the
main session.)

VERDICT: approve, with two minor P2 follow-ups. Read-only review. The Gate 2
live-evidence gate passes.

## Cycle 2 findings

- P1-1 (live evidence): resolved, `evidence/live-run-module-output.md`.
- P1-2 (body lost): resolved (execution.py:5093-5160). The result is held from
  parse time, salvaged key by key, the script's error kept as `raw_error`;
  logging runs last; every step is guarded; the fallbacks carry status "error"
  and the first one salvages the body.
- P2-1 (launch flag): resolved, line 4509, after take_backup and before
  `if needs_lock:`. The launch block is untouched.
- P2-2 (fake `false`): resolved; a real open failure still gives `false`.
- P2-3 (marker rule): resolved in run_module and run_scan_module, both tested.
- P2-4 (not run live): accepted.

Every new test should fail without its fix, except two intended guards
(backup raises before launch; fake line before a normal finish).

## New issues

- P2: the second last-resort fallback (raw `json.dumps`) has no test.
- P2: the first fallback does not apply the info-message cap.
- Not an issue: a script printing a fake `false` line AND a fake result block,
  then calling `os._exit`, still reads as `false`. The TOOL-CONTRACT.md sentence
  that claimed this was impossible was reworded by the main session.
