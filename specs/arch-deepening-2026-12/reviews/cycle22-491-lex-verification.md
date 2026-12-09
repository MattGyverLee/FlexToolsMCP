# Cycle 22 verification: #491 (HEAD 6fc23bc, code 2d3fc4f)

Evidence: specs/arch-deepening-2026-12/evidence/live-491.md (run_mode: live, Target)

## Criterion 1: one gate chain -- PASS
Grep of src/ shows no certify_script_readonly call in handlers/execution.py; the only callers in the gate path are preflight/gates.py (ctx.cert set once, ~l.490) and preflight/autofix.py. `_compute_casting_decision` and `patch_preflight` have zero matches in src/ and tests/. Execution.py retains `helpers as _pf_helpers` only as a constants/helper import (RAW_UOW_PATH, AUTO_DISCOVER_CAP, inline_discovery_docs), not a gate chain; the gate list is preflight.gates.GATES, and run_module/validate_only use `_host_factory`.

## Criterion 2: no test patches detectors/global reads via run_module -- PASS (static)
`patch_preflight` is gone; tests inject StaticHost via `execution._host_factory`. test_preflight_contract_cleanup.py passes. Not independently audited per-test beyond grep.

## Criterion 3: full non-flex suite and 1b/1 characterization -- PASS
10 chunks covering all 348 test files exactly once (coverage diffed against the file list): 935+394+306+143+515+536+869+1015+923+464 = 6100 passed, 4 skipped (collect-only: 6104 selected), 0 failed. Matches the programmer's 6100/4. Goldens/parity/module/vo_autofix/contract_cleanup: 232 passed on two consecutive runs. `git status --porcelain tests/golden src/flextoolsmcp/index` is empty. (Chunks c_06 and c_08 ran 4:00 and 5:34, over the 4 minute target but all passed.)

## Criterion 4: live P-A3 and validate_only -- PASS
Target, FLEXLIBS_REQUIRE_LIVE=1: 4 passed, 0 skipped in 221.63s, including P-A2 and P-A3. Post-run Target: 0 TEST_ headwords (0 entries; pre-run count not separately measured).

## Cert-reuse write-path probe -- PASS with a coverage limit
validate_only exclusive_access output for a wrapper row (ws.wrapper) and a raw row (ws.raw.container) is identical to pre-cert-reuse dccf0ff. Target was not held by FLEx (verdict "free"), so the refusal branch was NOT exercised live; only mock tests cover it. No write-enabled run (no residue-free shape).

## Overall: PASS
