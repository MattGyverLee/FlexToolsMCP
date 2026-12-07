# Cycle 11 T020.3d: lex-programmer (suite-wide update-check opt-out)

The lex-programmer agent did steps 1-3 and pushed both commits. It stopped during step 4, the full-suite run, when the session ended. The main session then ran step 4 and wrote this report.

## Issue and commits
- **#482**, "tests: suite-wide update-check opt-out (real-home write + PyPI egress from tests)". Labelled needs-triage; closed by fa1a90f.
- **fa1a90f** `test: suite-wide update-check opt-out (closes #482)`:
  - `tests/conftest.py` `pytest_configure` sets `FLEXTOOLSMCP_NO_UPDATE_CHECK=1` when it is unset, before the early return on `FLEXTOOLSMCP_LOG_DIR`.
  - `tests/test_update_check.py` autouse fixture deletes that variable, so its non-opt-out tests still exercise the update check.
  - `tests/test_envelope_sweep.py` gains a regression test that `opted_out()` is True under `isolated_home`.
  - Nothing under src/ changed. `_HOME_TRIPWIRE_SKIP` is unchanged, and the sweep sets nothing itself.
- **d721275** `test(envelope): assert nested next_step at re-emit site 1 (refs #479)`. This is lex-qc's cycle-10 P2.

## Attribution (step 1d, static; full text in #482)
- In the c10-s1111 order, all 29 `test_update_check` items come after the sweep (lines 152-251), so none of them could have reset the latch before the sweep ran.
- The thread that wrote the real home therefore started either in the sweep itself or in one of the roughly 151 earlier items, which run with the real home.
- `test_recipe_cli` runs at line 5153, much later, so it is excluded.
- The static check cannot decide between those two. The fix covers both cases.

## Test counts (main session, HEAD d721275)
| Run | Passed | Skipped | Failed | Time |
|---|---|---|---|---|
| `test_envelope_sweep.py`, `test_update_check.py`, `test_recipe_cli.py` | 140 | 1 | 0 | |
| Full suite, `-m "not requires_flex"`, default order | 5831 | 4 | 0 | 19m39s |

The full run also deselected 120 tests.

## Guards
- Index guard after the full run (`git status --porcelain src/flextoolsmcp/index`): empty.
- Real `~/.flextoolsmcp/update-check.json`: its mtime is still Dec 6 01:13, the cycle-10 write, so the full run did not write it.
