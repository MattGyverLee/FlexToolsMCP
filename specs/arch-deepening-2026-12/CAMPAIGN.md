# CAMPAIGN -- architecture deepening (2026-12)

Nine deepening candidates from one architecture review (2 Dec 2026). A copy of
the source review (candidate cards, before/after diagrams) is kept beside this
file as `architecture-review-20261202.html`. Everything load-bearing from it
is restated below, and where the two disagree this file wins: cycles 1-3
corrected some of the review's claims.

Status: **WAVE 0 DONE AND SYNTHESIZED (cycle 3). Waiting on the grill.** No
implementation has started. D0-D7 are decided (see "Decisions"). Every
candidate is re-baselined against `cdf1c83`. Nothing in the 92-commit delta
fixed any candidate, and none retires. Next: the user's `/grill-with-docs`
session, one item at a time, in the order under "Sequence from here". Two
environment decisions (E1, E2 below) must be made before any lex-programmer
dispatch.

**Baseline.** The review and cycle-1 plan used `c1c751f`. Wave 0 re-verified
everything at `cdf1c83` (on top of `9b0ecd2`). The delta `c1c751f..9b0ecd2`
was mostly ImportError chaining (#405-#465), envelope stamping on
non-execution handlers (#381-#404), recipe discovery gates (#377, #380), mcp
2.x structured output (#373), and the `flextools_refresh_indexes` tool
(#375).

**Anchor convention.** Anchors are written `symbol @ file:line (as of <sha>)`.
The symbol is the durable part; the line number changes whenever lane A
merges. Unless marked otherwise, every anchor below is as of `cdf1c83`.

Tasks: `tasks.md` (this dir). Machine state: `.crew-handoff.json` (this dir).
Crew reviews: `reviews/cycle<N>-<agent>.md` (this dir). The cycle-2 Wave 0
reports are `reviews/cycle2-T00*.md`. The per-item scope below is a summary of
them. Before a grill, read the item's report.

## The candidates

| # | id | candidate | Wave 0 verdict | write path? | size | lane |
|---|---|---|---|---|---|---|
| 1a | `preflight-parity` | validate_only gains the 3 missing run_module hard blocks + 1 advisory (characterization test first) | STILL REAL (T001) | YES | S | A |
| 1b | `preflight-module` | one preflight module that run_module, validate_only, and `tests/evals/preflight_runner.py` all call | STILL REAL; scope widened by a 3rd mirror (T001) | YES | L | A |
| 2a | `envelope-conformance` | real-`call_tool` sweep test over every tool, with an isolated index | TEST-ONLY (T005); the private builder was already deleted upstream | no | S | B |
| 2b | `envelope-single` | parse once, stamp once, then feed the text and the structured output from that one payload | SCOPE CHANGED (T005, T006a) | YES (touches handle_run_module) | L | A (last) |
| 3 | `runner-module` | the runner and scan string-literal scripts become a real module, with one project-open rule for all 4 runners | STILL REAL (T006a) | YES | XL | A |
| 4 | `wordform-identity` | one "same word" key function (NFC + strip) for keys, dedupe, and lookup | STILL REAL; D2 holds with a clarification (T002) | no under D7(a) | S | C |
| 5 | `parse-worker-seam` | declare the worker-client Protocol; run modes own their branch; handlers stop reaching into `runner.pool` | SCOPE CHANGED (T006c) | YES | L | C |
| 6 | `filing-orchestration` | the filing sequence moves from the handler into the filing package; same for `_SandboxPlan` | STILL REAL (T006c) | YES | L | C |
| 7 | `library-registry` | one module owns library names, index prefixes, index dir, version choice, and the refresh lock | STILL REAL; scope widened (T003) | no | M | B |
| 8 | `recipe-catalogue` | one catalogue owns the shipped, inline, and local recipes, with one ranker and one row shape | STILL REAL; leases widened (T006b) | no | M | B |
| 9 | `tool-registry` | the tool definition carries its handler, dispatch.py is deleted, and tests and `main()` share one `startup()` | STILL REAL; not done by #373 (T003, T006b) | no | M | B |

Cycle 1 split #1 into 1a/1b and #2 into 2a/2b. Each "a" item is small and
lands on its own. It also gives its "b" item a safety net to work against.

## Environment prerequisites (cycle 3) -- before ANY lex-programmer dispatch

These are not campaign items, but every item's `/tdd` and gate runs depend on
them.

- **E1. There is no `.venv`.** CLAUDE.md requires
  `.venv\Scripts\python -m pytest`, but the repo has no `.venv` (verified in
  cycle 3). T005 used a scratch venv.
  **Hidden decision (user):** `requirements.txt` allows
  `pyflexicon>=4.13.0,<5`, while the shipped index is v4.13.0. A fresh venv
  therefore installs 4.13.1, and the first `APIIndex.load` (any test that
  loads the index) runs `auto_refresh_missing_api_file @ server.py:818`. That
  run rewrites the tracked `src/flextoolsmcp/index/**`, which is exactly the
  T005 incident. There is no environment switch that turns auto-refresh off
  (grep, cycle 3). Pick one:
  - (a) Build `.venv` with a constraint that pins `pyflexicon==4.13.0`.
  - (b) First take a deliberate fast-path index-regeneration commit at 4.13.1,
    then build `.venv` unpinned.

  lex-lead recommends (a) for the campaign's duration, because it keeps
  generated-file churn out of the campaign's diffs.
- **E2. The marker in the live-gate command is wrong.** The lex-verification
  agent definition (`~/.claude/agents/lex-verification.md`, the user's own
  config, which lex-lead does not edit) runs `-m requires_live_project`, a
  marker this repo does not have. `pytest.ini` defines `requires_flex`, so the
  agent's default command would select ZERO live tests (T004 G6). Until the
  user fixes the agent file, every lex-verification dispatch prompt in this
  campaign must spell out the gate command exactly as written under "Live-gate
  command" below.
- **E3. Index auto-refresh has no kill switch** (T005 incident, T003). Any
  test or crew probe that loads `APIIndex` can rewrite the tracked index when
  the installed library versions drift. 2a's sweep test is the first test that
  must not do this, so 2a carries the fix (isolated index dir or an
  auto-refresh-off switch). #7 owns the long-term policy.

## Lanes, worktrees, file leases

Three lanes. Each lane has **one worktree at a time** under
`.claude/worktrees/` (that convention already exists). Worktrees are named
`arch-<id>` (e.g. `.claude/worktrees/arch-1a-preflight-parity`) on branch
`arch/<id>`, cut from current `main`.

- **Lane A, execution.py:** 1a, then 1b, then 3, then 2b
- **Lane B, api.py / server.py / catalog:** 2a, then 7, then 8, then 9
- **Lane C, parse stack:** 4, then 5, then 6

Waves are global barriers on shared files. Within a wave, lanes run in
parallel because their file sets are disjoint.

| wave | lane A | lane B | lane C | why this grouping |
|---|---|---|---|---|
| 0 | DONE (T001, T006a) | DONE (T003, T005, T006b) | DONE (T002, T006c) | T004 spanned lanes |
| 1 | **1a** (+ P-A1, P-A2) | **2a** | **4** | cheap; 1a closes a confirmed bug; 2a lays the envelope net before #8 changes a response shape |
| 2 | **1b** (+ P-A3) | **7** | **5** (+ P-C1) | disjoint: execution+validators+evals runner / server+refresh+api modes / parse runner+clients |
| 3 | (design 3, + P-A4 goldens) | **8** | **6** | 6 needs 5's declared seam. Lane A writes no code in wave 3, which is why #8 can take its execution.py slot here. |
| 4 | **3** | **9** | -- | 3 waits for 5+6, because it rewrites project-open inside both workers. 9's test-infra edits wait for 3's merge (see the test-infra lease). |
| 5 | **2b** | -- | -- | touches every handler + call_tool + response_models, so it goes last |

**File leases.** Only one item at a time edits a shared file, in the order
listed. The next item rebases onto `main` only after the previous one merges.
Anchors are as of cdf1c83.

- `server/handlers/execution.py` (7,683 lines; read by offset only): 1a, 1b,
  **8** (only the `closest_recipes` / `recipe_hint_for_run` uses near
  :1300-1352, and only if #8 cannot keep those signatures as a facade, which
  is preferred), 3, 2b.
- `server/validators.py` (9,714 lines): 1a (none expected), 1b.
- `tests/evals/preflight_runner.py`: 1b (the third gate mirror; 1a may add
  the four missing gates there too, as a grill question).
- `server/handlers/api.py`: 7 (`API_MODE_CONFIG` :174, `_MODE_SOURCES`
  ~:200), 8 (`handle_search_by_capability` :1421-1750, `handle_find_examples`
  ~:1850-1955, local-row reads ~:118-122/:1691/:1857/:1905). 2a no longer
  touches api.py, because the builder it was going to delete is already gone.
- `src/flextoolsmcp/server.py`: 2a (an auto-refresh-off switch, only if
  that is the chosen E3 fix), 7 (`APIIndex` :561, `_load_json_with_fallback`
  :526, `_library_key_for_prefix` :339, `get_index_dir` :767), 9 (`main`
  :1460, `call_tool` lookup :1133, imports :87/:110), 2b (`call_tool` :1015,
  re-parse :1197/:1214, `derive_structured_content` :897).
- `server/response_models.py`: 8 (`SearchByCapabilitySuccess` ~:229-261),
  2b.
- `server/tool_definitions.py`: 8 (descriptions :233, :346), 9, 2b.
- `server/kernel.py` (`initialize_kernel` :808, `get_index_dir` :794): 7
  (get_index_dir only), 9.
- `server/handlers/catalog.py` (`handle_list_recipes` :363): 8.
- `curated_recipes.py` (top-level package), `recipe_library/`,
  `server/recipes.py`, `server/local_recipes.py`, `recipe_files.py`: 8 only.
- `server/dispatch.py`: 9 only (deleted).
- `scripts/validate_integrity.py`: 9 (and any item that changes how tool
  definitions are parsed).
- `server/filing/worker_filing.py`: 6, 3. #4 stays out under D7(a).
- `server/parse/worker_real_backend.py`: 5, 3. #4 stays out under D7(a).
- `server/filing/client.py` (`FilingWorkerClient._dispatch` :41, role
  registration :71): 5, 6.
- `server/parse/worker_client.py`, `parse/own_worker.py`,
  `sandbox/client.py`: 5.
- `server/parse/runner.py` (1,382 lines): 5 only.
- `server/handlers/parse/sandbox_checks.py`: 4 (`_sandbox_read_words` :463),
  6 (`_SandboxPlan` :149).
- `server/handlers/parse/filing.py`, `handlers/parse/sandbox.py`: 6.
- `server/handlers/parse/try_word.py`, `handlers/parse/common.py`,
  `handlers/parse/runs.py` (`runner.pool` users): 5.
- `server/parse/scope.py`, `parse/record.py`, `sandbox/store.py`,
  `parse/worker_backend.py`: 4.
- `server/subprocess_helpers.py`: 3 (only if the runner is launched as `-m`).
- Test infrastructure (`tests/conftest.py`, server-startup fixtures,
  `tests/filing_fakes.py`, and the **28** files that fake
  `FLEXTOOLS_RESULT_JSON`, listed in T006a): 2a (an isolated-index fixture,
  added and nothing else), then 5 (`filing_fakes`), then 3 (fake-runner
  adapter; also rewrites `test_issue159_openproject_ui_kwarg.py`), then 9
  (startup path). 9 rebases onto 3's merge, so within wave 4, 9 starts its
  test-infra edits only after 3 has merged. 9's non-test work (dispatch.py,
  tool_definitions) can proceed earlier.
- `docs/TOOL-CONTRACT.md`: 8, 2b.

**Merge.** One PR per item into `main`. The PR uses `closes #N` for the
item's `ready-for-agent` ticket(s) (D4). Items merge one at a time. Each merge
is followed by a full mock suite run on `main`.

**Merge deviation, wave 1 (cycle 4).** The user directed that both 1a and 4
go direct to `main` (4 was first proposed by lex-lead; the user confirmed it
in cycle 4). Neither item uses a PR. Each ticket lands as its own commit on `main` with
`closes #N`, and is pushed straight away. 1a works in the primary checkout. 4 works in
`.claude/worktrees/arch-4-wordform-identity` and pushes fast-forward with
`git push origin HEAD:main` after rebasing onto `origin/main`. A rejected push
is resolved with `git pull --rebase` (or `git rebase origin/main`) and a
retry. Never force-push. Review (lex-qc, lex-domain, the live gate) runs after
the tickets land. A failure there is fixed red-test-first in a follow-up
commit.

**Working-tree hygiene.** The primary checkout is shared with the user, so no
agent may run `git add -A`, `git add .`, `git stash`, or
`git checkout -- src/flextoolsmcp/index`. Stage by explicit path only. There
is one exception: an agent that changed the index files itself must revert
exactly the files it touched, then report the revert (T005 precedent).

**Live-LCM serialization.** Live gates take exclusive access to the project.
Only one lane runs a live gate at a time. Lane A has priority because 1a
closes a confirmed bug.

## Gates

**Per-item entry gate (D0). No implementation dispatch is made without it.**
lex-lead emits NO lex-programmer dispatch for an item until its row in the
"Gate log" below shows all of these:

1. A Wave 0 report for the item exists (still real / scope as re-baselined).
2. The main session has run `/grill-with-docs` WITH the user, one candidate
   at a time (subagents cannot grill). The grill also agrees the item's `/tdd`
   seams. Domain terms it settles go to `GLOSSARY.md` / `docs/adr/` (created
   lazily).
3. For #1 (1b), #5, #6, #8: a `/codebase-design` design-it-twice pass, run
   after the grill and before tickets.
4. `/to-spec` + `/to-tickets` are published as GitHub issue(s) labelled
   `ready-for-agent`. The issue number(s) are recorded in the Gate log, and
   the PRs use `closes #N`.

Environment prerequisites E1 and E2 must also be resolved before an item's
first lex-programmer dispatch.

Grilling is serial (one user session per candidate), so the grills, not the
lanes, limit the campaign's throughput. Once two or more items have cleared
the gate, the lanes still implement in parallel.

### Gate log

| item | Wave 0 report | Wave 0 verdict | grilled | design-it-twice | tickets (ready-for-agent) |
|---|---|---|---|---|---|
| 1a | T001 (+T004) | STILL REAL: 4 false-pass gates + undiscovered_entity read-only false failure (5 total) | 2026-12-02 | n/a (Q2) | #469 (P-A1), #470 (parity test + nested_uow), #471 (hvo/addcustomfield; blk #470), #472 (getall; blk #470), #473 (undiscovered_entity; blk #470), #474 (P-A2; blk #469) |
| 1b | T001 | STILL REAL; 3rd mirror (evals preflight_runner) in scope | 2026-12-07 | 2026-12-07: hybrid of minimal + ports + common-caller (ADR-0001) | spec #484; #485 (pin behaviour), #486 (P-A3 live), #487 (module + VO; blk #485), #488 (RM + auto-fix; blk #487, live #486), #489 (VO would-auto-fix; blk #488), #490 (evals runner; blk #487), #491 (contract; blk #488 #489 #490); follow-up #492 (live fixture hardening, cycle 13 QC P1; blocks #488's live gate). **APPROVED 2026-12-09** (cycle 25; AS-BUILT-1b.md; #484 + all tickets closed; deferred P2s in #497) |
| 2a | T005 | TEST-ONLY: no non-conforming tool; no sweep test exists | 2026-12-03 | n/a | #478 (isolated index + tripwire + error-path sweep), #479 (success path + structured output + sandbox re-emit; blk #478) |
| 2b | T005, T006a | SCOPE CHANGED: per-handler stamping half-adopted; call_tool re-parses 2x | -- | n/a | -- |
| 3 | T006a (+T004) | STILL REAL: 4 open impls, 28 fake-RESULT_JSON tests | -- | see Q1 | -- |
| 4 | T002 | STILL REAL; D2 holds + key-only clarification; D7a confirmed | 2026-12-03 | n/a | #475 (rule + sandbox list fix), #476 (store dedupe; blk #475), #477 (scope/stub consolidation; blk #475) |
| 5 | T006c | SCOPE CHANGED: `_dispatch` override is in filing/client.py, not runner.py | -- | required | -- |
| 6 | T006c | STILL REAL: 376-line handler; import-order role registration confirmed | -- | required | -- |
| 7 | T003 | STILL REAL; both cycle-1 claims CONFIRMED; scope widened | 2026-12-03 | n/a | pending /to-spec then /to-tickets |
| 8 | T006b | STILL REAL; leases widened (curated_recipes, catalog, execution, response_models) | -- | required | -- |
| 9 | T003, T006b | STILL REAL; #373 bound no handlers; two divergent startups | -- | n/a | -- |

### Per-step gates (after the entry gate)

**Off write path (2a, 7, 8, 9, and 4 under D7(a)).** The steps run in this
order:

1. lex-programmer drives `/tdd` at the agreed seams: red test first, then the
   change.
2. lex-verification and lex-qc (+ `/code-review`) run in parallel.
   Verification runs the full mock suite:
   `.venv\Scripts\python -m pytest -q -m "not requires_flex"`. For 9, and for
   any item that touches tool definitions, it also runs
   `python scripts/validate_integrity.py server`.
3. lex-lead approves.

**Write path (1a, 1b, 3, 5, 6, 2b, and 4 only under D7(b)).** The steps run
in this order:

1. lex-programmer drives `/tdd` at the agreed seams: red test first, then the
   change.
2. lex-verification runs the mock suite AND the live gate (command below),
   against Target, Sena 3, or a tempdir sandbox (constitution Principle II,
   unattended).
3. lex-qc (+ `/code-review`), lex-domain, and (for 1b, 3, 5, 6) lex-author
   review in parallel. A failing live gate is diagnosed `/tdd` red-test-first
   before any fix.
4. lex-synthesis runs for 1b, 3, and 6.
5. lex-lead approves.

**Live-gate command (cycle 3, replaces the agent default; see E2).**

Subagents run the Bash tool (Git Bash). Use the POSIX form there. The
PowerShell form is only for a PowerShell terminal: in Git Bash, `$env:X = ...`
fails instead of setting the variable, so the gate would silently go green
with zero tests run.

```
# Git Bash (crew subagents) -- use this one in dispatch prompts
FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=Target \
  .venv/Scripts/python -m pytest -q -m requires_flex <suite files>

# PowerShell (user terminal)
$env:FLEXLIBS_REQUIRE_LIVE = "1"
$env:FLEXTOOLSMCP_E2E_SCRATCH_PROJECT = "Target"   # or a tempdir sandbox copy
.venv\Scripts\python -m pytest -q -m requires_flex <suite files>
```

Today only cp4 and cp5 honour `FLEXLIBS_REQUIRE_LIVE` (they fail instead of
skipping). `test_issue92` skips silently when
`FLEXTOOLSMCP_E2E_SCRATCH_PROJECT` is unset (`_scratch_project_name` @
tests/test_issue92_write_path_e2e.py:76), even under
`FLEXLIBS_REQUIRE_LIVE=1`. So the gate can currently report green with zero
tests run. P-A1 fixes that. Its skip text ("never run unattended; a human
must opt in") also contradicts Principle II.

**Live-test assumptions (corrected 2026-12-07, cycle 12).** From cycle 4 to
cycle 11 the campaign assumed Target was empty (0 entries). It is not: #486
found 252 entries, populated outside the campaign between sessions. Other
sessions on this machine also use Target (another workspace's live pytest
baseline, an "Ejagham Mini" smoke script), and in cycle 12 they held it
(`project_locked` / `held_by_other`) often enough to refuse one fixture cleanup.
The rules from now on:

- Target is shared and non-empty. No test may assume an empty Target, use
  `entries[0]`, or pin an absolute entry count.
- Live fixtures stay relative: they seed their own `TEST_` entry, pick it by
  GUID, and compare before and after.
- The post-run invariant is **zero entries whose headword starts with
  `TEST_`**. The entry count is informational only, because another session
  can change it legitimately.
- A `project_locked` / `held_by_other` result is CONTENTION, not a gate
  failure. Wait, then retry. Never kill another session's process.
- Residue is removed only by a guarded script that deletes entries whose
  headword has the `TEST_seed_` prefix, and nothing else.
- Another workspace can RESTORE Target from a backup in the middle of a live
  window (observed 2026-12-09 11:43: the gramtrans workflow restored
  `Target 2026-07-06 0218.fwbackup`, 0 LexEntry objects; record in
  `Target/.gramtrans-035-restore.json`). When the entry count drops between
  the pre and post reads, the post-run `TEST_` count proves nothing about
  cleanup for that run. The pass/fail verdict still holds, because the
  fixtures read back by GUID after reopen, so a restore can only cause a
  failure. Check `Target/.gramtrans-*-restore.json` timestamps when the
  count moves.

**Named live suites (re-baselined from T004).**

| item | live suite | status |
|---|---|---|
| 1a | `test_issue92_write_path_e2e.py` (real `handle_run_module` write + separate reopen read-back) | covers RM write; P-A1 makes it gate-safe. **Gap:** no live validate_only test (P-A2). |
| 1b, 2b | the above + P-A2 + P-A3 (live blocked-write) | `test_issue130` is a **static** gate (only `TestIssue130AgainstShippedIndex` @ :512 is `requires_flex`, and nothing in it writes). It runs in the mock suite, not as a live suite. |
| 3 | all of the above + P-A4 (live scan run) + P-C1 (live filing write) + the parse live suites | no live scan run and no live filing write exist today |
| 4 | none required (D7(a), off write path); parse live suites optional | -- |
| 5, 6 | `test_parse_live.py`, `_cp3`, `_cp5` (read-only parse/sandbox) + **P-C1** (live filing write) | `test_parse_live_cp4.py` has no filing test despite its docstring (guard + T081 parity only). The cp5 S9 write is opt-in (`FLEXTOOLSMCP_CP5_LIVE_WRITE=1`) and optional. |

### Prerequisite tasks (from T004; each is owned by an item and lands before that item's implementation)

These run as the first `/tdd` step of their owning item's ticket. They are not
separate gate-log items. Each one is test-only and lands green on `main`
before the owning item's code change.

- **P-A1 (lane A, owner 1a, fast-path eligible).** Make `test_issue92` fail,
  not skip, under `FLEXLIBS_REQUIRE_LIVE=1` when the scratch project is
  missing (reuse cp4's `_missing` pattern), and fix its "never unattended"
  text to match Principle II. Test scaffolding, one file. It can land on the
  fast path before 1a's grill finishes.
- **P-A2 (lane A, owner 1a).** Add a live validate_only test: run
  `handle_run_module` with `validate_only=True` and a `write_enabled` script
  on Target, reopen, and assert zero mutation. Model it on
  `test_setgloss_persists_across_close_and_reopen` @ test_issue92:87.
- **P-A3 (lane A, owner 1b).** Add a live blocked-write test: an unguarded
  write (e.g. raw SetLexemeForm outside the write path) on Target is rejected,
  and the value is unchanged after reopen.
- **P-A4 (lane A, owner 3, wave 3 design task).** Add a live scan-run test.
  The entry point is `run_scan_module` @ execution.py:7398, reached through
  `flextools_grammar_health` (handlers/grammar_health.py:291). Today nothing
  live runs it. It doubles as one of #3's characterization goldens.
- **P-C1 (lane C, owner 5).** Add a live FILING write test: a filing handler
  on a tempdir sandbox copy (or Target), then re-query and reopen. T004
  placed this in lane B, but the filing stack is lane C. 5, 6, and 3 all need
  it. It also fixes cp4's misleading "CP4 filing path" docstring.

**Characterization before refactor.** 1b, 3, 5, 6 and 8 each start with a
test that pins current behaviour at the new seam, and that test lands green
on `main` first. For 1b this is the 1a parity test, extended to every gate in
T001 Table A. For 3 it is a golden RESULT_JSON from each of the four runners
(P-A4 supplies the scan one).

## Per-candidate scope (re-baselined, cycle 3)

The grill finalises each paragraph into the item's ticket. Questions marked
**G:** are agenda items for that item's grill.

**1a preflight-parity.** The drift is exactly four gates. run_module enforces
them and `_build_validate_only_checks` @ execution.py:2605 does not:
`nested_unit_of_work` (write-only reject, :4464); `hvo_literal_write_risk`
(write reject / read warn, :4592); `raw_addcustomfield_write_risk` (write
reject / read warn, :4593); and `getall_unsafe_idiom` (advisory, silent in
flexicon mode, :5319). No delta PR fixed or added any of them. #380's reuse
gates are already mirrored (Gates 6+7 @ :2858-2872).
Work order:
1. P-A1.
2. A parity test (red on the three write-mode hard blocks; getall gives a
   non-failing `checks[]` warning; the read-mode warn tier matches RM).
3. Add the four detectors to `_build_validate_only_checks`, matching RM's
   `write_enabled` gating and severity exactly, using the next `# --- Gate N
   ---` labels.
4. P-A2.

Out of scope: restructuring (that is 1b).
**Grilled 2026-12-02 (all recommendations accepted):**
- **Fifth gate.** `undiscovered_entity` is drift in the opposite direction:
  a false failure on read-only runs. On a read-only run, VO computes RM's
  three outcomes without mutating the session: pass; pass with a "would
  auto-discover X" note; or fail where RM would redirect (graceful redirect,
  module not run). Write runs are unchanged.
- **No design-it-twice for 1a.** That stays with 1b.
- **`tests/evals/preflight_runner.py` is left to 1b.** The 1a ticket notes
  the gap.
- **Parity test seam: the `flextools_run_module` tool, via `handle_run_module`.**
  A table of fixture modules, each run with `write_enabled` false and true.
  Each runs once with `validate_only=true` and once with `run_script_async`
  faked. The test asserts the same per-gate verdict (reject/warn/pass, same
  gate name).
- **Warning-tier encoding follows the casting precedent:** `passed: true`
  plus a `note`, with no new fields.
- **Glossary terms written to `GLOSSARY.md`.**
- **Route:** grill, then `/to-tickets` (no `/to-spec`).

**G (resolved):** (i) FIRST agenda item: T001's undiscovered_entity row was not diffed
line by line. VO @ :2877 reports a failure where read-only RM @ :4983 may
auto-grant (#47). The main session reads both anchors. If it is drift, 1a
has a fifth gate. (ii) Q2 (does D0's "#1" include 1a?). (iii) Does 1a also
add the 4 missing gates to `tests/evals/preflight_runner.py` (which already
mirrors getall), or leave that to 1b?

**1b preflight-module.** A new module (e.g. `server/preflight/`) with the
interface `(code, code_tree, write_enabled, api_mode, session_state,
api_idx)` in and ordered findings of one shape out. Severity decides reject
or warn, including the write/read severity split that 5 gates have (T001
caveat: `_compute_casting_decision` @ :2544 shares one gate's inputs and does
not model this split). Three consumers: run_module (maps findings to
rejections plus its side-effecting extras: auto-discovery, casting and typo
auto-fix), validate_only (maps findings to `checks[]`), and
`tests/evals/preflight_runner.py` (today a third hand-mirror that lacks
reflection_bypass, nested_uow, hvo, and addcustomfield).
**Correction:** `certify_script_readonly` runs once on the plain path in
both RM and VO, and up to 3x on write runs. It is not "~7x". Caching it per
code tree is a minor goal, not a driver.
**Must preserve:** gate order, every `error_code`, the `# --- Gate N ---`
labels (they live only in VO @ :2638-2933 and are positional names shared
with the evals runner), and validate_only's side-effect-free guarantee
(#49). Callers to keep green: test_issue49/142/279/303/306 x2/313.
**G (added cycle 5, from 1a's /code-review):** (i) 1a copied the Gate
14/15/16 write-reject / read-warn rule into VO (execution.py ~:3010-3066)
instead of sharing RM's (:4722, :4754, :5484-5505). It is already drifting
in three ways: VO orders hvo (Gate 14) before acf (Gate 15) while RM checks
acf first; VO truncates the read-only note to `[:5]` findings while RM does
not; and VO's Gate 16 reads `getall_check["suggestion"]` while RM loops over
`issues[].suggestion`. 1b's shared module must settle one order and one
message source. Do not renumber the Gate labels to do it. (ii) Per-gate
parity holds today only because VO is exhaustive (`status` +
`fault_gates`, no first-failure `error_code`) and RM short-circuits. 1b's
characterization (the 1a parity test extended to every gate) must add at
least one multi-gate fixture (e.g. hvo + acf on a write run), because the
one-gate-per-fixture harness hides this class of drift. (iii) The deferred
1a test P2s listed under T010 in tasks.md are 1b's.

**Grilled 2026-12-07 (all recommendations accepted).** This grill settles
behaviour and contract. The interface shape is left to design-it-twice.
- **Run every gate.** The module runs every gate and returns every outcome;
  run_module reports the first reject. A syntax error still ends the
  code-analysis gates early.
- **One gate order: run_module's production order.** Gate labels stay as
  names and are not renumbered. In practice:
  - nested_uow comes right after reflection_bypass.
  - acf (Gate 15), then hvo (Gate 14), come after unprotected_writes and
    before casting.
  - getall comes last.
  validate_only's `checks[]` follows that order. Tests that index it by
  position are updated. VO-only extras (exclusive access, writeability) stay
  after the gates.
- **The module has no side effects.**
  - run_module keeps the session changes: carrying out auto-discovery from
    the plan the module returns, `_log_preflight_reject`, and
    `record_op_signal`.
  - The auto-fix loop is a shared, side-effect-free step layered on the
    module and used by both run_module and validate_only. A fix rechecks the
    whole module from the first gate.
  - #49's side-effect-free guarantee holds.
- **Auto-fix in validate_only (new reverse drift, fixed in 1b).** On a
  read-only run, VO computes the same casting and typo fixes as RM. It
  reports `passed: true` plus a "would auto-fix: ..." note, then checks the
  later gates against the fixed code. Today it reports `passed: false` at
  Gate 5 and Gate 11, which is a false failure.
- **Auto-fix limits are unchanged.**
  - Read-only runs only.
  - At most one casting fix and one typo fix per run.
  - The `_validate_patched_code` acceptance rule applies; if it fails, the
    original rejection stands.
  - New case: if the fixed code fails an earlier gate, report that rejection
    with the auto-fix note attached.
- **The write/read split is decided once, inside the module.** The module
  takes `write_enabled`, which ends the duplicated Gate 14/15/16 rule. Where
  the copies disagree, RM's wording wins: no `[:5]` cap on the read-only
  note, and Gate 16 suggestions come from `issues[].suggestion`.
- **Exact output is part of the contract.**
  - Every RM rejection keeps its `error_code`, message and extras byte for
    byte.
  - Every VO check keeps its name, `passed`, note and `fault_gates`.
  - The only intended visible changes are the `checks[]` order and the
    auto-fix notes.
  - A golden test enforces this and lands first.
- **Gate 2 (server_state) stays in the module.** It is a read-only check with
  a labelled position in the order. Design-it-twice decides how tests
  substitute a fake server state.
- **The evals runner calls the module.** `tests/evals/preflight_runner.py`
  calls it with its fake index and session, which resolves its TODO(#49).
  Corpus entries whose expected results change are updated in the same
  ticket, each listed with its reason. Auto-fix stays unsimulated there.
- **Characterization first (lands green on main before the refactor).**
  - The 1a parity test extended to every T001 Table A gate, for write and
    read runs.
  - Multi-gate fixtures, at least hvo + acf on a write run, and fixable
    casting + a later-gate failure on a read run.
  - A golden test of each RM rejection.
  - The deferred 1a test P2s.
  - Preflight time on the largest fixture, recorded before and after. More
    than 2x slower raises a design question.
- **Live gate.** This is a write-path change: full crew cycle,
  `FLEXLIBS_REQUIRE_LIVE=1`. P-A3 (an unguarded raw write on Target is
  rejected and the value is unchanged after reopen) is 1b's live check,
  alongside P-A2.
- **Out of scope:**
  - Caching `certify_script_readonly`.
  - Moving detectors out of validators.py.
  - Everything in T001 Table B (post-preflight).
  - The #483 items, except moving `_load_server_module` into conftest.
- **Route:** design-it-twice (about three interface shapes within these
  limits), then `/to-spec`, then `/to-tickets`.

**Design-it-twice 2026-12-07 (user accepted the recommended hybrid).** Four
designs were drafted: minimal, flexible, common-caller, and ports & adapters.
The hybrid takes parts from three of them; the flexible design was not used.
The decision and the rejected options are in
`docs/adr/0001-shared-preflight-module.md`. Summary:
- **Package `server/preflight/`.** The detectors stay in validators.py.
- **One entry point, `preflight(request, env) -> report`** (from minimal).
  Auto-fix is inside the call, switched on by `request.auto_fix`. The evals
  runner passes `auto_fix=False`.
- **Ports** (from ports & adapters):
  - A read-only `SessionView` protocol with no write methods, so #49 is
    enforced by the type.
  - `HostProbe` with three reads (`server_health`, `per_operation_uow`,
    `stateless_mode`), with `LiveHost` and `StaticHost` adapters.
  - `effects.py` is the only code that writes the session, and only RM
    imports it.
  - The API index is a pass-through value, not a port.
- **Rendering** (from common-caller):
  - Each gate outcome carries a verdict, a validate_only check and an RM
    rejection, all built lazily.
  - RM applies effects up to and including the first reject, then calls
    `rejection.render(op_id, session_summary)`.
  - RM and VO share one `request_from_args` factory, so VO's "would
    auto-fix" predictions match RM.
- **Not used (from flexible):** string-keyed views, the fixer registry, and
  `only=`.
- **Effect prefix rule** (all four designs reached it on their own): RM
  applies the effects of every gate up to and including the first reject,
  matching today's short-circuit. This covers read-only auto-discovery
  grants surviving a later reject, and the casting-warn success signal.
- **RM warning order** is a second, explicit order (`RM_WARNING_ORDER`). A
  new gate that can warn adds a key there.
- **D1, accepted:** the recheck after a casting fix now uses the full
  casting decision, including the typo merge, not just
  `_detect_casting_needs_compat`. Some read-only runs that run today will
  now be rejected. This is a third intended output change, covered by a
  characterization fixture.
- **D2, accepted:** the speed line is 2x on the plain path and 3x on the
  auto-fix path, because an accepted fix reruns every gate.
- **Known migration cost:**
  - About 80 `monkeypatch.setattr(execution_mod, ...)` sites in 32 test
    files. Patches of detectors, `validate_server_state` and
    `_probe_undoable_capability` move to `StaticHost` or fakes.
  - `execution.py` keeps re-exports during the migration.
  - The evals `_FakeSession` gains the `SessionView` members.
- **Facts the grill missed:**
  - `per_operation_uow` and stateless mode are global reads too, alongside
    server health.
  - Two rejections embed `session.summary()` in the middle of their extras,
    which is why rendering happens after the effects are applied.

**2a envelope-conformance (TEST-ONLY).** T005 found no non-conforming tool.
The api.py private builder is already gone. What remains is the missing
safety net: one parametrized test that drives real `call_tool` for every
registered tool (error path via bad args for all; success path for the
cold-start-safe read tools) and asserts `_contract`, `status`, the nested
`error` on failure, and structured output where the tool has one.
It must cover T005's unverified rows: the canonical-key stripping at
`sandbox.py:621` and `sandbox_checks.py:244`, and the static-only rows
(run_module, start*, manage_config, refresh_indexes, health, grammar_health,
try_word, parse_*).
**It must carry the E3 fix.** The test runs with an isolated index (a tmp
copy plus `get_index_dir` override) or an auto-refresh-off switch, so it can
never rewrite `src/flextoolsmcp/index/**`.
**Placement:** it stays a standalone wave-1 lane-B item and is NOT folded
into 2b. #8 (wave 3) changes the search_by_capability response under D6, and
this net must exist before then. Existing partial tests to extend, not
duplicate: test_issue89, test_issue243, test_response_contract
`TestRecipeToolsKeysSuperset`, test_structured_output.
**G (resolved):** isolated-index fixture vs an env kill switch (the switch touches
server.py and overlaps #7). Lightweight grill: no interface.
**Grilled 2026-12-03 (all recommendations accepted):**
- **E3 fix:** a session-scoped isolated-index fixture. It copies the index
  to a temp dir and points the existing `FLEXTOOLSMCP_INDEX_DIR` override at
  the copy. No production change. The kill switch stays with #7.
- **Tripwire:** the fixture fingerprints `src/flextoolsmcp/index/` at the
  start and fails at teardown if anything changed. For now only 2a uses it;
  making it suite-wide is #7's or #9's job.
- **Tool list:** built from the server's registered tools. Every tool must
  be in exactly one set, "success path checked" or "error path only (needs a
  project)". A tool in neither set fails the test.
- **Paths:**
  - error path via bad args: every tool;
  - success path: cold-start-safe read tools only;
  - project-bound tools: error path only.
- **Asserts:** `_contract`, `status`, the nested `error` on failure, and
  structured output equal to the text JSON where a tool declares it. Plus
  targeted error cases for the parse_sandbox canonical-key re-emit sites:
  no duplicated or lost envelope keys.
- **New module:** existing partial tests are left untouched.
- **Glossary:** Response envelope.
- **Route:** grill, then tickets (no `/to-spec`).

**2b envelope-single (SCOPE CHANGED).** About a dozen handlers already
self-stamp through `build_response_with_context` @ response_utils.py:153 (~100
call sites across 17 modules). call_tool re-parses handler JSON at
server.py:1197 (`_session_note`) and :1214 (error-code logging).
`derive_structured_content` @ server.py:897 derives structured output from the
final text for the 3 `STRUCTURED_OUTPUT_TOOLS`.
New target: one parse, stamp, and serialize step in call_tool that feeds both
the text and `derive_structured_content` from one payload, and removes the
re-parses. Migrate execution.py's 28 real `error_response` sites (list in
T006a) and `_finalize_run_module_response` @ :218 (6 call sites).
**Must preserve:** text byte-identity (golden-tested in
test_structured_output), `data.setdefault` no-overwrite semantics, ephemeral
notices / `session_context` under `include_session`, TOOL-CONTRACT 1.x, and
the dual-emit nested `error`.
**G:** whether handlers stop stamping at all, or keep stamping while call_tool
only parses once.

**3 runner-module.** The runner template (`runner_script = '''` @ :5446 to
:6109, ~664 lines; `run_module()` @ :5641) and the scan template
(`_build_scan_script` @ :7132, body @ :7165, `run_scan()` @ :7237,
duplicate `_maybe_refresh_from_disk` @ :7222) become an importable module
that the subprocess runs. There are **four** project-open implementations:
1. the RM template (probe ~:5653-5700, #159 fallback :5706-5767)
2. the scan template (:7264-7310)
3. `worker_filing.py:403` + `filing_ui_kwargs` :99
4. `worker_real_backend.py:243/:255` + `headless_ui_kwargs` :36, with a
   duplicate inline probe at :234

They collapse to one open rule: OpenProject + `ui=` fallback, the #144
per-operation-uow probe, and `undoable` selection. Tests get one fake-runner
adapter at `run_script_async` (called at :6519/:6526), replacing 28 files
that fake the marker. `test_issue159_openproject_ui_kwarg.py` asserts on
template strings and must be rewritten. Recent `sys.path` propagation
commits (spawn_module_async) help an importable child, but verify them.
**Highest-risk item.**
**G:** Q1 (design-it-twice for #3).

**4 wordform-identity (D7(a), off write path).** There are three `_nfc`
definitions with two behaviours: `parse/scope.py:156` strips;
`sandbox/store.py:496` and `sandbox/classify.py:167` do not. There are also
inline sites at `parse/record.py:825` and `sandbox_checks.py:478`, plus new
ones at `filing/preflight_reads.py:95` and `parse/worker_backend.py:335`.
**Concrete bug:** a `words` LIST element `" abc"` reaches `sandbox_checks:478`
unstripped, so the record and words.txt can count "abc" and " abc" twice.
Add one key function (e.g. `parse/wordform.py: wordform_key(text) = NFC +
strip`) and route scope, record, store (dedupe keys at :571/:684),
sandbox_checks, and worker_backend through it.
**D2 clarification (binding):** the key function builds keys for dedupe and
lookup only. `Corpus.assertions[].word`, words.txt, and results.jsonl keep
their stored text. In particular, `store.py:687` must not start writing a
stripped `word` into the in-memory assertions.
The one visible behaviour change: two stored assertions that differ only by
padding now dedupe (they show up in `duplicates`/`excluded`). That is not
data loss.
**Grilled 2026-12-03 (all recommendations accepted):**
- The sandbox word-list input keys on the stripped form, so new runs write
  `abc` rather than `" abc"` to the record and words.txt. Files on disk are
  never rewritten.
- The shared rule (NFC + strip) builds dedupe and lookup keys only. Stored
  text stays as it was, including the in-memory `word` set on corpus load.
- Padding-only duplicate assertions now merge. The first one wins, and the
  rest show under `duplicates`/`excluded`.
- Migrated to the shared rule:
  - scope;
  - the store build and load keys;
  - the sandbox word-list input;
  - the stub backend.
- Left as is:
  - the record words.txt writer, which receives keyed words;
  - classify;
  - the filing and real-worker sites, which move under #6/#3.
- Tests:
  - a red test through `flextools_parse_sandbox` (`[" abc","abc"]` counts
    once);
  - store build/load dedupe tests that also show `word` is unchanged;
  - unit tests for the rule.
- Glossary: Wordform, Same wordform.
- Route: grill, then `/to-tickets`. `_now_iso` stays deferred.

**Out of scope:**
- `classify.py:414`: it handles morph form/gloss, not wordforms, and
  stripping glosses would change meaning.
- `worker_filing.py:504-513` and `worker_real_backend.py:584-665`: they
  already strip, and they are D7(a) lane-C write-path sites for #6/#3.
- The 7 `_now_iso` copies: they span lanes. They become a separate
  post-campaign chore.

**G:** (i) Should sandbox_checks:478 key on the stripped form? (lex-lead:
yes, because it is an input-time key, not stored data.) (ii) Do
`filing/preflight_reads.py:95/:112/:135` join #4 or stay with #6? (lex-lead:
stay with #6, since they are in the filing package.)

**5 parse-worker-seam (SCOPE CHANGED).** Write a Protocol for what these
already share:
- `ParseWorkerClient @ parse/worker_client.py:155`
- `FilingWorkerClient @ filing/client.py:38`
- `SandboxClient @ sandbox/client.py:241` (not a subclass; it delegates)
- the fakes `FakeReadWorker`/`FakeFilingWorker`/`FakePool` @
  tests/filing_fakes.py:96/189/261

The fakes lack `pid`/`worker_pid`, which is why the getattr fallbacks exist:
`read_worker_pid` @ runner.py:393, `own_worker_role_for_pid` @ :432,
handlers/parse/filing.py:209-215, and `parse/own_worker.py:91`. Remove them.
**Correction:** the private `_dispatch` override is
`FilingWorkerClient._dispatch @ filing/client.py:41` (overriding
`ParseWorkerClient._dispatch` @ worker_client.py:508). It is not in
runner.py.
`start_run` @ runner.py:606 has 18 keyword-only kwargs covering 5 visible
modes (single-word, batch, measurement, filing, sandbox). They become one
run-mode object per mode.
The `runner.pool` reach-ins go through the runner: try_word
`_propose_decomposition` @ try_word.py:486 (`pool.peek` :513),
handlers/parse/common.py:285 (`pool.get`), and runs.py:520 (`pool.workers_for`).
P-C1 lands first. Fakes are checked against the Protocol.

**6 filing-orchestration.** `_handle_filing_request` @
handlers/parse/filing.py:463-838 (376 lines; helpers `_evaluate_filing_gate`
:255, `_preview_plan` :361, `_confirmation_required` :392,
`_take_filing_backup` :841; inline SHARED_ROLE release :662/:744) moves
behind one filing-package entry point that owns the sequence: gate, preview,
plan, claim, observe, run. `_SandboxPlan` @ sandbox_checks.py:149 (used by
sandbox.py:59, :89-129) gets the same treatment.
Exit criteria:
- the 15 `raising=False` monkeypatches in test_sandbox_handler.py are gone
- role registration (`register_role(FILING_ROLE, ...)` @ filing/client.py:71,
  today registered only by the lazy import at handlers/parse/filing.py:762)
  no longer depends on import order

Read-only neighbours: filing/observer.py, filing/classify.py, and
handlers/parse/__init__.py (re-exports; watch for breakage).

**7 library-registry (scope widened).** One module owns these:
- library key, prefix, and bridge prefix
- index dir (today `get_index_dir` is defined 3x: file_utils.py:105,
  server.py:767, kernel.py:794, plus the build_embeddings.py:52 shim)
- version detection and file choice (today 3 version-parse implementations:
  `_version_tuple` server.py:~362, versioning.py, and archive_old_versions
  `extract_version` :36)
- the refresh lock

Askers to re-point:
- `APIIndex.load` and the `ensure_*_loaded` duplicate tuples
- `_library_key_for_prefix` :339
- `_load_lcm_bridge` :707
- `get_installed_*_version` :780-803
- `diagnostic_health._LIBRARY_SPECS` :122 (and the import cycle it dodges)
- `API_MODE_CONFIG` / `_MODE_SOURCES`
- `equivalence._get_bridge` :85
- refresh.py
- archive_old_versions.py
- the literal globs in build_navigation_graph / build_casting_index /
  build_element_types / curated_deprecations / extract_patterns

Both cycle-1 claims are CONFIRMED:
- `_load_json_with_fallback` @ server.py:526 always loads the latest
  nav-graph / casting / reverse-mapping file, whatever liblcm version was
  detected.
- There is no refresh lock. `_REFRESH_ATTEMPTED` is a non-atomic set; cold
  start can spawn up to 3 full-refresh subprocesses at once.
  `handle_refresh_indexes` (#375, admin.py ~:1030) runs without any guard,
  and its `redirect_stdout` is process-global.

**G (resolved):** (i) version policy for derived liblcm files (match detected vs
latest), (ii) lock scope (in-process vs cross-process file lock), (iii)
whether the auto-refresh kill switch (E3) moves here from 2a.
**Grilled 2026-12-03 (all recommendations accepted):**
- **Version policy.** One rule for every file choice, owned by the
  registry: exact match to the detected version, else the latest plus a
  warning that `flextools_health` shows. A missing derived index never
  triggers its own refresh; it is rebuilt only as part of a liblcm refresh.
- **Lock.** One refresh lock owned by the registry, in two layers: an
  in-process single-flight guard, plus an OS advisory lock on
  `index/.refresh.lock` (`msvcrt.locking` / `fcntl`). The OS releases it on
  a crash, so there is no stale lock file. No new dependency.
- **Busy behaviour.** Startup auto-refresh skips, logs it, and serves the
  index already on disk. `flextools_refresh_indexes` returns a new error
  code, `refresh_in_progress`, without waiting. Document the code in
  TOOL-CONTRACT.md and USAGE.md.
- **Kill switch.** `FLEXTOOLSMCP_AUTO_REFRESH=0`, read by the registry.
  #9's shared startup path relies on it in tests.
- **Module.** A leaf module, `flextoolsmcp/library_registry.py`, that
  imports nothing from `server`. Its interface:
  - `libraries()` (key, display name, API prefix, bridge prefix, subdir,
    detection);
  - `index_dir()`;
  - `detected_version(lib)`;
  - `index_file(kind, lib)`;
  - `refresh_lock()`.
- **Callers re-pointed to the registry:**
  - `APIIndex.load` and `ensure_*`;
  - `_library_key_for_prefix`;
  - `API_MODE_CONFIG` / `_MODE_SOURCES`;
  - `equivalence._get_bridge`;
  - refresh.py and archive_old_versions;
  - `diagnostic_health._LIBRARY_SPECS` (deleted).
  No design-it-twice (D0).
- **Consolidation.**
  - The `get_index_dir` copies in server.py and kernel.py, and the
    build_embeddings shim, become calls to the registry.
  - One version parser.
  - The build-script filename globs move to the registry's file-naming
    function, in a ticket after the runtime callers.
- **stdout capture.** Replace `handle_refresh_indexes`'s process-wide
  `redirect_stdout` with an explicit log sink passed to `run_refresh`
  (refresh-lock ticket).
- **Glossary:** API index, Derived index, Index refresh.
- **Route:** grill, then `/to-spec`, then `/to-tickets`.

**8 recipe-catalogue.**
- **Recipe sources.** The 24 inline dicts in `CURATED_RECIPES` @
  `src/flextoolsmcp/curated_recipes.py:45` (top-level package) become files
  beside the 44 already in `recipe_library/`. Today they are merged at import
  by `merge_recipes` @ :662.
- **Matching.** Three query matchers become one:
  - the ranker `rank_recipes` @ recipes.py:286
  - the boolean matcher `_recipe_matches_query` :412 (feeding
    `find_recipe_for_search` :429 and `find_recipes_for_examples` :455)
  - the threshold recommender `recommend_recipe` :603 (with
    `closest_recipes` :561/:585 and `recipe_hint_for_run` :889)

  The #380 code-overlap discovery gate (`code_is_from_recipe` :667,
  `existing_source_discovery_assessment` :765) is NOT a query matcher. It
  stays separate, but it is re-pointed at the catalogue's iterator
  (`_iter_known_recipes` :687 / `_known_recipes_with_origin` :710).
- **Local recipes.** `server/local_recipes.py` (load :971, capture :806) and
  the direct local-row reads in api.py are absorbed.
- **Rows and response.** Row shapes (3+) become one. search_by_capability
  gets one recipe answer. Under D6, the old fields (`results[0].recipe`,
  `recommended_recipe`, `recipes*`) are kept as deprecated aliases, and
  `SearchByCapabilitySuccess`, TOOL-CONTRACT, and the tool descriptions are
  updated.

**Correction:** "tests swap only `FLEXTOOLSMCP_RECIPE_DIR`" is unverified (8
test files use it; some may monkeypatch `set_local_recipe_provider`). Check
this at the characterization step.
**Constraint:** #8 must not edit server.py, and it should keep
`closest_recipes` / `recipe_hint_for_run` as a facade so that execution.py is
untouched.

**9 tool-registry.** #373 bound no handlers:
- `ToolDef` @ tool_definitions.py:63 has no handler field.
- `server.json` is package metadata.
- dispatch.py (541 lines) still holds name constants, the `_handler_map`,
  duplicated ~80-line dual-mode import lists, and `DISPATCH_ROUTES`, which
  duplicates the input-model pairing.

Fold the handler binding into tool_definitions and delete dispatch.py.
**Startup:** `main()` @ server.py:1460 and `kernel.initialize_kernel` @ :808
diverge. initialize_kernel builds a second, unused `Server`, and skips
`.env`, the sweeps, and `init_operations_logger`. 11 test files use it, and
13 import `call_tool` directly. Extract one `startup()` that both `main()` and
a new conftest fixture call, then drop kernel's Server.
**Constraints for the grill (from T006b):**
- use a registry table in tool_definitions, with NO decorator edits to
  handler files (this avoids colliding with #8 in api.py)
- keep or deliberately collapse the dual-mode (package vs script) import
- watch the circular import that dispatch.py isolates today
- `validate_integrity.py` `check_server_tools` :203 parses tool_definitions
  and must stay green
- USAGE.md stays the tool list
- the startup fixture should adopt E3's isolated-index / no-refresh setting

## Skill slots (D0, decided 2026-12-02)

The crew's agents are fixed. lex-lead threads these into every dispatch
prompt.

| slot | skill | who runs it | applies to |
|---|---|---|---|
| interview / decision interrogation | `/grill-with-docs` (mattpocock-skills) | main session WITH the user, one candidate at a time | every item, before tickets |
| interface design | `/codebase-design` design-it-twice | main session (or lex-programmer, read-only, if the user delegates) | #1 (1b), #5, #6, #8 |
| implementation | `/tdd`, driven by lex-programmer | lex-programmer | every item, at seams agreed with the user in the grill |
| review | lex-qc plus `/code-review` | lex-qc / main session | every item |
| tickets | `/to-spec` + `/to-tickets`, GitHub issues labelled `ready-for-agent` | main session | every item (replaces cycle-1 `to-issues`) |
| bugs | `/tdd` red test first | lex-programmer | any bug found, incl. live-gate failures |

`/implement-spec` is NOT used. lex-lead remains the only dispatcher.

**Q1 (open, non-blocking).** D0 lists design-it-twice for #1, #5, #6, #8,
but not #3, which cycle 1 called the highest-risk item needing a design pass.
T006a's four divergent open implementations strengthen the case. lex-lead
recommends adding #3. It is settled at #3's grill; nothing before wave 3
depends on it.

**Q2 (open, ask at the start of 1a's grill).** lex-lead reads D0's "#1" as
1b. 1a is a parity fix that adds no new interface, so the Gate log marks 1a's
design-it-twice `n/a`. If the user meant 1a too, 1a gains that step before
its tickets.

## Decisions

All decided 2026-12-02. D1-D7 were accepted at lex-lead's recommended
defaults.

- **D0.** Skill slots as recorded above.
- **D1.** Ship 1a ahead of 1b: YES.
- **D2.** #4 whitespace at persisted sites: strip at comparison time, and
  never rewrite stored data (no migration). **T002 confirmed that no stored
  form breaks; D2 holds.** Cycle-3 clarification: the identity function is
  used for keys, dedupe, and lookup only, and the stored `word` text is
  never replaced (see #4).
- **D3.** Keep #9, in wave 4: YES. T003/T006b confirmed #373 did not do it.
- **D4.** One GitHub issue per item: YES, now produced by `/to-spec` +
  `/to-tickets` (label `ready-for-agent`); PRs `closes #N`.
- **D5.** Three lanes, live gates serialized, lane A priority: YES.
- **D6.** #8 keeps the old search_by_capability recipe fields as deprecated
  aliases until `tool-responses/2.0`: YES.
- **D7.** (a) #4 stays off the write path and leaves the two filing-worker
  sites to #6/#3: YES. T002 confirmed: those sites already NFC+strip and
  need no behaviour change.

## Sequence from here

1. **Wave 0 (cycle 2): DONE.** Synthesized in cycle 3 (this rewrite).
2. **User actions before any implementation:** E1 (pin pyflexicon 4.13.0 vs
   regenerate the index, then build `.venv`) and E2 (fix the marker in the
   lex-verification agent file, or accept the per-prompt override).
   P-A1 can land on the fast path at any time.
3. **Grill + tickets (main session with the user), one item at a time.**
   Order: **1a** (first agenda item: the undiscovered_entity row; then Q2;
   then the evals-runner question), then **4** (sandbox_checks:478 strip;
   preflight_reads placement), then **2a** (a short, test-only grill: the
   isolated-index fixture vs the kill switch), then **7**. These are the four
   wave-1/wave-2 off-path or low-risk items. After them come 1b, 5 (both
   with design-it-twice), and then the wave-3+ items.
4. **Wave 1 implementation:** each item is dispatched as soon as it clears
   the entry gate AND E1/E2 are resolved. It does not wait for the other
   lanes' grills.
