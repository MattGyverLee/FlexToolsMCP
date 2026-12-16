# Cycle 2 live verification: #500 and detach (T008)

Probe: `tests/live_support/detach_probe.py` (re-runnable, not pytest-collected). Fresh `CP4-Scratch-DP-*` copy of Sena 3 per repeat, deleted after. Real separate processes opened like our worker; Master state read from LCM by reflection. Kills: real pid and launcher tree, verified gone. Marker checked in `.fwdata` and by a fresh open. R reader, W writer, P third LCM process (weaker than FLEx).

| Test | Expected | Observed | Result | Reps |
|---|---|---|---|---|
| A1 ON, no detach, R idle, two writers in a row | markers land via idle-save | timer runs: marker in `.fwdata` 4.9-10.6 s after commit; saves 9.3-10.1 s apart | as expected | 3 |
| A2 kill R 0.3 s after W exit | survives, else #500 | LOST 4 of 6 (R open 6-8 s); 2 survived (timer fired during W's close) | #500 reproduces | 6 |
| A3 kill R 22 s after | survives | survived | pass | 3 |
| A4 R in a real parse loop | as A2/A3 | 0.3 s: LOST 2 of 3; 22 s: survived 3 of 3 | #500 under parse | 6 |
| A5 A2 plus P (writable peer) | survives; P saves | 2 of 3: marker lost, P's save failed ("commit log and XML file are in an inconsistent state"); 1 fine | fail | 3 |
| A6 real ParseWorkerClient (HC active, 30 parses queued), W edits, aclose() | edit survives | worker was Master. 5 s kill fired 3 of 3 (aclose 5.4 s); edit survived 3 of 3, landed during the 5 s. Loss not hit | pass, window not hit | 3 |
| B1 ON, detach | lock gone, stays gone | gone, Master empty, still gone at 30 s | pass | 3 |
| B2 ON, detach, R attached | marker at W exit | present (W became Master) | pass | 3 |
| B3 ON, detach, kill R 0.3 s and 22 s | survives | survived | pass | 6 |
| B4 ON, detach, P already Master | P saves | P and W edits saved | pass | 3 |
| C1/C2 OFF, detach, R alive | 2nd open, W save work; R reads | all worked; R reads memory (snapshot, W's edit unseen); a wordform parsed in 3.6 s | pass | 3 |
| C3 OFF, no detach | both opens fail | both `FP_FileLockedError` | pass | 3 |
| D ON and OFF, detach, R closes | `.fwdata` hash, mtime, WS and SharedSettings files unchanged; marker kept | all unchanged | pass | 6 |
| E timings | | open 1.6-3.6 s; StopSaveTimer under 1 ms; unlock 0.02-0.06 s; close 1.0-3.2 s | | 80 |

## Verdicts

**#500 reproduced: YES.** Sharing ON, our read-only process opens first (so it is Master), another process saves and exits, the reader is killed before its idle-save runs: the edit is gone from `.fwdata` and a fresh open. Exposure is the idle-save cycle, not "until close": saves come about every 10 s, so an edit can wait that long. A killed Master can also break a live peer (P's next save failed, 2 of 3). Not reproduced through the real `aclose()` path: its kill comes 5 s after the request, and the edit had landed by then.

**Detach works: YES, both modes.**
- ON: Master cleared, `.fwdata.lock` removed and not retaken in 30 s, the next writer becomes Master and saves at exit, killing the detached reader loses nothing, an existing Master keeps saving.
- OFF: lock released, a second read-only open and a writer both succeed while R lives, R keeps reading and parsing from memory.
- A detached reader's normal close changes nothing on disk.

## Surprising

With a parse in flight the worker never shut down within 5 s (3 of 3), so the kill always fires. Whether `CloseProject` had started is unknown (worker stderr was empty).

## Not tested

Real FLEx; the real worker detaching (it does not yet); larger projects (1462 entries here); a full commit log.
