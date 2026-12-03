# Tasks -- architecture deepening (2026-12)

See `CAMPAIGN.md` for lanes, leases, gates, decisions, and the per-item scope
(re-baselined in cycle 3). Task ids are `T<nnn>`, and prerequisite tasks are
`P-<lane><n>`. Every item follows the same template: grill -> (design) ->
tickets -> characterize -> implement -> verify -> review -> merge. Its tasks
are expanded when its wave opens.

## Environment prerequisites (user decisions; block every lex-programmer dispatch)

- [x] E1 Decide the pyflexicon pin (a: build `.venv` with `pyflexicon==4.13.0`
      constraint -- recommended; b: fast-path index regen at 4.13.1 first),
      then create `.venv` and `pip install -r requirements.txt` in it. Until
      this is done, any `APIIndex.load` under 4.13.1 rewrites the tracked
      index (T005 incident).
      RESOLVED (cycle 4 check): option (a). `.venv` exists (Python 3.12.7) with
      `pyflexicon 4.13.0` installed, matching the shipped index.
- [x] E2 Fix the marker in `~/.claude/agents/lex-verification.md`
      (`requires_live_project` -> `requires_flex`), or accept the explicit
      gate command in CAMPAIGN.md "Live-gate command" being pasted into every
      lex-verification prompt.
      RESOLVED (cycle 4 check): the agent file now says the marker is per-repo
      (`requires_flex` in FlexToolsMCP). lex-lead still pastes the explicit
      Git Bash gate command into every verification prompt.

## Wave 0 -- read-only re-baseline scoping (cycle 2) -- DONE

All reports are in `reviews/cycle2-T00*.md`. They were synthesized in cycle 3.

- [x] T001 [A] #1 gate drift: STILL REAL, same 4 gates; undiscovered_entity row open
- [x] T002 [C] #4 NFC sites: STILL REAL; D2 holds (key-only clarification); D7a confirmed
- [x] T003 [B] #7 + #9 startup: both claims CONFIRMED; scope widened; two divergent startups
- [x] T004 [all] live-gate inventory: test_issue92 OK; no live filing write / scan / validate_only; test_issue130 is static; marker mismatch
- [x] T005 [B] envelope baseline: no non-conforming tool; 2a TEST-ONLY
- [x] T006a [A] #2b SCOPE CHANGED; #3 STILL REAL (4 open impls, 28 fake-RESULT_JSON files)
- [x] T006b [B] #8 STILL REAL (leases widened); #9 STILL REAL (#373 bound no handlers)
- [x] T006c [C] #5 SCOPE CHANGED (`_dispatch` in filing/client.py); #6 STILL REAL

## Prerequisite live-test tasks (from T004; each lands before its owner's implementation)

- [x] P-A1 (#469) [A, owner 1a, fast-path eligible] test_issue92: fail (not skip) under `FLEXLIBS_REQUIRE_LIVE=1` when `FLEXTOOLSMCP_E2E_SCRATCH_PROJECT` is unset; fix the "never unattended" text to match Principle II
- [x] P-A2 (#474) [A, owner 1a] live validate_only zero-mutation test on Target (model: test_issue92:87)
- [ ] P-A3 [A, owner 1b] live blocked-write test (unguarded write rejected; value unchanged on reopen)
- [ ] P-A4 [A, owner 3, wave 3] live scan-run test via `run_scan_module` / `flextools_grammar_health`; doubles as a #3 golden
- [ ] P-C1 [C, owner 5] live filing write test (tempdir sandbox or Target; re-query + reopen); fix the cp4 docstring

## Grill queue (main session WITH the user; D0 step 2)

Order: 1a -> 4 -> 2a -> 7 -> 1b -> 5 -> (wave 3+: 8, 6, 3, 9, 2b). The
agenda items are in CAMPAIGN.md under "Per-candidate scope", lines marked
**G:**.

## Wave 1

- [ ] T010 [A] 1a preflight-parity (grilled 2026-12-02; dispatched cycle 4).
      Merge route for 1a (user, cycle 4): commit direct to `main` and push,
      one commit per ticket with `closes #N`. No worktree or PR; this
      overrides the CAMPAIGN.md lane worktree/PR convention for 1a only.
      Run fully sequentially (shared checkout, one live LCM).
      Gate labels pre-assigned: Gate 13 nested_unit_of_work, Gate 14
      hvo_literal_write_risk, Gate 15 raw_addcustomfield_write_risk, Gate 16
      getall_unsafe_idiom. #473 edits the existing "Gates 6+7" block in place.
  - [x] T010.1 #469 P-A1: test_issue92 fails, not skips, under FLEXLIBS_REQUIRE_LIVE=1
  - [x] T010.2 #470 parity test at the `flextools_run_module` seam + Gate 13 nested_unit_of_work (tracer)
  - [x] T010.3 #471 Gates 14/15 hvo_literal + raw_addcustomfield
  - [x] T010.4 #472 Gate 16 getall advisory
  - [x] T010.5 #473 undiscovered_entity read-only outcome, no session mutation
  - [x] T010.6 #474 P-A2: live validate_only zero-mutation test (867e8b1; own test passes on Target)
  - [x] T010.6b follow-up (cycle 5): the two pre-existing test_issue92 write
        tests seed their own TEST_ entry via a shared GUID-tracked fixture
        (they failed IndexError on entries[0]: Target has 0 entries). Refs #474.
        Landed 6ac1be0; live file 3 passed / 0 skipped; Target count 0 before/after.
  - [x] T010.7 lex-verification: mock 5731 passed / 3 skipped / 0 failed;
        live 3 passed / 0 skipped; #469 negative run errors, not skips. PASS.
  - [x] T010.8 lex-qc 88/100 P0=0; lex-domain PASS; main-session
        /code-review (reviews/cycle5-code-review.md): no blocker.
  - [ ] T010.9 lex-lead approval. Cycle 5 synthesis: CONDITIONAL. Final once
        T010.10 lands and verifies.
        Routed to 1b, not fixed in 1a: the duplicated Gate 14/15/16 severity
        rule and its drift (order, [:5] truncation, Gate 16 suggestion
        source), and the write-run order difference (VO Gate 14 hvo before
        Gate 15 acf; RM checks acf first). Per-gate parity holds: VO is
        exhaustive (status + fault_gates, no first-failure error_code) and
        RM short-circuits, so the order only matters once 1b shares the
        rule. Recorded as G: items in CAMPAIGN.md's 1b paragraph.
  - [ ] T010.10 close-out (cycle 6, off the write path: mock gate only).
        Fix the /code-review P1s that are not 1b's: E225 at
        execution.py:3072; CHANGELOG entries (1a VO gates 13-16 + the
        undiscovered_entity note; #475 word-list double-count fix);
        docs/TOOL-CONTRACT.md rows (nested_unit_of_work and
        hvo_literal_write_risk gain "(and the `validate_only` gate of the
        same name)"; the hvo row records the read-only VO warn);
        test_preflight_parity `_fresh_session` via monkeypatch plus the
        near-tautological :266 assertion; restore the lost "sticky
        auto-discovery is not re-qualified" reason in
        `_plan_read_only_auto_discovery`'s docstring. Refs #470-#473.
  - Deferred P2 (not blocking; owner in brackets): `_missing()` third copy
    into conftest and gate test stops importing e2e privates [1b, P-A3
    touches the same files]; `_Seeded.lookup_lines` should use
    `project.Object(guid)` [1b]; teardown asserts inside `finally` [1b];
    #474 assert `run_mode: live` [1b]; parity test hygiene (loose
    `tag in json.dumps`, double `get_api_index` patch, `Row` verdict Enum,
    bare-boolean `_run` args, define-before-use) [1b characterization];
    `TEST_TEST_seed_*` doubled prefix [1b]; correct #473's issue text
    (edit-in-place, not next Gate label) [main session, gh comment].
- [ ] T020 [B] 2a envelope-conformance (TEST-ONLY): isolated-index fixture or auto-refresh kill switch (E3) -> real-`call_tool` sweep over every tool (incl. T005's static rows and sandbox key-stripping) -> off-path gate
- [ ] T030 [C] 4 wordform-identity (grilled 2026-12-03; dispatched cycle 4, in
      parallel with T010). Off the write path under D7(a): mock suite + lex-qc,
      no live gate. Grill narrowed the routing: scope, store build/load keys,
      sandbox word-list input, stub backend. The record words.txt writer,
      classify, and the filing / real-worker sites stay as they are.
      Merge route (cycle 4; user-confirmed direct to `main`, same as 1a):
      developed in worktree
      `.claude/worktrees/arch-4-wordform-identity` (branch
      `arch/4-wordform-identity`) so it does not share the primary checkout
      with lane A. Each ticket is rebased onto `origin/main` and pushed
      fast-forward to `main` (`git push origin HEAD:main`), one commit per
      ticket with `closes #N`. No PR.
  - [x] T030.1 #475 shared same-wordform rule + sandbox word-list double-count fix (tool-seam red test)
  - [x] T030.2 #476 corpus store build/load dedupe by key; stored `word` unchanged (D2)
  - [x] T030.3 #477 scope + stub backend onto the shared rule; private helper deleted; no behaviour change
  - [x] T030.4 lex-verification (mock suite, PASS) and lex-qc (78/100, P0=0), in parallel.
        /code-review not run (lex-qc has no Bash); folded into the cycle 5
        main-session /code-review pass over 1a + 4.
  - [ ] T030.5 lex-lead approval: CONDITIONAL (cycle 4 synthesis). Cycle 5
        /code-review raised one item-4 P1 (the earlier P2, upgraded):
        `wordform_key` ("KEYS only") applied to non-wordform names in
        scope.py. Narrowed at cycle 5 synthesis: :210, :211 and :248 compare
        names (key use, but not wordforms) and :251 is the one display
        misuse. store.py's `_nfc` is the D2 stored-word form, deliberately
        separate; it stays. Final once T030.6 lands and verifies.
  - [ ] T030.6 close-out (cycle 6, mock gate; primary checkout, the item-4
        worktree is retired): a `name_key` in wordform.py for non-wordform
        name matching (same NFC + strip rule, documented as such), scope.py
        :210/:211/:248 onto it, :251 displays the name as FLEx returns it.
        Refs #477.
  - Deferred P2 (not blocking): `wordform_key` accepts `Any` so the 8
    `str(x or "")` call-site wrappers go; #475 test checks the record and
    words.txt; #476 seed test checks D2 (`word` stays `" abc"`). Owner:
    item 5 (parse-worker-seam touches the same call sites) or a fast-path
    ticket.

## Wave 2

- [ ] T040 [A] 1b preflight-module (design-it-twice; P-A3; 3 consumers incl. evals preflight_runner)
- [ ] T050 [B] 7 library-registry (version policy + refresh lock decided at grill)
- [ ] T060 [C] 5 parse-worker-seam (design-it-twice; P-C1 first)

## Wave 3

- [ ] T070 [A] 3 runner-module DESIGN ONLY (interface + 4-runner golden RESULT_JSON; P-A4)
- [ ] T080 [B] 8 recipe-catalogue (design-it-twice; execution.py facade preferred)
- [ ] T090 [C] 6 filing-orchestration (design-it-twice)

## Wave 4

- [ ] T100 [A] 3 runner-module implementation
- [ ] T110 [B] 9 tool-registry (registry table, one `startup()`)

## Wave 5

- [ ] T120 [A] 2b envelope-single (parse once / stamp once / feed text + structured output)

## Gate rule (D0)

No implementation task (T010+) is dispatched until two things hold:

1. Its item's row in the CAMPAIGN.md "Gate log" shows all three of:
   - grilled (`/grill-with-docs`, main session with the user)
   - design-it-twice, where required (1b, 5, 6, 8)
   - `ready-for-agent` ticket number(s) from `/to-spec` + `/to-tickets`
2. E1 and E2 are resolved.

P-A1 is the one exception. It is test scaffolding and qualifies for the fast
path.

## Done

- [x] T000 Campaign plan: lanes, leases, gates, per-item scope (cycle 1, lex-lead)
- [x] T000b Re-baseline plan after sync to cdf1c83; D0-D7 recorded; entry gate added (cycle 2, lex-lead)
- [x] T000c Wave 0 synthesis: scope, leases, Gate log, prerequisite tasks, grill order (cycle 3, lex-lead)
