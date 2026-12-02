# Tasks -- architecture deepening (2026-12)

See `CAMPAIGN.md` for lanes, leases, gates, and decisions. Each task id is
`T<nnn>`. Each item's tasks follow the same template: design -> characterize ->
implement -> verify -> review -> merge. They are expanded into concrete tasks
when the item's wave opens, not before.

## Wave 0 -- read-only re-baseline scoping (cycle 2)

Every task works on current `main` (cdf1c83), attributes changes in the
pre-sync delta `c1c751f..9b0ecd2` to PR numbers, and reports per candidate:
STILL REAL / ALREADY FIXED (by #NNN) / SCOPE CHANGED, with symbol anchors
`symbol @ file:line (as of cdf1c83)`. Reports go to
`reviews/cycle2-T00N-<agent>.md`.

- [ ] T001 [A] #1: enumerate EVERY gate in `handle_run_module` from scratch
      (not just the cycle-1 3+1 list; #380 added reuse-path gates) and diff
      against `_build_validate_only_checks`. Two-direction table: detector,
      anchors in both paths, `write_enabled` gating, severity, drift vs
      by-design. Verdict on 1a and on 1b's shape.
- [ ] T002 [C] #4: re-find all NFC "same word" sites (was 11), trace
      whitespace into the persisted ones (corpora, run records). Confirms or
      reopens D2. Refresh lane-C anchors in worker_filing / worker_real_backend /
      sandbox_checks.
- [ ] T003 [B] #7 (+ #9 startup half): re-verify nav-graph / reverse-mapping
      version choice and overlapping refreshes (now also via the
      `flextools_refresh_indexes` tool, #375); list every site that re-derives
      a library prefix or version; what #373 changed in server.py startup.
- [ ] T004 [all] Live-gate inventory: does test_issue92 still drive a real
      run_module write; which live test covers a filing WRITE and a scan run;
      gaps become prerequisite tasks.
- [ ] T005 [B] #2a/#2b: envelope baseline for every tool via real `call_tool`
      output (`_contract`, `status`, nested `error`, structured output from
      #373). Verdict on 2a (retire / test-only / still real).
- [ ] T006a [A] Scope delta for #2b (envelope-single) and #3 (runner
      module: runner + scan templates, project-open in the four runners).
- [ ] T006b [B] Scope delta for #8 (recipe catalogue; recipes.py +243, #380)
      and #9 (tool registry; dispatch.py +342, #375; what #373's registry
      manifest / structured output already did).
- [ ] T006c [C] Scope delta for #5 (parse-worker seam) and #6 (filing
      orchestration, `_SandboxPlan`).

## Wave 1

- [ ] T010 [A] 1a preflight-parity: write the parity test (fails on 3 hard blocks; getall advisory as a warning entry), add the gates, run the write-path gate
- [ ] T020 [B] 2a envelope-dedupe: write the conformance test, delete the api.py:392 builder, run the off-path gate
- [ ] T030 [C] 4 wordform-identity: create the one rule module, migrate 9 sites (D7a) or all 11 (D7b) per D2; off-path gate under D7a, write-path gate under D7b

## Wave 2

- [ ] T040 [A] 1b preflight-module (design pass first)
- [ ] T050 [B] 7 library-registry
- [ ] T060 [C] 5 parse-worker-seam (design pass first)

## Wave 3

- [ ] T070 [A] 3 runner-module DESIGN ONLY (interface + characterization goldens)
- [ ] T080 [B] 8 recipe-catalogue
- [ ] T090 [C] 6 filing-orchestration (design pass first)

## Wave 4

- [ ] T100 [A] 3 runner-module implementation
- [ ] T110 [B] 9 tool-registry

## Wave 5

- [ ] T120 [A] 2b envelope-single

## Gate rule (D0)

No implementation task below (T010+) is dispatched until its item's row in
CAMPAIGN.md "Gate log" shows: grilled (`/grill-with-docs`, main session with
user), design-it-twice where required (1b, 5, 6, 8), and `ready-for-agent`
ticket number(s) from `/to-spec` + `/to-tickets`. Wave 1+ task text is
PRE-SYNC and is rewritten in cycle 3.

## Done

- [x] T000 Campaign plan: lanes, leases, gates, per-item scope (cycle 1, lex-lead)
- [x] T000b Re-baseline plan after sync to cdf1c83; D0-D7 recorded; entry gate added (cycle 2, lex-lead)
