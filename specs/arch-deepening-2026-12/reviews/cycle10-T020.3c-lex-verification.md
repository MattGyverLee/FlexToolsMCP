# Cycle 10 T020.3c - LEX verification of 159e19b (HEAD 47d9739)
Verdict: **BLOCKER** (home_tripwire fired, reproducibly, on seed 1111). Index guard clean before/after; tree clean apart from untracked report files.

Module alone: 99 passed, 1 skipped (13.9 s). OK.

| seed | passed | failed | skipped | errors | wall |
|------|--------|--------|---------|--------|------|
| 1111 | 5826 | 4 | 4 | 1 (tripwire teardown) | 22m29s |
| 1111 rerun (full dumped order, solo) | 5826 | 4 | 4 | 1 (same) | 22m16s |
| 2222 | 5826 | 4 | 4 | 0 | 22m27s |

(1111 and 2222 ran concurrently; machine did not sleep.)

## Failure classification
- canonical_intents::test_rows_are_flagged_and_ready_to_import (both seeds): ALLOWLIST (#481).
- list_recipes test_source_local_only, test_source_all, TestListSkeletonsAlias::test_alias_shape_and_deprecation (both seeds): ALLOWLIST (#481).
- preflight_parity: did not fail. No non-allowlist test FAILED.
- ERROR at teardown of test_envelope_sweep.py::test_reemit_site_ensure_next_step_keeps_envelope_and_extras (seed 1111 only): NOT allowlisted. `AssertionError: real ~/.flextoolsmcp changed ... modified: ["update-check.json"]`.

## home_tripwire (step 6)
Hits: s1111 = 1 error (5 grep lines), s1111-rerun = 1, s2222 = 0. Any hit is a BLOCKER by the brief.
Diagnosis (partial): the real ~/.flextoolsmcp/update-check.json was rewritten about 50 s into each full seed-1111 run (mtime 00:43:51 and 01:13:03; stamp epoch matches), i.e. around the sweep window (items 152-251). Writer is the update-check daemon thread (update_check.ensure_background_refresh; path_fn=_cache_path calls Path.home() at thread time, so it is not covered by redirect_home_constants, which patches only CONFIG_DIR/CONFIG_FILE/USER_DATA_DIR/BACKUP_ROOT). Not reproduced in the first 251 or 400 items of the same order, with or without the sweep (mtime unchanged, sweep passes), nor module alone. So I could not prove the sweep (vs. an earlier test's daemon thread, or a timing race with the 24h-TTL cache read through a redirected HOME) is the origin; step 5b replay-without-sweep is not decidable for a module-scoped tripwire. The redirect did NOT make the real home unreachable for this file.
Suggested fix: also redirect/stub update_check (set the opt-out env var, or monkeypatch update_check._cache_path) in isolated_home or the sweep fixtures.

## Observation
server.sandbox.store still lingers in sys.modules at session end (both seeds).

Orders/logs (scratchpad out\): c10-s1111.order/.log, c10-s2222.order/.log, c10-s1111-rerun.log, c10-prefix*/c10-p400* logs.
