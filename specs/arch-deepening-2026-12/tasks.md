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
- [x] P-A3 [A, owner 1b] live blocked-write test (unguarded write rejected; value unchanged on reopen) -- ticket #486, landed 3bc655b cycle 12 (T040.2); verified cycle 13 and live in every 1b gate since (4/0 on Target)
- [ ] P-A4 [A, owner 3, wave 3] live scan-run test via `run_scan_module` / `flextools_grammar_health`; doubles as a #3 golden
- [ ] P-C1 [C, owner 5] live filing write test (tempdir sandbox or Target; re-query + reopen); fix the cp4 docstring

## Grill queue (main session WITH the user; D0 step 2)

Order: 1a -> 4 -> 2a -> 7 -> 1b -> 5 -> (wave 3+: 8, 6, 3, 9, 2b). The
agenda items are in CAMPAIGN.md under "Per-candidate scope", lines marked
**G:**.

## Wave 1

- [x] T010 [A] 1a preflight-parity (grilled 2026-12-02; dispatched cycle 4;
      APPROVED cycle 7 synthesis).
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
        Correction (2026-12-07, cycle 12): Target is no longer empty. #486 found
        252 entries, populated outside the campaign between sessions. The
        fixture is relative (GUID-picked, before == after count), so it still
        holds; see CAMPAIGN.md "Live-test assumptions".
  - [x] T010.7 lex-verification: mock 5731 passed / 3 skipped / 0 failed;
        live 3 passed / 0 skipped; #469 negative run errors, not skips. PASS.
  - [x] T010.8 lex-qc 88/100 P0=0; lex-domain PASS; main-session
        /code-review (reviews/cycle5-code-review.md): no blocker.
  - [x] T010.9 lex-lead approval. Cycle 5 synthesis: CONDITIONAL. FINAL:
        APPROVED (cycle 6 reports, synthesized 2026-12-03). Gates: mock
        5731/3/0; live 3/0 on Target; lex-qc 88 P0=0; lex-domain PASS;
        /code-review P1s closed by T010.10.
        Routed to 1b, not fixed in 1a: the duplicated Gate 14/15/16 severity
        rule and its drift (order, [:5] truncation, Gate 16 suggestion
        source), and the write-run order difference (VO Gate 14 hvo before
        Gate 15 acf; RM checks acf first). Per-gate parity holds: VO is
        exhaustive (status + fault_gates, no first-failure error_code) and
        RM short-circuits, so the order only matters once 1b shares the
        rule. Recorded as G: items in CAMPAIGN.md's 1b paragraph.
  - [x] T010.10 close-out (cycle 6, off the write path: mock gate only).
        Landed e6b7fb1 (E225, parity-test `_fresh_session` via monkeypatch +
        tautology removed, TOOL-CONTRACT rows, CHANGELOG) and 9b2036e. Verified
        reviews/cycle6-lex-verification.md: PASS 6/6, mock 5731/3/0, parity 27
        passed alone and with -p no:randomly; execution.py diff empty under -w.
        Record correction: the programmer report claimed e6b7fb1 restored the
        sticky auto-discovery rationale; it carried only the E225 fix. The main
        session restored the docstring on the fast path in 9b2036e (Refs #473,
        docstring only, recovered from the comment 1fd3c0f dropped). 9b2036e
        postdates the cycle-6 verify; the cycle-7 full mock run on HEAD is its
        post-hoc confirmation.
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
    `TEST_TEST_seed_*` doubled prefix [1b]. (Cycle 12 split: the
    live-file items go to #486, the parity-hygiene items to #485; see
    T040.) Correct #473's issue text
    (edit-in-place, not next Gate label) [main session, gh comment].
- [x] T020 [B] 2a envelope-conformance (TEST-ONLY; grilled 2026-12-03;
      dispatched cycle 7; APPROVED cycle 11 synthesis 2026-12-07; #478 #479
      #480 #482 closed; deferred P2s in #483). E3 fix = session-scoped isolated-index fixture via
      the existing `FLEXTOOLSMCP_INDEX_DIR` override + fingerprint tripwire on
      `src/flextoolsmcp/index/`; no production change (kill switch stays with
      7). Route: direct to `main` from the primary checkout, one commit per
      ticket with `closes #N` (same as 1a/4). Off the write path: mock gate +
      lex-qc + /code-review, no live gate. Holds the test-infra lease
      (isolated-index fixture only; prefer keeping it in the new module).
  - [x] T020.1 #478 tracer: isolated index + tripwire + error-path sweep over every registered tool; unclassified tool fails (8d5a105)
  - [x] T020.2 #479 success path (cold-start-safe read tools) + structured output == text JSON + parse_sandbox re-emit cases (blk #478).
        Cycle 7: built, but the success check found a real non-conformance
        (`flextools_resolve_property` success payload has `_contract` but no
        `status`). T005's "no non-conforming tool" was a static-only claim and
        was wrong for this tool. Cycle 8: land #479 test-only, with that one
        case as strict xfail referencing a new bug ticket.
  - [x] T020.2b (#480, 2d78609; filed cycle 8) resolve_property: `status: "ok"` on all
        three success returns (kclsid short-circuit, not-found, found). The
        fix is local in api.py, not a `setdefault` in `build_response_with_context`.
        Its own commit removes the strict xfail, so XPASS is the
        red-to-green proof. This is a production change outside the original
        TEST-ONLY scope. It is admitted because it repairs a defect against
        the existing TOOL-CONTRACT.md:20 guarantee and changes no contract.
        Same gates as T020 (mock + lex-qc + /code-review); not the fast path.
  - Deferred P2 [2a follow-up, doc only; FILED as #483 section C]: TOOL-CONTRACT.md says success
    `status` is `"ok"`, but `flextools_start` returns `"session_initialized"`
    (pinned by test_issue318 / test_start_envelope) and `refresh_indexes`
    returns `"partial"` (USAGE.md:81). Document the deliberate non-"ok"
    success statuses; no behaviour change.
  - [x] T020.3 (cycle 8 ran; closed by T020.3b-3d): QC 88/100 APPROVE (P2 only); module alone 97/1/0,
        index guard clean, self-tests pass. NOT met: "0 failed x2 random
        order". pytest-randomly is NOT installed. The verifier used an ad-hoc
        ITEM-level shuffle: seed 1111 failed 5, seed 2222 failed 8, all in
        test_preflight_parity / test_canonical_intents / test_list_recipes.
        Not bisected. An item-level shuffle splits module-scoped fixtures, and
        pytest-randomly never interleaves modules, so the gate is restated below.
        /code-review: three P1s, all confirmed by lex-lead against the source:
        - P1-a: `home_tripwire` stats the real ~/.flextoolsmcp, so a live MCP
          server writing there blames this module.
        - P1-b: `_assert_reemit` checks only `after["error"]["code"]`. The
          extras error_response copies into the nested `error` are unchecked,
          a spec gap. The duplicate-key check cannot fail on json.dumps output.
        - P1-c: `assert_unchanged` hard-codes "src/flextoolsmcp/index/" but is
          reused by `home_tripwire` and `loaded_index`.
  - [x] T020.3b cycle 9 DONE (synthesized 2026-12-06).
        - G1 (reviews/cycle9-G1-lex-verification.md, 1742dad):
          - Verdict PRE-EXISTING-ONLY: no 2a leak, no BLOCKER.
          - Every module-level victim still fails without the sweep items and
            at 743581d: canonical_intents x1 and list_recipes x3. So do the
            item-level victims (preflight_parity x4).
          - Polluters: test_tool_poisoning_regression.py leaves the kernel
            api_index installed, which breaks canonical_intents. Local-recipe
            state from test_local_recipes.py breaks list_recipes. The
            preflight_parity polluter is not bisected.
          - Filed as needs-triage #481.
          - The "zero module-level failures" bar was not met, but the decision
            rule makes those failures non-blocking.
          - Observation: `server.sandbox.store` stays in sys.modules after the
            sweep. No test fails from it.
        - G2 (reviews/cycle9-G2-lex-programmer.md, 159e19b, refs #479,
          test-only):
          - P1-a: `redirect_home_constants` patches CONFIG_DIR, CONFIG_FILE,
            USER_DATA_DIR and BACKUP_ROOT by value. The tripwire is not
            narrowed and is now a backstop. logs/old logs/hf are pruned at the
            root.
          - P1-b: the nested-extra self-test was red first (DID NOT RAISE).
            The dup-key check is deleted.
          - P1-c: `assert_unchanged` takes a label.
          - Spec gap closed: `SUCCESS_CHECKED <= COLD_START_SAFE_TOOLS`.
          - Doc items done.
          - Counts: module 99 passed, 1 skipped (zero-param skip). Full
            non-flex suite 5830 passed, 4 skipped, 0 failed (default order).
          - Skipped: the `server.sandbox.store` teardown (moved to Deferred P2
            below).
        Plan as dispatched:
        Two groups, run
        in SEQUENCE, never in parallel: both use the real ~/.flextoolsmcp, and
        the bisect's full runs would trip P1-a in the programmer's runs.
        - G1 lex-verification, bisect, read-only:
          - Build a scratchpad shuffle plugin (not committed) with a MODULE
            shuffle, then a within-module shuffle, as pytest-randomly does.
          - It dumps the collected nodeid order to a file and can replay an
            order file.
          - At HEAD, run seeds 1111, 2222, 3333 and 4444.
          - For every failing seed, replay its order with the
            test_envelope_sweep.py items removed and the rest in the same
            relative order.
          - Run the same seeds at 743581d (pre-2a) in a worktree, with
            PYTHONPATH=<worktree>/src. Assert that `flextoolsmcp.__file__` is
            in the worktree, and check the index guard in both trees after.
          - Also replay the cycle-8 ITEM-level orders for seeds 1111 and 2222,
            with and without the sweep items, at HEAD. These are secondary.
          - DECISION RULE, fixed now, applied PER VICTIM TEST:
            - Primary evidence is the same-seed replay without the
              test_envelope_sweep.py items. 743581d only corroborates.
            - A victim that passes in the replay without 2a is a 2a leak and a
              BLOCKER, whatever 743581d shows. Name the leaked state for G2.
              Suspects: the `server.*` dual-import modules left in sys.modules,
              or env/HOME.
            - A victim that still fails without 2a is pre-existing. File ONE
              needs-triage issue naming the victims and the polluting order. It
              is not a T020 blocker.
            - Zero module-level failures at HEAD across all 4 seeds: the
              T020.3 shuffle gate is MET. The item-level failures are then an
              artifact of the shuffle mode, not a blocker. Apply the per-victim
              rule to them anyway, and file an issue only if they also
              reproduce at item level without 2a or at 743581d.
        - G2 lex-programmer (/tdd, test-only, tests/test_envelope_sweep.py, one
          commit, refs #479):
          - P1-c: pass a label into `assert_unchanged`.
          - P1-b: write the red self-test first, which must fail when a NESTED
            `error` extra is dropped. Then assert that every extra
            (`next_step`, `json_path`, reason, hint, ...) is present in BOTH
            the top level and `after["error"]`, at both re-emit sites. Delete
            the dup-key assertions, or relabel them honestly as a
            parser-sanity check.
          - P1-a, primary fix: redirect. Monkeypatch the module-level
            ~/.flextoolsmcp path constants, which the fixture docstring names
            as import-time bound, into the isolated home. The real home is then
            out of reach, so the tripwire becomes a backstop.
            - Narrowing the guarded set is allowed only if it excludes
              everything a running MCP server writes (config, recipes,
              backups, session state). The programmer must state that this
              holds.
            - Do not guard only the import-time paths: a live server writes
              those same files, so that would keep the flake.
            - Prune `hf`/`logs` during the walk.
          - Spec gap: assert `SUCCESS_CHECKED <= srv.COLD_START_SAFE_TOOLS`.
          - Docs: lazy-fingerprint note on the tripwire, run_module case
            labelled as an adapter check, symbol names replacing line numbers.
          - Fix the G1 leak if G1 blames 2a.
          - Leave `_load_server_module` to conftest, message chains, and the
            hashing runtime to 1b / a follow-up issue.
  - [x] T020.3c cycle 10 (ran 2026-12-06, one parallel group; gate not met, fixed in 3d):
        lex-verification re-gate plus a lex-qc delta review of 159e19b.
        - Re-gate: module-level shuffle at seeds 1111 and 2222; module alone
          (expect 99 passed, 1 skipped); index guard.
        - Pass bar: 0 failed, or only the #481 allowlist by exact nodeid, which
          MAY fail but need not. 159e19b changed the sweep's item count, so the
          seed orders differ from G1's.
        - Any failure NOT on the allowlist: replay the order without the sweep.
          - Passes there: a 2a leak and a BLOCKER.
          - Still fails: rerun once. A one-off in an async/process test, after
            the machine slept, is noise. Otherwise it is pre-existing: draft an
            issue.
        - A home_tripwire hit is now a BLOCKER, because the redirect should
          make it unreachable.
        - RESULT (synthesized 2026-12-06): GATE NOT MET.
          - QC 91/100 APPROVE, no P0 or P1.
          - Module alone 99/1. Seeds 1111 and 2222 failed only the #481
            allowlist.
          - Seed 1111 hit home_tripwire twice, the second time in a solo rerun:
            the real `update-check.json` was rewritten.
          - Cause: `update_check.refresh_cache` resolves `Path.home()` on load
            and again on save, and the home-redirect monkeypatch reverts
            between the two. The solo rerun found the real cache fresh, which
            proves the writer loaded from a redirected home: the sweep, or
            test_recipe_cli:117.
          - Decision: a suite-wide opt-out in conftest under a new issue, with
            no sweep-local fix. Reports:
            `reviews/cycle10-T020.3c-{lex-verification,lex-qc}.md`.
  - [x] T020.3d cycle 11 (ran 2026-12-06; synthesized 2026-12-07; GATE MET):
        - RESULT:
          - Programmer: filed #482. fa1a90f (closes #482): conftest sets
            `FLEXTOOLSMCP_NO_UPDATE_CHECK=1` via setdefault, before the
            LOG_DIR early return. test_update_check's autouse fixture calls
            delenv. The sweep adds a regression test that `opted_out()` is
            True under `isolated_home`. d721275 (refs #479): site 1 checks
            the nested `next_step`.
            - `git diff --stat 15f72fe d721275` touches only
              tests/conftest.py, tests/test_envelope_sweep.py and
              tests/test_update_check.py. src/ is untouched.
            - Attribution is undecidable statically: the thread started in
              the sweep or in one of about 151 earlier items.
              test_recipe_cli is excluded. The fix covers both cases.
          - QC: 93/100 APPROVE, no P0 or P1. Its two P2s are in #483
            (sections A and B).
          - Verification: lex-verification's report FILE WAS NEVER WRITTEN.
            lex-lead read the raw scratchpad logs, which are session-local,
            so the exact lines are recorded here.
            - The three runs were chained one after another (c11chain.sh):
              - replay of the c10-s1111 order: diffed, it is identical to
                that order plus exactly the one new sweep item;
                `4 failed, 5827 passed, 4 skipped, 120 deselected`
              - module shuffle seed 1111: the same counts
              - module shuffle seed 2222: the same counts
            - Each run failed only the 4 #481 allowlist nodeids:
              - list_recipes `TestListRecipesFilters::test_source_local_only`
              - list_recipes `TestListRecipesFilters::test_source_all`
              - list_recipes `TestListSkeletonsAlias::test_alias_shape_and_deprecation`
              - canonical_intents `TestCanonicalIntents::test_rows_are_flagged_and_ready_to_import`
            - No run had an `error` count, so there was no home_tripwire
              teardown ERROR.
            - The real `~/.flextoolsmcp/update-check.json` mtime was still
              2026-12-06 01:13:03 after every run. lex-lead re-checked it on
              2026-12-07.
            - Full suite in default order (main session): 5831 passed,
              4 skipped, 0 failed.
            - Index guard: empty, re-checked by lex-lead after all runs.
            - Covered, not run separately: "module alone" and
              "test_update_check alone". The programmer's three-file run
              (sweep + update_check + recipe_cli) gave 140 passed, 1 skipped,
              0 failed, and neither module failed in any full run.
              Non-blocking.
          - Lease note: fa1a90f edited tests/conftest.py, outside the 2a
            lease (isolated-index fixture only). It was admitted under #482
            as a suite-wide fix. T040 (1b) plans to move `_load_server_module`
            into conftest too (#483 A), so coordinate there.
        Plan as dispatched:
        - lex-programmer, first:
          - Open a NEW issue, "tests: suite-wide update-check opt-out".
            - Its body attributes the thread start from `c10-s1111.order`.
            - It notes the double resolution as context only; `src` is not
              touched.
          - Commit with closes #N: conftest sets `FLEXTOOLSMCP_NO_UPDATE_CHECK=1`
            at session start, and test_update_check's autouse fixture calls
            `delenv`.
          - Separate commit, refs #479: site 1 checks nested `next_step`.
        - Then lex-verification and lex-qc, in parallel:
          - Verification: seeds 1111 then 2222, one at a time; the dumped
            c10-s1111 order replayed; module alone; test_update_check alone;
            the index guard.
          - QC: a delta review.
        - Pass bar: unchanged. A home_tripwire hit is still a BLOCKER.
  - [x] T020.4 lex-lead approval: APPROVED 2026-12-07 (cycle 11 synthesis).
        - Gates:
          - mock: module-level shuffle seeds 1111 and 2222 plus the c10
            replay. Only the #481 allowlist failed, and there was no tripwire
            hit.
          - index guard: clean.
          - lex-qc: cycle 8 88/100, cycle 10 91/100, cycle 11 93/100, all
            APPROVE.
          - /code-review: ran on the cycle 8 diff. Its three P1s were fixed
            in 159e19b and confirmed by the cycle 10 lex-qc delta. Later
            deltas (159e19b, fa1a90f, d721275) were reviewed by lex-qc only;
            no full /code-review was run on the final diff. Accepted because
            every change after cycle 8 is test-only and small.
          - live gate: none (off the write path).
        - Follow-up issue: #483.
  - Deferred P2 (FILED as #483 at approval; #483 also carries the cycle 11
    QC P2s and the doc-only item above): `_load_server_module`
    third copy -> conftest [1b]; handler `__globals__` message chains; ~460 MB
    sha256 per run; per-tool exclusion rationale for start/start_module/
    try_word; tripwire culprit attribution; `assert_success_envelope` extract;
    error sweep checks only invalid_input; `server.sandbox.store` left in
    sys.modules after the sweep (G1 observation, G2 skipped the teardown as
    non-trivial; harmless today). Cycle 10 QC P2s added: the redirect
    patches only modules already loaded (a late dual-spelling import binds
    the real path); `redirect_home_constants` walk not hardened with
    `except Exception`.
  - OPEN USER QUESTION (non-blocking): add pytest-randomly to the dev
    requirements? Plans in cycles 7 and 8 assumed it. Until then the
    random-order gate uses the scratchpad module-shuffle plugin.
- [x] T030 [C] 4 wordform-identity (grilled 2026-12-03; dispatched cycle 4, in
      parallel with T010; APPROVED cycle 7 synthesis). Off the write path under D7(a): mock suite + lex-qc,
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
  - [x] T030.5 lex-lead approval: CONDITIONAL (cycle 4 synthesis); FINAL:
        APPROVED (cycle 6 reports, synthesized 2026-12-03). Cycle 5
        /code-review raised one item-4 P1 (the earlier P2, upgraded):
        `wordform_key` ("KEYS only") applied to non-wordform names in
        scope.py. Narrowed at cycle 5 synthesis: :210, :211 and :248 compare
        names (key use, but not wordforms) and :251 is the one display
        misuse. store.py's `_nfc` is the D2 stored-word form, deliberately
        separate; it stays. Final once T030.6 lands and verifies.
  - [x] T030.6 close-out (cycle 6, mock gate; primary checkout, the item-4
        worktree is retired). Landed dc62ea7; verified PASS (name_key at 3
        comparisons, :251 raw, store.py unchanged, worktree and branch gone): a `name_key` in wordform.py for non-wordform
        name matching (same NFC + strip rule, documented as such), scope.py
        :210/:211/:248 onto it, :251 displays the name as FLEx returns it.
        Refs #477.
  - Deferred P2 (not blocking): `wordform_key` accepts `Any` so the 8
    `str(x or "")` call-site wrappers go; #475 test checks the record and
    words.txt; #476 seed test checks D2 (`word` stays `" abc"`). Owner:
    item 5 (parse-worker-seam touches the same call sites) or a fast-path
    ticket.

## Wave 2

- [x] T040 [A] 1b preflight-module -- APPROVED 2026-12-09 (cycle 25
      synthesis; specs/arch-deepening-2026-12/AS-BUILT-1b.md; spec #484 and
      tickets #485-#492 all closed; deferred P2s in #497). (grilled 2026-12-07; design-it-twice
      2026-12-07 = hybrid, ADR-0001; spec #484; tickets #485-#491; D0 MET
      2026-12-07; dispatched cycle 12). Write path: full crew cycle and the
      live gate (`FLEXLIBS_REQUIRE_LIVE=1`, Target) apply to #488.
      Route (as 1a and 4): one commit per ticket straight to `main` with
      `closes #N`, pushed. Never force-push.
      Worktree plan (cycle 12): #486 works in the primary checkout (it needs
      the untracked `.env` and holds Target for the live run). #485 works in
      `.claude/worktrees/arch-1b-1-pin-preflight` (branch
      `arch/1b-1-pin-preflight`), mock only, never `requires_flex`; it
      rebases onto `origin/main` and pushes `HEAD:main`. Reason: both edit
      `tests/conftest.py`, so a shared checkout would let one agent stage
      the other's hunk, and #485's 20-minute suite would collect #486's
      half-written files. Conftest hunks are kept apart: #486 inserts after
      `require_live_clr`; #485 appends at end of file.
      P2 split (cycle 12; recorded on #485 and #486): the deferred 1a test
      P2s under T010 are split by file. The live-file P2s go to #486, the rest
      stay with #485.
  - [x] T040.1 #485 1b/1 characterization (test-only; worktree). Owns
        `tests/test_preflight_parity.py`, new golden/characterization test
        files, `_load_server_module` into conftest (+ test_envelope_sweep,
        test_issue243_*, test_issue89_* callers), the parity-hygiene P2s
        (loose `tag in json.dumps`, double `get_api_index` patch, `Row`
        verdict Enum, bare-boolean `_run` args, define-before-use), the
        timing baseline in `evidence/`, and a D1 fixture (#488 updates it).
        LANDED 1df777a (closes #485), cycle 12; verification pending (T040.3).
        Report: reviews/cycle12-485-lex-programmer.md. Every Table A gate
        has a row in both modes; 26 byte-for-byte goldens (no normalised
        fields); 3 isolated intended-change tests (#487 VO order, #488 D1
        narrow recheck, #489 VO false failure); D1 fixture built; timing
        baseline about 32-34 ms median under load. Every new pin was shown red
        when its expectation was altered. Full suite NOT run by the
        programmer. Trailer reads "Claude Sonnet 5.5" (the subagent's actual
        model); accepted as is, no force-push. Note: .venv has no editable
        install (`import flextoolsmcp` works only under pytest's conftest
        path).
  - [x] T040.2 #486 1b/2 P-A3 live blocked-write on Target (primary
        checkout). Owns `tests/test_issue92_write_path_e2e.py`,
        `tests/test_issue92_write_path_gate.py`, and the live-file P2s:
        `_missing()` into conftest (gate test stops importing e2e privates;
        cp4/cp5 copies left alone, lane C), `_Seeded.lookup_lines` via
        `project.Object(guid)`, teardown asserts out of `finally`, #474
        asserts `run_mode: live`, `TEST_TEST_seed_*` doubled prefix.
        LANDED 3bc655b (closes #486), cycle 12; verification pending (T040.3).
        Report: reviews/cycle12-486-lex-programmer.md. Gate 4
        `unprotected_writes` rejects an unguarded `Senses.SetGloss` on a write
        run; the gloss is unchanged on reopen; a guarded control write
        persists. Live file 4 passed / 0 skipped. Deviations for QC:
        `project.Object(guid)` needs an `ILexEntry`/`ILexSense` cast;
        `run_mode` is not a response field, so #474 asserts
        `status == "validated"` + `project_lock.probed`. Incident: contention
        from other sessions (`held_by_other`) refused one cleanup, leaving
        TEST_seed_d032f430; the programmer deleted it with a guarded
        prefix-only script (Target back to 252). Teardown cannot retry a
        failed cleanup.
  - [x] T040.3 cycle 13: PASS (verification) / CONDITIONAL (QC 84/100, no
        P0). #492 must land before #488's live gate.
        Verification (reviews/cycle13-lex-verification.md): live file 4
        passed / 0 skipped on Target; Target 252 -> 252 entries, zero `TEST_`
        headwords before and after; mock 5929 passed / 0 failed (baseline
        5831, +98 from #485); goldens + parity 123 passed x2; tests/golden and
        src/flextoolsmcp/index clean. The timing re-measure on an idle
        machine was NOT done (CPU 73-90% during the run); the ratios under
        load were 1.2-1.5x, within the 2x/3x limits, and the baseline file
        is unchanged. Not blocking. The verifier left a background process
        running after it reported; the main session must make sure it is
        gone before any live dispatch.
        QC (reviews/cycle13-lex-qc.md) P1: the e2e count check (e2e:179)
        and the single cleanup attempt (e2e:158-167) break CAMPAIGN.md
        "Live-test assumptions" (the count is informational; contention
        means retry). Decision: a separate ticket, #492 (1b/2b, test-only,
        e2e file only, primary checkout, live run on Target). It replaces
        the count check with GUID/uuid-absence checks, retries cleanup on
        contention, and adds a session-start sweep of `TEST_seed_` entries
        that is guarded by age (DateCreated more than about 30 minutes old,
        so it cannot delete a concurrent run's seed). The cleanup retry
        moved up from P2 to this P1, because the campaign rule requires it.
        It is not folded into #487 (mock-only worktree src change) or #488
        (write-path src change).
        QC P2s: the multi-gate `passed` pin and the goldens import from
        `preflight_pin_support` go to #487 (comment on #487). The
        regeneration false green and the 2N golden runs go to #491 (comment
        on #491). The #474 stand-in assertion
        (`status == "validated"` + `project_lock.probed`) is accepted as is.
  - [x] T040.3b #492 1b/2b live fixture hardening on a shared Target
        (test-only; e2e file plus a new sibling mock file
        `tests/test_issue92_fixture_helpers.py`, because the e2e module is
        `requires_flex` throughout; primary checkout; live on Target; blocks
        #488's live gate). Dispatched cycle 14. LANDED 9d2a031 (cycle 14;
        reviews/cycle14-492-lex-programmer.md): live 4 passed / 0 skipped on
        Target, 252 -> 252 entries, 0 `TEST_` headwords before and after,
        sweep found nothing eligible; mock 19 passed. Cycle 15 = lex-qc static
        review of 9d2a031 (runs while #487 is still in flight). Cycle 16's
        live e2e run (after #487 lands) re-verifies this fixture and also
        covers P-A2 (the live validate_only test), which #487 needs, since
        #487 itself is mock-only.
        Cycle 15 QC: PASS 88/100, no P0/P1 (reviews/cycle15-492-lex-qc.md).
        Age guard sound on one machine (LCM stamps DateCreated local).
  - [x] T040.3c #492 QC P2 follow-up (refs #492; test-only; same two files;
        primary checkout; live on Target). Dispatched cycle 16 while #487 is
        still in flight (no file overlap: #487's diff does not touch
        tests/test_issue92_*). Scope: P2-1 sweep age 240 min + skip age < 0;
        P2-2 seed write under contention retry, GUID asserts inside the try;
        P2-3 mock tests of the generated delete/scan code; P2-4 retry the
        `before` read; drop the redundant `deleted TEST_ entry` message
        assert. P2-5 (scan cost) deferred. Report:
        reviews/cycle16-492b-lex-programmer.md. Re-verified by cycle 17's
        live e2e run on Target.
        LANDED 062f315 (refs #492; rebased onto 747ad35): mock 22 passed,
        5 mutations each caught; live 4 passed / 0 skipped on Target (235 s),
        252 -> 252 entries, 0 `TEST_` before and after. Marker-delete
        fallback path is untested (needs an unparsable seed); accepted.
  - [x] T040.4 #487 1b/3 shared module + VO (blk #485; unblocked). Dispatched
        cycle 14 in worktree `.claude/worktrees/arch-1b-3-preflight-module`
        (branch `arch/1b-3-preflight-module`), mock only. Also carries the
        two QC P2s from cycle 13.
        Still in flight at cycle 15 (full-suite chunks under 4 minutes after
        one stall); it pushes to main itself and writes
        reviews/cycle14-487-lex-programmer.md. Cycle 17 = verification + QC
        of #487 (full mock suite, live e2e on Target incl. P-A2 and the
        T040.3c fixture, residue check).
        LANDED 747ad35 (closes #487; worktree removed; report
        reviews/cycle14-487-lex-programmer.md): pre-rebase non-flex total
        6008 passed / 0 failed in parts; post-rebase targeted reruns only.
        checks[] order now follows gate order; hvo/acf read-only notes lost
        the [:5] cap; getall note wording changed. Deferred to #488: per-
        outcome render, request.auto_fix, per_operation_uow unused.
        Cycle 17 (dispatched): lex-verification (full suite on rebased HEAD,
        goldens x2, live e2e + residue, timing) + lex-qc (static) in parallel.
        Cycle 17 VERIFIED: PASS (reviews/cycle17-487-lex-verification.md):
        live 4/0 on Target, 252 -> 252, 0 `TEST_`; mock 6013 passed /
        1 skipped / 1 failed (test_find_examples_success_envelope, which is
        environmental: it fails alone and at 747ad35~1, and since 425959a
        nothing in src except 747ad35 changed, and neither the test nor
        conftest changed); goldens+parity+module 197 x2; timing 1.31x / 0.98x
        / 1.10x. QC PASS 88/100, no P0/P1 (reviews/cycle17-487-lex-qc.md).
        P2 routing: P2-1 stateless port, P2-2 hvo/acf wording, P2-6 ADR
        phasing -> #488; P2-4 changes-nothing test -> #489; P2-3, P2-5 ->
        #491.
  - [x] T040.5 #488 1b/4 RM on module + auto-fix loop (WRITE PATH; blk #487; live gate #486; #492 first)
        Dispatched cycle 18 (primary checkout; after the find_examples
        diagnosis). Carries #487 QC P2-1/2/6. Commit `refs #488`; close after
        cycle 19 lex-verification (criterion requires its evidence).
        Suite bar: no new failures over 6013 passed + 1 known failure.
        LANDED 3d74da3 (refs #488; report reviews/cycle18-488-lex-programmer.md,
        commit 4aba524). Programmer: live e2e 4/0 on Target, 252 -> 252, 0
        `TEST_`; mock 6013 / 1 skip / 1 known failure, BUT two issue313 fixes
        and 3 tests came after that run and the chunks ran 3 lanes at 4-7 min,
        so cycle 19 re-runs the full suite fresh on HEAD. 29 test files were
        retargeted from execution_mod to the preflight modules; only the new
        autofix tests had red demos, so cycle 19 mutation-spot-checks 5 of the
        retargeted files. Deviations for QC: typo fix also fires when the
        first reject is unknown_method; cert/cud_info/is_mutating_script come
        from the patched code after a read-only fix; session.summary() on
        every reject; issue313 expectation changed; issue80/82 source scans
        rewritten as behavioural tests. Trailer "Claude Sonnet 5.5" accepted
        (#485 precedent; no force-push). Cycle 19 = lex-verification + lex-qc
        (with #490). Close #488 after verification PASS.
        Cycle 19: verification PASS (reviews/cycle19-488-lex-verification.md):
        live 4/0 on Target, 252 -> 252, 0 `TEST_`; mock 6062 passed / 4
        skipped / 0 failed over 346/346 files in 16 chunks; goldens+parity+
        module+autofix 230 x2; evals 45/3 skip; timing 0.68x-0.85x; all 5
        retargeted files red under a production mutation. QC CONDITIONAL
        86/100, no P0/P1 (reviews/cycle19-488-490-lex-qc.md); the condition
        is process (G1): no `evidence/live-488.md` with run_mode, command and
        pre/post field values. `tests/live_status.json` is a flexlibs
        convention, absent here: recorded N/A. Decision: cycle 20's live run
        (needed for #489 anyway) writes evidence/live-488.md, then #488 and
        #489 close together. P2 routing: P2-3 (typo on unknown_method scope
        change) = comment on #488 at close; P2-4, P2-5 -> #489; P2-1, 2, 6,
        7, 8, 9 + corpus for the 4 new gates -> #491.
        Cycle 20: evidence/live-488.md written (live 4/0 on Target, run_mode
        live; reviews/cycle20-488-489-lex-verification.md). QC condition G1
        met. #488 CLOSED.
  - [x] T040.6 #489 1b/5 VO would-auto-fix (blk #488). Dispatched cycle 19
        in worktree `.claude/worktrees/arch-1b-5-vo-autofix` (branch
        `arch/1b-5-vo-autofix`), mock only, never `requires_flex`. Carries
        #487 QC P2-4. COMMITS LOCALLY ONLY; does not push until cycle 19 is
        synthesized (a #488 QC P0/P1 in autofix.py would collide). Its live
        criterion (P-A2 validate_only test) is run by the next verification in
        the primary checkout.
        Cycle 19: committed locally 8e21f36 (reviews/cycle19-489-lex-
        programmer.md): VO request uses auto_fix=True; would-fix note on the
        trigger gate's passed entry; new tests/test_preflight_vo_autofix.py
        (21 tests, 2 red demos); mock 6037 passed / 3 skip / 1 known failure.
        Real-index casting prediction untested (PinIndex only). Cycle 20:
        reword to `refs #489`, fold QC P2-4/P2-5 comments, rebase, push; then
        live verification (P-A2 + real-index VO-vs-RM probe, evidence file)
        and lex-qc in parallel with #491 in a worktree.
        Cycle 20: LANDED dccf0ff (refs #489; report a422810,
        reviews/cycle20-489-finalize-lex-programmer.md). Verification PASS
        (reviews/cycle20-488-489-lex-verification.md, evidence/live-489.md):
        live 4/0 on Target, 0 `TEST_` before and after (entry count 0
        before and after, versus 252 in cycle 19; Target is shared and the
        count is informational); the real-index probe shows the validate_only
        note names the same casting and typo fix the real run applies; mock
        6082 passed / 4 skipped / 1 known failure (find_examples, #491);
        goldens x2 251. QC PASS 90/100, no P0/P1
        (reviews/cycle20-489-lex-qc.md). #489 CLOSED. QC P2s all go to #491's
        cycle 21 commit: P2-1 (types.py:238-247 "would auto-fix" note on a
        `passed: False` entry: test it or skip the note), P2-2 (note merge
        and casting+typo tests), P2-3 (write-run test compares the real run's
        error_code with VO's failing gate), P2-4 (one line in
        docs/TOOL-CONTRACT.md and USAGE.md).
  - [x] T040.7 #490 1b/6 evals runner on module (blk #487; NOT parallel with
        #487, because it calls preflight(), which #487 creates)
        Dispatched cycle 18 in worktree `.claude/worktrees/arch-1b-6-evals`
        (mock only, `tests/evals/` only; stop and report if src is needed;
        rebase onto origin/main before pushing).
        LANDED 0177167 (closes #490, CLOSED; report
        reviews/cycle18-490-lex-programmer.md): tests/evals only, no corpus
        change; evals 45 passed / 3 skipped. Gate name -> error code map lives
        in the runner (QC checks it is not a second chain). No corpus entries
        for the 4 new gates: P2 candidate for #491. QC'd in cycle 19.
  - [x] T040.8 #491 1b/7 contract + cleanup (blk #488 #489 #490). CLOSED
        2026-12-09T18:13Z (cycle 25, carve-out close comment). Scope adds
        the find_examples fixture fix (cycle 18 diagnosis,
        reviews/cycle18-find-examples-lex-verification.md: test-isolation bug,
        the test never loads the API index, so it fails whenever a chunk
        boundary drops its predecessor; fix = load the index in a fixture that
        restores the previous value, as tests/test_catalog_list_envelope.py
        does). Needed because #491's criterion is "full non-flex suite
        passes". This is not the #481 triage (pending with the user).
        Cycle 20: committed LOCALLY 870372b in worktree
        `.claude/worktrees/arch-1b-7-contract-cleanup` (branch
        `arch/1b-7-contract-cleanup`, base a422810; refs #491; not pushed;
        reviews/cycle20-491-lex-programmer.md). Mock 6092 passed / 4 skipped /
        0 failed; find_examples passes alone; goldens and parity x2. Items
        A-E done, BUT criterion 2 is only partly met: host reads are patched
        at their owners (validators, ports), not injected as a StaticHost;
        18 tests still force detector verdicts via `patch_preflight` (one on
        execution.py, the exclusive-access re-certify); `config_get` is still
        patched on execution_mod.
        Cycle 20 synthesis decision: NOT deferred. The #491 body, ADR-0001
        line 41 and spec #484 story 37 / line 159 make the move onto fakes
        passed through the request and HostProbe the ticket's core; a
        follow-up ticket would amend an ADR the user accepted. Cycle 21 =
        the same programmer worktree finishes criterion 2 inside the ADR
        (stop and report on any ADR conflict), folds the #489 QC P2-1..4,
        rebases onto origin/main and pushes `refs #491` (#491 stays open).
        Cycle 22 = lex-verification (live P-A3 + validate_only on Target,
        criterion 4; chunked suite; goldens x2) + lex-qc in parallel; close
        #491 on PASS. Then T040.9.
        Cycle 21: PUSHED 75aee93 + 2d3fc4f (refs #491; #491 open;
        reviews/cycle21-491-lex-programmer.md). Criterion 2 met within
        ADR-0001 (no ADR conflict): one host seam `execution._host_factory`
        (StaticHost via `install_host`), 18 forced-verdict sites -> real code
        over PinIndex or direct `preflight()` with fakes on owning modules,
        `patch_preflight` deleted, `config_get` no longer patched; exclusive-
        access check reuses `report.cert` (no second certify; WRITE PATH).
        Mock 6100 / 4 skip / 0 fail (348 files, 28 chunks); goldens x2;
        evals 49. #489 QC P2-1..4 folded. Pre-existing casting+typo no-fix
        left unchanged (VO == RM). Cycle 22 = lex-verification (live,
        evidence/live-491.md, incl. exclusive-access probe) + lex-qc
        (criterion-2 ruling per "still patched" item) + T040.9 static crew
        in parallel on the clean worktree at 2d3fc4f.
        Cycle 22 SYNTHESIZED: verification PASS (live 4/0 Target; mock
        6100/4 skip/0 fail, 348 files; goldens 232 x2; exclusive-access probe
        identical to dccf0ff, refusal branch not exercised live: FLEx did not
        hold Target; evidence/live-491.md). QC CONDITIONAL 82/100, P1-1: the
        exclusive-access snapshot reads `_read_active_writing_systems` and
        `_peer_schema_guard_available` (test_exclusive_access_gate.py:427-428)
        are patched on execution_mod. Ruling: CARVE-OUT, not a seam. #484
        "Out of Scope" (l.211) puts "the exclusive-access gate" after
        preflight, so these reads are write-ladder plumbing, the same class
        QC gave project_discovery/project_access. Recorded in a test comment,
        the #491 close comment and the 1b AS-BUILT; ADR-0001 NOT edited.
        #491 stays open until the cycle 24 QC delta accepts the carve-out.
  - [x] T040.9 1b review: lex-qc + /code-review, lex-domain, lex-author;
        lex-synthesis; lex-lead approval. DONE 2026-12-09: the lex-synthesis
        step was met by lex-programmer standing in (cycle 24 decision:
        lex-synthesis has no Write/Bash/gh); lex-lead approval in cycle 25.
        Cycle 22 static crew: author 8.5/10 APPROVED (7 P2); domain
        CONDITIONAL (P1: auto-fix note does not say write runs are rejected);
        /code-review Standards 3 P1 (dead `_record_inline_discovery` copy +
        false "no aliases" comments; no CHANGELOG for 1b; `stateless=` not
        passed at execution.py:2261) + 12 P2; Spec 35 MET / 1 NOT MET (P1:
        `Gate N:` labels deleted; refs in validators.py, e2e, evals runner,
        docs/workflow-detail.md dangle) + 6 P2.
        Cycle 23 = lex-programmer in worktree arch-1b-7-contract-cleanup:
        the 5 P1 fixes + carve-out comment + cheap same-line P2s (QC P2-2,
        QC P2-5, domain P2-5/author P2-6); push refs #491.
        Cycle 24 = lex-verification (live, Target) + lex-qc delta +
        lex-synthesis (AS-BUILT + one needs-triage follow-up issue for the
        deferred P2s) in parallel; then close #491 and the 1b approval.
        Cycle 23 SYNTHESIZED: PUSHED 8651794 (refs #491; 16 files;
        reviews/cycle23-1b-p1-lex-programmer.md). All 5 P1s + carve-out
        comment + QC P2-2/P2-5 + domain P2-5 done. Mock 6053 passed / 0
        failed in 8 chunks + evals 49/3 skip; goldens auto_fix_casting/typo
        regenerated (note wording only); red-demo for `stateless=` shown.
        Live gate NOT run (execution.py touched -> required in cycle 24).
        Cycle 24 = group 1 parallel: lex-verification (primary checkout at
        8651794, live Target, pre+post TEST_ count, chunks < 4 min, suite
        bar now 0 failures, goldens x2; evidence/live-1b-p1.md) + lex-qc
        delta (closed P1 checklist + carve-out accept/reject + score);
        group 2: lex-synthesis (AS-BUILT-1b.md + one needs-triage follow-up
        issue for the deferred P2s). Then close #491 and the 1b approval.
        Cycle 24 SYNTHESIZED: verification PASS
        (reviews/cycle24-1b-lex-verification.md, evidence/live-1b-p1.md):
        live 4/0 on Target, 0 `TEST_` before and after (count 252 -> 0,
        external, informational); mock 6053 / 1 skip / 0 fail, 348 files, 12
        chunks; evals 49/3 skip; goldens 354 x2 clean; integrity OK; both
        notes carry the write-run wording. QC delta PASS 93/100, no P0/P1, all
        5 P1s MET, carve-out ACCEPTED (reviews/cycle24-1b-lex-qc.md); new
        P2-a (test_rejection_payloads.py:143 docstring), P2-b (execution.py
        1683-1688 dangling comment), P2-c (scope note, harmless); residual:
        ADR-0001 does not record the carve-out seam -> follow-up issue.
        lex-synthesis produced NOTHING: it has no Write/Bash/gh (tool class
        of lex-qc/lex-domain). Its truncated "verification report
        inconsistency" note is lost; cycle 25 re-checks it.
        Cycle 25 = lex-programmer (primary checkout, docs + gh only, no src,
        no live gate): AS-BUILT-1b.md, one needs-triage follow-up issue,
        close #491 with the carve-out comment, push `refs #491`. Then mark
        T040.8/T040.9/T040 done and hand off at the 1b approval.
        Cycle 25 SYNTHESIZED: cc45b27 (AS-BUILT-1b.md on origin/main);
        follow-up #497 OPEN needs-triage (30 kept, 20 dropped as fixed; the
        487-QC "ADR phasing" P2 was already done in #488 per cycle 19 QC);
        #491 CLOSED; #484 closed by lex-lead. Report cross-check: no HEAD
        or count mismatch. Target 252 -> 0 ATTRIBUTED to the gramtrans
        baseline restore at 11:43:39 (inside the cycle 24 window); the 4/0
        verdict stands (GUID read-back after reopen can only fail on a
        restore); the cycle 24 post-run TEST_ reading is confounded, and the
        cleanup invariant rests on cycles 14-22 (fixtures unchanged since
        062f315). Recorded in AS-BUILT-1b and CAMPAIGN.md Live-test
        assumptions.

- [ ] T050 [B] 7 library-registry (grilled 2026-12-03; decisions in CAMPAIGN.md
      "7 library-registry"). BLOCKED on the user's `/to-spec` then
      `/to-tickets`; no tickets, so no dispatch (D0).
- [ ] T060 [C] 5 parse-worker-seam (design-it-twice; P-C1 first)

## Follow-ups (user-approved triage 2026-12-09; ready-for-agent)

Campaign-filed issues the user triaged. Off the write path (test / docs
only): gates are the mock suite + lex-qc (+ `/code-review` for code), then
lex-lead approval. No live gate unless a change reaches src write code.
D0 (grill / design-it-twice / Gate-log row) does NOT apply to T200-T202:
they are user-triaged ready-for-agent follow-ups of already-gated items
(precedent: #482 and #492 were dispatched without their own grill).

- [ ] T200 #496 docs(contract): document the two non-ok success statuses in
      docs/TOOL-CONTRACT.md (split from #483). Docs-only, one file: fast-path
      eligible (main session may just edit, commit, push `closes #496`).
- [ ] T201 #481 mock suite order-dependence (canonical_intents,
      list_recipes; preflight_parity). Test-only. The preflight_parity
      discovery-state case is split to #494 (needs-triage, polluter not
      bisected): do not fold #494 in; if #481's fix touches the same state,
      note it on #494. The pytest-randomly CI decision is #495
      (ready-for-human): do not add the dependency.
- [ ] T202 #483 tests(envelope): deferred P2s from 2a envelope-conformance
      and the #482 opt-out (minus the TOOL-CONTRACT docs item, now #496).
      Test-only.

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
