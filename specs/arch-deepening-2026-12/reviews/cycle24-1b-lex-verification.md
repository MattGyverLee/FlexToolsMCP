# Cycle 24 verification: 1b P1 fixes (8651794, refs #491)

**Verdict:** [PASS] | HEAD 74e77b8 (8651794 is an ancestor) | run_mode live | Project: Target
**Evidence:** specs/arch-deepening-2026-12/evidence/live-1b-p1.md

## Live
FLEXLIBS_REQUIRE_LIVE=1 e2e gate: 4 passed, 0 skipped (P-A2, P-A3, two persistence tests), 199s, first attempt (one earlier lock on a count probe, cleared after 60 s). TEST_ headwords 0 pre and 0 post. Informational entry count went 252 -> 0 during the window (shared Target; the e2e sweep only deletes TEST_ GUIDs; not attributed to this run).

## Probes (validate_only, real index, read-only)
- ws.wrapper and ws.raw.container: status validated, verdict free, probed true, exclusive_access blocks and project_lock keys match live-491.md.
- casting and typo scripts: "would auto-fix" note present and now ends "a write_enabled=True run is rejected until the source is edited".
- Probe scripts need skip_api_check=True (probe-process artifact, not a regression).

## Mock suite
6053 passed, 1 skipped, 0 failed, 348 files, 12 chunks (all under 4 min; each file once). tests/evals: 49 passed, 3 skipped, 0 failed. Combined 6102 passed / 4 skipped, which equals the expected baseline plus new tests.

## Goldens x2
18 files incl. test_preflight_discovery_log_host_seam.py: 354 passed both runs; `git status --short tests/golden` empty.

## Integrity
`validate_integrity.py server`: all [OK] (32 tools documented). The tool_definitions check reports "DEGRADED: runtime import check failed" for the AST path; this is a pre-existing degradation note, not a failure.

## Coverage limits
requires_exclusive_access refusal branch not live (FLEx not holding Target). No P0/P1 found.

## Recommendation
APPROVE
