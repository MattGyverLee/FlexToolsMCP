# Cycle 4 live verification (#500, tree for main)

Tree C:\tmp\paq-500-main, HEAD 9b10ee5e70cb4c8028a2a759ced2b54e0f22b899 (detached; untouched, not pushed; evidence files the suites rewrote restored with git checkout; status clean).
Probe: branch tests/live_support/detach_probe.py. Fixes: `DP_SRC` tree override (probe, lcm_writer, make_disposable; every run printed `SRC_CHECK flextoolsmcp from C:\tmp\paq-500-main\src`, children log their path); API index loaded and asserted (125 entities) before every run_module call (with the documented api_discovery_required resubmit, no skip_api_check). Python C:\tmp\paq-venv-4131, FLEXLIBS_REQUIRE_LIVE=1, disposable Sena 3 copies (sharing ON, HC active), all deleted. Machine WS store: my qaa-x-cp4t* tags removed.

| Test | Expected | Observed | Result | Reps |
|---|---|---|---|---|
| 1 XAmple switched mid-batch, then confirmed filing | refused parser_engine_mismatch, 0 analyses, claim released | confirm call ok + run_id; filing run stage failed, state refused_midrun, parser_engine_mismatch in status and log; 0 analyses on 23 words; claims.lookup None | PASS | 3 |
| 1 control, HC active | filing completes | completed, 138 analyses, claim released | PASS | 1 |
| 2 stems broken mid-batch | refused, nothing filed | refused_midrun, 0 created | PASS | 1 |
| 3 WritingSystems.Ensure in a batch, detached | allowed | first call api_discovery_required, resubmit ok; LDML present, fresh open ok | PASS | 1 |
| 3 same, undetached (injected) | project_locked | project_locked, nothing written | PASS | 1 |
| 4 custom field added by separate process (UpdateCustomField) while real detached worker parses | defined: worker attached, after close, after further edit by another process | defined in fresh open and in .fwdata at all three, 3/3 | PASS | 3 |
| 5a raw reads on real LCM | log_size 409600000, log_length grows | detach ok; size 409600000 every read; length 0 -> 8041 (1 edit) -> 24123 (3); never None | PASS | 3 |
| 5b limit lowered to 1e-5 (real reads), other process edits | failed CommitLogFilling, results kept, worker closes, new run works | stage failed, CommitLogFilling in status and log, 4-5 words kept, commit-log section gone, no lock, new run 2/2 | PASS | 3 |
| 5c production limit | does not fire | ran on (82-87 words 25 s after edit), no CommitLogFilling | PASS | 3 |
| 6 worker killed 0.3 s after another save: idle / parsing / parsing + third process | edit survives | survived all | PASS | 3 each |
| 6 no edit | no warning | none; run record has no project_changed_since_open | PASS | 1 |
| 6 run_module write in batch (early, late) | new warning shown, record true, never false | run_module ok, flag set at once, try_word/status/summary warned, meta.json true, false in none | PASS | 3 each |
| 7 test_parse_live_cp4.py | pass | 11 passed, pytest exit 0 | PASS | 1 |
| 7 test_parse_live.py -k scenario_2 | pass | 2 passed, exit 0 | PASS | 1 |
| 7 test_parse_live_cp5.py -k "not s7" (disposable copies; s12 reads Sena 3 only) | pass | 16 passed, 3 failed, exit 1: s9 (needs FLEXTOOLSMCP_CP5_LIVE_WRITE=1) and l4 (human offline setup) fail their prerequisite under REQUIRE_LIVE; s11 fails identically on origin/main 144c844 (run on a git-archive copy) | pre-existing | 1 |
| 8 mutex, other letter case (branch tree, existence only) | `<as opened>_Mutex` exists, on-disk name absent | as-opened True, on-disk False (section the same); production on_disk_project_stem returns the on-disk spelling | PASS | 1 |

Side finding (branch tree only, not main): test 8 confirms the cycle 3 defect for the mutex too. project_queue builds the name from the on-disk spelling, so for an opener using another case it checks a name that does not exist.

## Safe for main: yes
Custom-field definitions survive (4), the filing parser check refuses as designed with the claim released (1, 2), the commit-log guard works on real LCM: its reads return the true size and a growing length, and with the limit lowered it stops a run cleanly (5), the warning logic matches the live record (6), and the kill-after-save fix holds on this tree (6). The cp5 failures are not caused by this change.

## Not tested
Real FLEx window. A real fill to 50% of the commit log (only a lowered constant was used). Custom-field add by a non-Master peer (here the adder was Master because the worker detached). Sharing OFF. cp5 s7, s9, l4 (human setup). Mock suite (cycle 4 reported 6302 passed; not rerun). One run each for tests 1-control, 2, 3, 8.
