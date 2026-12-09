# Cycle 22 /code-review, Spec axis: item 1b preflight-module (#485-#492)

**Range:** `git diff 1df777a^..2d3fc4f -- src tests` (worktree arch-1b-7-contract-cleanup). **Sources:** #484-#492, ADR-0001, CAMPAIGN.md 1b, tasks.md T040.*.

## Criteria

Paths: `pf/` = `src/flextoolsmcp/server/preflight/`, `ex` = `handlers/execution.py`, `t/` = `tests/`.

| # | Criterion | Verdict | Evidence |
|---|---|---|---|
| 485 | Parity covers every gate, both modes | MET | t/test_preflight_parity.py:329 |
| 485 | Multi-gate fixtures (hvo+acf write; casting+later read-only) | MET | parity:439, :468 |
| 485 | Golden per rejection, byte for byte | MET | 26 files; test_preflight_goldens.py:180; untouched after 1df777a |
| 485 | Timing baseline | MET | evidence/1b-preflight-timing-baseline.md |
| 485 | T010 P2s | MET | Verdict enum parity:67; T040.1/.2 |
| 485 | Loader into conftest | MET | conftest `_load_server_module` |
| 485 | Test-only, suite green | MET | 1df777a has no src; cycle 13: 5929/0 |
| 486 | REQUIRE_LIVE fails, not skips | MET | conftest `require_scratch_project` |
| 486 | TEST_ seed by GUID | MET | e2e `_Seeded` :74 |
| 486 | Error code + unchanged after reopen | MET | e2e:596-643 |
| 486 | Live VO test still passes | MET | e2e:537; cycle 13 |
| 486 | Before/after evidence | MET | cycle13-lex-verification |
| 492 | No count assertion | MET | e2e:347-349 (printed only) |
| 492 | Red demos | MET | t/test_issue92_fixture_helpers.py; cycle 14/16 |
| 492 | Live 0 skips, 0 TEST_ | MET | cycles 14, 17 |
| 492 | Suite passes | MET | cycles 15, 17 |
| 492 | Docstring fixed | MET | no "no entries" text remains |
| 487 | VO output unchanged except checks[] order | MET | parity:499; [:5] and Gate 16 settled per spec |
| 487 | Parity + caller tests (49,142,279,303,306x2,313) | MET | cycle 17 verification |
| 487 | Seam tests: fake index, raising session, static host; verdicts, order, syntax stop | MET | test_preflight_module.py:55 StrictSession, :228, :296, :338 |
| 487 | preflight() changes nothing | MET | module:371, :402 |
| 487 | Gate labels kept as names, not renumbered | **NOT MET** | see P1-1 |
| 488 | Goldens pass except D1 (with reason) | MET | goldens unchanged; D1 at parity:557 |
| 488 | Seam tests: update rule, limits, acceptance, recheck, earlier-gate note | MET | test_preflight_autofix.py:63-352 |
| 488 | Timing within 2x/3x | MET | cycle 19: 0.68-0.85x |
| 488 | Live P-A3 + VO | MET | evidence/live-488.md |
| 488 | Suite passes | MET | cycle 19: 6062/0 |
| 489 | VO verdict = RM outcome | MET | test_preflight_vo_autofix.py:67; live-489 real-index probe |
| 489 | Note names the fix | MET | vo_autofix:85 |
| 489 | VO changes nothing (#49); live passes | MET | vo_autofix:150; live-489 |
| 489 | Write runs: no fix, no note | MET | vo_autofix:121 |
| 490 | Runner lists no gates | MET | preflight_runner.py:252-275 (error code from render) |
| 490 | Changed expectations listed | MET | 0177167 body: none changed; 4 new entries in 75aee93 |
| 490 | Corpus without FieldWorks | MET | evals 45, then 49 |
| 491 | One gate chain | MET | pf/gates.py:1079 GATES; residual P2-3 |
| 491 | No handler patches of detectors/global reads | MET | only the `_host_factory` seam (preflight_pin_support.py:132) and a `preflight` spy (contract_cleanup:146) |
| 491 | Suite + characterization | PENDING | programmer 6100/0; cycle 22 verification |
| 491 | Live P-A3 + VO | PENDING | no evidence/live-491.md yet |

Totals: 35 MET, 0 PARTIAL, 1 NOT MET, 2 PENDING.

## Findings

**[P1-1] The Gate N labels were deleted, not kept.**
- The 21 pre-1b `# --- Gate N: name ---` labels are gone: gates.py uses `# --- name ---`.
- Story 29 and CAMPAIGN "Must preserve" require them. These references now dangle: validators.py:7938 ("Gate 3"), e2e:634 ("Gate 4"), preflight_runner.py:154 ("Gate 5"), docs/workflow-detail.md:197-323.
- Fix (minutes): restore the `Gate N:` prefixes, or add a label column to `GATES`.

**[P2-1] GateOutcome has no error code or label** (#484 decisions, story 16). The error code is reachable only through `render()`, which is how the evals runner gets it.

**[P2-2] A stateless read bypasses HostProbe.** At ex:2261, `should_skip_discovery_gates` is called without `stateless=`, so it reads the environment. Log-only, but it diverges under an injected StaticHost.

**[P2-3] The syntax rejection is rendered twice:** at gates.py:140-150 and at ex:3202-3209. Only the ex copy is golden-pinned.

**[P2-4] The seam-2 tests still patch internals:** about 17 `autofix.*` patches, a `gates` spy at autofix:360, and diagnostic_report_reconstruction:713. This meets #491's wording but not story 37.

**[P2-5] Shape differences from #484:** the request has no `intent` and the report has no original code. Both follow from ADR-0001's render split and nothing consumes them. Amend the #484 text.

**[P2-6] Same-gate and later-gate rejections after a fix carry no auto_fix_note.** The D1 rejection (parity:557) names a cast the user never wrote. This is literal to story 9, but it is an explainability gap.

## Known deviations: rulings

- **Typo fix on an unknown_method first reject:** accepted. It keeps the #306 behaviour and is recorded in ADR-0001 and on #488.
- **Note only on passed entries:** sound (vo_autofix:236).
- **Casting+typo no-fix:** sound, because validate_only and run_module agree (vo_autofix:184).
- **Exclusive-access check reuses `report.cert`:** equivalent, because write runs never auto-fix (ex:4148). It is **scope creep** (#484 puts it out of scope), accepted on the condition that cycle 22's live exclusive-access probe passes.

Other additions are in scope: the kernel `stateless=` parameter (port seam), the 4 corpus entries, and the find_examples fix (T040.8).
