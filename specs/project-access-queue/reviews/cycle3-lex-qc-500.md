# Cycle 3: lex-qc review of the #500 fix (T082; 420fa8b, 7935ddd)

Saved by the main session from lex-qc's returned text (condensed). Read only, nothing run.

**Verdict: FIX ISSUES (small).** The detach helper is sound. Fix both P1s before main.

## P1
- **P1-1 (proved) "unknown" is stored as false.** `RunMeta.project_changed_since_open` is
  `bool = False` (record.py:410), written on every progress update (runner.py:553) and
  serialised by run_log.py:307. So the run log says `false` for runs whose check was
  unknown, skipped or never run (filing runs). Status and try_word correctly omit it. Fix:
  Optional, default None, dropped unless True. Test: no signal gives no key or null.
- **P1-2 (proved, performance) the check runs on every word** until the first True
  (worker_loop.py:655): 2-3 reflective reads each, no timing evidence. Fix: first word, then
  at most every N seconds or words. Test: 1000 unchanged words, a handful of calls.

## P2
- A skipped detach on a shared project reads as "unchanged", because our own timer keeps
  the generations equal. Fix: None when shared and not detached.
- The STORER_ALLOWLIST marker matches the whole line, so a second `Invoke` chained there
  would pass. Tie it to the `GetMethod("GetMetadata"...)` receiver.
- Sharing OFF adds a stat and a type read, so "exactly as before" is not accurate wording.
- A false "changed" is possible from log commits unflushed at open.
- `_project_change_reported` / `_project_change_unknown_logged` are never pruned.
- If `CloseProject` fails before the reopen, the reopen raises; no hang or loop (suspect).
- Stale docstrings: own_worker.py, models.py:923.
- A change during the last word is not seen.

## Checks
- A worker cannot stay Master with its timer stopped, unless the reopen itself raises, and
  then nothing is leaked. One retry, never a loop.
- No branch-only imports. `_exit_hung_close` docstring accurate.
- The boundary exemption is justified (GetMetadata is private static, no public
  alternative). The artifact.md sentence is narrow but misleads until P1-1 is fixed.
- No test that a failed reopen propagates.

## Who relied on the busy worker's .fwdata.lock (sharing ON, detached)
| Component | Now | Safe? |
|---|---|---|
| own_worker.py | role None, COEXISTS unreachable | yes |
| filing.py rows 8-12 | row 8 no longer fires; filing runs beside the reader | yes (suspect) |
| runs.py parse_release | uses in-memory worker_busy | yes |
| execution.py _release_own_worker_or_refuse | not entered | yes |
| execution.py exclusive-access gate, live_peer | reader invisible; "equivalent" | suspect |
| diagnostic_health.py | NOT REVIEWED, see below | - |

Stand-alone risk: the reader pins the commit log and main would have no guard for it.

## Main session corrections
- diagnostic_health.py does exist (server/handlers/diagnostic_health.py). lex-qc did not
  find it, so that row is open. It re-scans for stale locks on each call (line 605).
- lex-qc said the 50% LogLength guard exists in project_queue.py. It does not; it is only
  planned (T027).
- Conflict to settle: for the exclusive-access gate lex-qc says before and after are
  "equivalent" (both ungated via COEXISTS), while lex-domain says such runs were refused
  before. Needs a check in code or live.
- lex-domain's parser-switch gap (filing never re-checks the active engine) is confirmed by
  grep: worker_filing.py uses active_engine() only inside an error detail.
