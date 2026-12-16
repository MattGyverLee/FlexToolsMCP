# Cycle 3 live verification (T082, T084, T085, D, E)

HEAD be4b7db + probe commits. Python C:\tmp\paq-venv-4131 (pyflexicon 4.13.1), FLEXLIBS_REQUIRE_LIVE=1,
PYTHONPATH = worktree src. Probe: `tests/live_support/detach_probe.py` (+ `unlock_fail_worker.py`).
Source: disposable copies of Sena 3 (`CP4-Scratch-DP-*`, HermitCrab made active; shared copies via make_shared),
all deleted. Reps R: W = other-process writer, P = third LCM process. Marker = edit in a lexical entry field.
Before the session stop: A, B, C1, C8. Re-run or run after it: everything else.

| Test | Expected | Observed | Result | Reps |
|---|---|---|---|---|
| T84 ON | section present attached / detached / only detached; absent after close | all True; False after close and 3 s later | PASS | 3 |
| T84 ON, opener other case | name seen | section carries the name AS OPENED; on-disk name absent; production name reads absent while attached | DEFECT | 3 |
| T84 OFF | absent | absent throughout | PASS | 3 |
| T84 pytest (tests/test_commit_log_section_live.py) | pass | 2 passed, exit 0 | PASS | 1 |
| T85 ON detached / ON undetached / OFF detached | WS edit survives reader close | LDML identical to post-edit file, fresh open reads new value | PASS | 3 each |
| T85 OFF undetached | n/a: lock held | W cannot open (expected) | n/a | 1 |
| C1 ON | no .fwdata.lock, we are not Master, idle and parsing | lock False; later undetached probe opens as Master both times; parse in flight | PASS | 3 |
| C2 control (A2, undetached reader, kill 0.3 s) | loss still reproduces | edit LOST 4 of 6 | control valid | 6 |
| C2a idle / C2b parsing | edit survives kill 0.3 s after W exit | survived (kill 0.30-0.32 s; worker attached; 1 of 120 parses done) | PASS | 3 + 3 |
| C2c parsing + P Master | P's next save works | P closed OK, both markers in .fwdata, fresh open ok | PASS | 3 |
| C3 aclose() during parse | edit survives | survived; aclose 5.4 s, kill fired 3/3 | PASS | 3 |
| C4 results vs undetached worker (OFF) | same | 25 words (14 parse): identical counts; ON detached, OFF not | PASS | 1 |
| C5a no edit | no warning | none | PASS | 1 |
| C5b run_module write in batch (300 words) | succeeds, in .fwdata, batch + try_word warned | status ok, marker in .fwdata at return, batch and try_word warned, flag set at once | PASS | 2 early + 2 late |
| C5c lcm_storer on real LCM | False before, True after, never None | False x~60, True 0.07-0.25 s after edit, no None | PASS | 3 |
| E1 read_commit_state time | info | 400 calls: median 0.61 ms, p95 1.18 ms, max 36.3 ms | info | 400 |
| C5g WS add in batch | recorded | detached: ok, LDML present, fresh open ok. Undetached (injected): WS ok too | info | 1 each |
| C5g custom field in batch | recorded | detached: not refused by the gate, library fails (CreateField "not yet implemented"). Undetached: refused `project_locked` | info | 1 each |
| C6 stems broken mid-batch | refused or new grammar | confirm accepted, filing `refused_midrun`, 0 filed, analyses unchanged | PASS | 1 |
| C6b parser switched to XAmple mid-batch | info | NOT refused: filing completed, 138 analyses created on 23 words | DEFECT | 1 |
| C7 forced unlock failure (injected) | reopen undetached, still parses | stderr "detach failed ... closed and reopened", lock present, worker is Master, parses return | PASS | 3 |
| C8 OFF | lock kept | lock present idle and parsing, 2nd open FP_FileLockedError, no detach | PASS | 3 |
| D3 small edit | info | LogLength 8,041 B per edit (16,082 after two); 0 after reader closed + another save | info | 3 |
| D4 filing, reader attached | info | 40-word scope: 317,334 B in one generation | measured | 1 |
| E suites | pass | test_parse_live -k scenario_2 (Sena 3): 2 passed, exit 0; test_parse_live_cp4: 11 passed, exit 0 | PASS | 1 |

## Verdicts
**A (T084).** The section name works for an opener that uses the on-disk spelling: visible from another
process while a reader is attached, detached, and absent afterwards; sharing OFF has no section. DEFECT: LCM
names the section with the spelling the opener passed. An opener using another letter case creates
`<as opened>_CommitLogMetadata`; production's name (on-disk stem) read absent 3/3 while that process was
attached, so D4 would see "nobody attached". T083 fixes our own openers only. (Mutex name not tested.)

**B (T085).** No loss in either sharing mode: a WS edit made by another process while a reader was attached
stays in the LDML after the reader closes and on a fresh open, detached or not, 3/3 each. Side note: a WS
save writes the machine-wide store (`ProgramData\SIL\WritingSystemRepository\3`); only my private-use tag
changed, and I removed it. Editing an existing WS on a test copy would change the shared store.

**C.** The fix holds on the real worker with sharing ON: no lock file, not Master, edits survive a kill 0.3 s
after the writer exits (idle and parsing), a third process still saves, and aclose() during a parse loses
nothing. The control loses 4 of 6 under the same conditions today, so the window is real. Results match an
undetached worker. The unlock-failure fallback works (injected). OFF is unchanged. The own-peer Generation
read works on real LCM and costs about 0.6 ms (worst 36 ms). Caveats: C5b edits landed about 14 s after the
worker opened, so "within the first 10 s" is shown only by the direct sampler (C5c), not through the worker.
A try_word after the batch ended was not warned (the worker had reopened and sees the edit): correct, not a
miss. run_module allowed a WS add with the worker detached (and, injected-undetached, also allowed it); the
custom-field case differs by detach (see table) but flexicon cannot create one in this path, so it is
untested beyond the gate.

**C6.** Broken stems: filing was accepted at preview and confirm, then refused by the filing worker
(`refused_midrun`), nothing filed. Active parser switched to XAmple: filing was not refused and wrote 138
analyses (the filing worker still parsed with HermitCrab). lex-domain's reading is confirmed. One run each.

**D.** The 10-30 MB estimate is too low. One 40-word filing wrote 317,334 B (7.9 KB per scope word, 13.8 KB per
word that parsed, 2.3 KB per analysis, 138 analyses). Filing 5,000 words at the same mix is about 40 MB
(9.7% of 409,600,000) by scope word, about 69 MB (16.9%) if every word parses; the design's 10% line is
crossed in the second reading. It was one commit (generation 1). A small edit costs 8 KB. After the reader
closed and another process saved, LogLength read 0; I did not separate close/save from the fresh open.
One project, one run: treat the figures as an estimate, not a bound.

## Not tested
Real FLEx window. Sharing-OFF kill tests. A real 5,000-word filing or log-full behaviour. Custom-field
creation. Whether the C5g undetached WS add is allowed for a reason other than the missing lock. The mutex
(not section) name with another letter case. Edits inside the worker's first 10 s of open through the worker.
test_parse_live.py (other tests), test_parse_live_cp3.py: skipped, they open IndonesianHC-Complete or Malay in
place. cp4 evidence files the suite rewrote were restored with git checkout.
