# Cycle 4 live verification (#500, tree for main)

Tree: C:\tmp\paq-500-main, HEAD 9b10ee5e70cb4c8028a2a759ced2b54e0f22b899 (detached, not touched, not pushed).
Probe: branch tests/live_support/detach_probe.py (commit 8c2e0d2+), run with DP_SRC = PYTHONPATH = main tree src;
every run printed `SRC_CHECK flextoolsmcp from C:\tmp\paq-500-main\src\...` and every child logged its own path.
Python C:\tmp\paq-venv-4131, FLEXLIBS_REQUIRE_LIVE=1. Disposable Sena 3 copies, sharing ON, HermitCrab active.

(partial, being filled in as tests finish)

| Test | Expected | Observed | Result | Reps |
|---|---|---|---|---|
| 5a raw reads, real LCM, no fakes | log_size 409600000, log_length grows | detach=detached, storer SharedXMLBackendProvider; log_size 409600000 all reads; log_length 0 -> 8041 (1 edit) -> 24123 (3 edits); read_commit_state never None | PASS | 3 |
| 4 custom field added by a separate process (UpdateCustomField, non-undoable task) while the real detached worker parses | defined at A (worker attached), B (worker closed), C (after another process edits + closes) | defined in a fresh open and in .fwdata at A, B and C. The adder was Master each time (no lock file while the detached worker parsed) | PASS | 3 |
| 3 WritingSystems.Ensure via run_module in a batch, API index loaded (125 entities, asserted) | detached allowed; undetached project_locked | detached: first call api_discovery_required (gate ran discovery), same code resubmitted: ok, LDML present, fresh open ok. Undetached (injected): project_locked, nothing written. qaa-x tags removed from the machine store | PASS | 1 each |
| 5b guard, COMMIT_LOG_LIMIT=1e-5 via commit_limit_worker (real reads) | other-process edit: run ends failed CommitLogFilling, earlier results kept, worker closes project, new run works | stage failed, CommitLogFilling in status and log, 4-5 words kept, commit-log section gone, no lock, new run 2/2 completed | PASS | 3 |
| 5c guard, production limit 0.5 | does not fire | run continued (82-87 words 25 s after the edit), no CommitLogFilling | PASS | 3 |
| 1 parser switched to XAmple mid-batch, then confirmed filing | refused parser_engine_mismatch, 0 analyses, claim released | confirm call returns ok + run_id (accepted at the door, as designed); the filing run ends stage failed, filing state refused_midrun, parser_engine_mismatch in status and log; 0 analyses created on 23 words; claims.lookup() is None, no active claims | PASS | 3 |
| 1 control: HC still active | filing completes | state completed, 138 analyses on 23 words, claim released | PASS | 1 |
| 2 stems broken mid-batch (40 stems), then filing | refused, nothing filed | state refused_midrun, 0 created, claim released | PASS | 1 |
| 6a real worker killed 0.3 s after another process saves, IDLE | edit survives | marker in .fwdata and fresh open, worker attached at kill, 0 parses done | PASS | 3 |
| 6b same, PARSING (1-2 parses done at kill) | edit survives | survived | PASS | 3 |
| 6c same, parsing + third process P attached | W and P markers survive, P closes ok | survived (in one rep W's marker was not yet in .fwdata at W exit but present after, fresh open ok) | PASS | 3 |
| 6d no edit (40 words, index loaded) | no warning | flag False, status/summary not warned, record has no project_changed_since_open at all (no false) | PASS | 1 |
| 6e run_module edit in a batch (early and late, 300 words) | new warning text shown, record says true | run_module ok, marker in .fwdata at return, flag set at once, try_word + status + summary warned; meta.json has `true` in both the batch and the try_word record, `false` in none | PASS | 3 each |
