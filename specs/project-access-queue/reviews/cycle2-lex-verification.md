# Cycle 2 live verification: #500 and detach (T008)

Probe: `tests/live_support/detach_probe.py` (re-runnable, not collected by pytest). Fresh `CP4-Scratch-DP-*` copy of Sena 3 per repeat, deleted after. Separate real processes opened as our worker does. Master state read from LCM by reflection; backend confirmed per copy. Kills: real pid plus launcher tree, verified gone. Marker checked in `.fwdata` bytes and by a fresh open. R = reader, W = writer, P = third LCM process standing in for FLEx (weaker: real FLEx has its own save schedule).

| Test | Expected | Observed | Result | Reps |
|---|---|---|---|---|
| A1 ON, no detach, R idle | marker appears via R's idle-save | idle-save timer runs in our process: marker in `.fwdata` 5-6 s after W's last log line | as expected | 3 |
| A2 kill R 0.3 s after W exit | survives, else #500 | LOST in 4 of 6 (R open 6-8 s; absent from `.fwdata` and a fresh open). Survived in 2 (timer fired during W's close) | #500 reproduces | 6 |
| A3 kill R 22 s after | survives | survived | pass | 3 |
| A4 busy read loop (not a parse) | as A2/A3 | 0.3 s: lost 1 of 3; 22 s: survived 3 of 3 | as A2/A3 | 6 |
| A5 A2 plus P (writable peer) | survives, P saves | 2 of 3: W's marker lost and P's save failed ("commit log and XML file are in an inconsistent state"); 1 of 3 fine | fail | 3 |
| A6 real ParseWorkerClient, W edits, aclose() | edit survives | aclose took 4.1-5.4 s; the 5 s kill fired in 1 of 3 (3 of 3 in an earlier run). Edit survived 3 of 3: the timer had already saved it | pass, loss window not hit | 3 |
| B1 ON, detach | lock gone, stays gone | lock gone, Master empty, still gone after 30 s | pass | 3 |
| B2 ON, detach, R attached | marker in `.fwdata` at W exit | present (W became Master) | pass | 3 |
| B3 ON, detach, kill R at 0.3 s and 22 s | survives | survived (`.fwdata` and fresh open) | pass | 6 |
| B4 ON, detach, P already Master | P saves normally | P's edit and W's marker saved | pass | 3 |
| C1/C2 OFF, detach, R alive | 2nd RO open, W open and save work; R reads | all worked; R reads from memory (W's edit not visible: a snapshot); a real wordform parsed in 3.6 s | pass | 3 (+1 parse) |
| C3 OFF, no detach | both opens fail | both `FP_FileLockedError` | pass | 3 |
| D ON and OFF, detach, R closes normally | `.fwdata` hash and mtime unchanged, marker kept, WS and SharedSettings unchanged | all unchanged in both modes | pass | 3+3 |
| E timings | | open 1.6-3.6 s; StopSaveTimer under 1 ms; UnlockCurrentProject 0.02-0.06 s; close 1.0-3.2 s | | 80 |

## Verdicts

**#500 reproduced: YES.** Sharing ON, our read-only process opens first (so it is Master), another process saves and exits, the reader is killed before its idle-save runs: the edit is gone from `.fwdata` and from a fresh open. The exposure is the idle-save cycle (about 10 s after the edit), not "until close". A killed Master can also break a live peer: P's next save failed in 2 of 3. Not reproduced through the real `aclose()` path: the edit had already been saved when the kill fired.

**Detach works: YES, both modes.**
- ON: Master cleared, `.fwdata.lock` removed and not retaken over 30 s, the next writer becomes Master and its edit is in `.fwdata` at exit, killing the detached reader loses nothing, an existing Master keeps saving.
- OFF: lock released, a second read-only open and a writer both succeed while R lives, R keeps reading and parsing from memory.
- A detached reader's normal close changes nothing on disk.

## Surprising

- `aclose()` of an idle worker took 4-5 s, against about 1 s for a plain close here, so the 5 s limit is hit by ordinary closes.

## Not tested

Real FLEx; the real worker detaching (it does not yet); a parse through a detached worker; larger projects (1462 entries here); a full commit log; a parse in A4.
