# Tasks -- architecture deepening (2026-12)

See `CAMPAIGN.md` for lanes, leases, gates, and decisions. Each task id is
`T<nnn>`. Each item's tasks follow the same template: design -> characterize ->
implement -> verify -> review -> merge. They are expanded into concrete tasks
when the item's wave opens, not before.

## Wave 0 -- read-only scoping (skill-independent)

- [ ] T001 [A] Build a two-direction gate inventory, run_module (execution.py:3866-5300)
      vs validate_only (:2524-3131). For each gate record: detector function,
      file:line in both paths, the `write_enabled` gating, and the severity
      (reject / warn). Also give `detect_getall_unsafe_idiom` (:5170) its
      gating. Mark each difference as drift or by-design.
- [ ] T002 [C] Trace wordform whitespace. Can a padded form reach record.py:825,
      sandbox/classify.py:168, sandbox/store.py:497, or
      handlers/parse/sandbox_checks.py:472? Which of these keys are persisted
      (sandbox corpora, run records)? Is a migration needed? (feeds D2)
- [ ] T003 [B] Verify #7's unconfirmed claims. Does nav-graph / reverse-mapping
      always load the latest file regardless of the detected version? Can
      parallel loaders start overlapping refreshes? List every site that
      re-derives a library prefix or the version choice.
- [ ] T004 [all] Inventory the live gates. Confirm that
      `tests/test_issue92_write_path_e2e.py` covers a run_module write, name the
      live test that covers a filing WRITE and a scan run, and list the gaps.
      Each gap becomes a prerequisite task in the owning lane.
- [ ] T005 [B] Take an envelope baseline. For every tool in tool_definitions.py,
      check whether its real `call_tool` output carries `_contract` and `status`
      today. List the non-conforming tools (feeds 2a and 2b).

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

## Done

- [x] T000 Campaign plan: lanes, leases, gates, per-item scope (cycle 1, lex-lead)
