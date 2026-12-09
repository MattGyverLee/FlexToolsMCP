# arch-deepening 1b (preflight-module): as built

**Status:** Complete and APPROVED by lex-lead 2026-12-09 (cycle 25 synthesis). Spec #484 (ADR-0001 hybrid design) closed; tickets #485-#492 landed on main, final fix commit `8651794`. #491 closed with the carve-out below.
**Start here:** the code is the truth. Read `src/flextoolsmcp/server/preflight/__init__.py` (`preflight()`, the auto-fix loop) then `gates.py` (`GATES`, evaluators). Design rationale: `docs/adr/0001-shared-preflight-module.md` (not edited by 1b).
**Follow-up:** deferred P2s are tracked in #497 (30 open items, 20 dropped as already fixed).
**Campaign docs:** `specs/arch-deepening-2026-12/` (tasks.md T040, reviews/, evidence/).

## What shipped
- `src/flextoolsmcp/server/preflight/`: one shared gate chain used by both `validate_only` (VO) and `run_module` (RM), so they cannot drift.
  - `__init__.py`: `preflight(request, env)`; the auto-fix loop re-runs from gate 1 after each fix (the write-gate guard); auto-fix runs only for read-only runs, one casting fix plus one typo fix.
  - `gates.py`: the ordered `GATES` tuple, one evaluator per gate, `# --- Gate N: name ---` labels (historical ids, not tuple positions); rejection renderers.
  - `types.py` (`PreflightRequest`, `PreflightReport`, `GateOutcome`, `Rejection`), `ports.py` (`ReadOnlySession`, `HostProbe`/`LiveHost`/`StaticHost`), `autofix.py`, `helpers.py`, `session_updates.py` (the only session writer).
- Test seam: `execution._host_factory` plus `install_host` in `tests/preflight_pin_support.py`; goldens import from `preflight_pin_support`.
- VO shows a "would auto-fix" note in `checks[]` (read-only runs only); `docs/TOOL-CONTRACT.md` and `USAGE.md` document it. CHANGELOG entry covers #485-#492.
- Evals runner (`tests/evals/preflight_runner.py`) is a consumer of `preflight()`; corpus now has entries for the reflection_bypass, nested_unit_of_work, hvo and addcustomfield gates.

## Tickets to commits
| Ticket | Scope | Commit(s) |
|---|---|---|
| #485 | pin preflight behaviour (test-only) | `1df777a` |
| #486 | P-A3 live blocked-write test | `3bc655b` |
| #492 | live fixture hardening | `9d2a031`, `062f315` |
| #487 | module + VO | `747ad35` |
| #488 | RM + auto-fix, write path | `3d74da3` |
| #489 | VO would-auto-fix | `dccf0ff` |
| #490 | evals runner | `0177167` |
| #491 | contract + cleanup | `75aee93`, `2d3fc4f`, `8651794` |

## Verdicts
| Cycle | Subject | Verification | QC |
|---|---|---|---|
| 17 | #487 | PASS (live 4/0, mock 6013) | PASS 88/100 |
| 19 | #488, #490 | PASS (live 4/0, mock 6062) | CONDITIONAL 86/100 (G1 evidence file only; met cycle 20) |
| 20 | #489 | PASS (live 4/0, goldens 251 x2) | PASS 90/100 |
| 22 | #491 | PASS (live 4/0, mock 6100) | CONDITIONAL 82/100 (P1-1 resolved by the carve-out) |
| 24 | 8651794 | PASS (live 4/0, 0 TEST_ headwords before and after; mock 6053 passed / 1 skipped; evals 49 passed / 3 skipped; goldens 354 x2) | PASS 93/100, no P0/P1, carve-out accepted |

## Live evidence (`specs/arch-deepening-2026-12/evidence/`)
`live-488.md`, `live-489.md`, `live-491.md`, `live-1b-p1.md` (cycle 24), `1b-preflight-timing-baseline.md` (+ `measure_preflight_timing.py`).

## Carve-out ruling (#491 criterion 1/2)
`_read_active_writing_systems` and `_peer_schema_guard_available` are exclusive-access (write-ladder) plumbing, not preflight global reads, so they stay patched on the handler module instead of behind a `HostProbe`. #484 "Out of Scope" (l.211) puts the exclusive-access gate after preflight. Recorded in the comment at `tests/test_exclusive_access_gate.py:427` and here. ADR-0001 was deliberately left unedited (an ADR edit needs the maintainer); #497 tracks recording it.

## Known limits / notes
- The `requires_exclusive_access` refusal branch is mock-only; FLEx was not holding Target during live runs.
- The Target entry count is informational: it read 252 before and 0 after the cycle 24 live window. **Attributed (2026-12-09):** another workspace's gramtrans workflow (python pid 51776) restored Target from its baseline backup `Target 2026-07-06 0218.fwbackup` at 11:43:39 -0600 (`Target/.gramtrans-035-restore.json`), inside the cycle 24 window (74e77b8 11:37 -> evidence commit 51ecf35 12:08; gate 199 s; Target.fwdata last written 11:46:58). The restored baseline has 0 LexEntry objects. This campaign's fixtures did not cause it.
  - Effect on the cycle 24 evidence: the 4/0 pass stands. Each test seeds its own `TEST_` entry and reads it back by GUID after a reopen, so a restore mid-test would cause a failure, not a false pass. The post-run "0 TEST_" reading proves nothing for cycle 24 about cleanup, because a restore would erase residue anyway. The cleanup invariant rests on cycles 14-22, and `tests/test_issue92_write_path_e2e.py` and `tests/conftest.py` have not changed since `062f315`.
- Verification-report cross-check (cycle 24): no HEAD or count mismatch. Header and evidence both say HEAD `74e77b8` (docs-only on top of code commit `8651794`; evidence landed in `51ecf35` after it). 6053 mock + 49 evals = 6102 combined and 1 + 3 = 4 skips, both match; "0 skipped" refers to the live run. Only the report's empty "pushed sha" field is incomplete (`51ecf35` is the commit that carries it).
- Pre-existing: a script with a casting problem and a chain typo gets no auto-fix (VO == RM, pinned by a combined test).
- The validate_only exclusive-access report now uses `report.code_tree`; with auto-fix on a read-only call it sees the patched tree, which that path never reads.
