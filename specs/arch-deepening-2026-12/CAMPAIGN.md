# CAMPAIGN -- architecture deepening (2026-12)

Nine deepening candidates from one architecture review (2 Dec 2026). A copy of
the source review (candidate cards, before/after diagrams) is kept beside this
file as `architecture-review-20261202.html`. Everything load-bearing from it
is restated below, and where the two disagree this file wins: cycle 1
corrected some of the review's claims.

Status: **PLANNED, HELD (`needs_human`)**. No implementation has started.
Blocker: the user is choosing which design and implementation skills the crew
uses (see "Decisions" D0).

Tasks: `tasks.md` (this dir). Machine state: `.crew-handoff.json` (this dir).
Crew reviews go to `reviews/cycle<N>-<agent>.md` (this dir).

## The candidates

| # | id | candidate | write path? | size | lane |
|---|---|---|---|---|---|
| 1a | `preflight-parity` | validate_only gains the 3 missing run_module hard blocks + 1 missing advisory (characterization test first) | YES | S | A |
| 1b | `preflight-module` | one preflight module that run_module and validate_only both call | YES | L | A |
| 2a | `envelope-dedupe` | delete api.py's private `build_response_with_context`; conformance test on real handler output | no | S | B |
| 2b | `envelope-single` | handlers return data; call_tool stamps the envelope once | YES (touches handle_run_module) | L | A (last) |
| 3 | `runner-module` | runner/scan string-literal scripts become a real module; one project-open rule | YES | XL | A |
| 4 | `wordform-identity` | one "same word" rule for 11 NFC sites | no under D7(a); YES under D7(b) | S | C |
| 5 | `parse-worker-seam` | declare the worker-client seam; run modes own their branch; try_word stops bypassing the runner | YES (runner overrides FilingWorkerClient._dispatch) | L | C |
| 6 | `filing-orchestration` | filing sequence moves from the handler into the filing package; same for `_SandboxPlan` | YES | L | C |
| 7 | `library-registry` | one module owns library names, index prefixes, version choice | no | M | B |
| 8 | `recipe-catalogue` | one catalogue owns shipped + local recipes, ranking, list rows | no | M | B |
| 9 | `tool-registry` | fold dispatch.py into tool_definitions; tests start the server like main() | no | M | B |

Splits from the review: #1 is split into 1a/1b, and #2 into 2a/2b. Each "a" item is
small, lands a fix by itself, and gives its "b" item a safety net to work against.

## Verified facts (cycle 1, read by lex-lead)

These correct or sharpen the review:

- **#1. validate_only already receives `write_enabled`**
  (`_build_validate_only_checks` signature, execution.py:2531). The fix needs
  no contract change.
- **#1. The drift is three hard blocks plus one advisory.** run_module calls
  these four detectors and validate_only (execution.py:2524-3131) does not.
  Grepping the whole file finds each detector only at its import and its
  run_module site.
  - `detect_nested_unit_of_work` (:4327). It only runs inside `if write_enabled:` (:4326).
  - `detect_hvo_literal_args` (:4455). It hard-blocks only when `write_enabled` (:4489).
  - `detect_raw_addcustomfield_risk` (:4456). It hard-blocks only when `write_enabled` (:4457).
  - `detect_getall_unsafe_idiom` (:5170). This one is a non-blocking advisory
    (getall-contract SPEC section 6 Level 3). It never rejects and is silent in
    flexicon mode. validate_only should report it as a warning, not a failure.
- **#1. Severity.** The real run still enforces all four gates, so no write gets
  through unguarded. The bug is a **false pass** in the dry run: validate_only
  reports `passed` for code that run_module will reject. Issue #40 says this
  teaches users to ignore the validator.
- **#1. A precedent already exists.** The casting gate is shared through
  `_compute_casting_decision` (:2491 / :2730 / :4529). It was fixed the same way
  after the same kind of drift (issues #39/#40). 1b generalises that pattern.
- **#1. Reverse direction.** validate_only does some side-effect-free reporting
  that run_module does by acting instead: the exclusive_access report at :2952
  and the read-only lock probe. These differences appear to be by design;
  T001 confirms that with the full two-direction table.
- **#2a.** The second builder is at `server/handlers/api.py:392`. The real one
  is `src/flextoolsmcp/response_utils.py:146` (not `server/`).
  `tests/test_response_contract.py` already unit-tests the builder and golden
  fixtures. Nothing yet checks real handler output, so 2a adds that check.
- **#4.** `sandbox/store.py:497` NFCs **persisted corpus assertions**. If the
  rule changes from NFC-only to NFC+strip, a stored padded form could stop
  matching. D2 decides this, after T002 traces it.
- **File sizes.** execution.py 7,500 lines, validators.py 9,679,
  parse/runner.py 1,382, handlers/api.py 2,169, server.py 1,324,
  handlers/parse/filing.py 871, dispatch.py 421.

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
| 0 | T001 scoping | T003, T005 scoping | T002 scoping | read-only, skill-independent |
| 1 | **1a** | **2a** | **4** | cheap, and closes the confirmed bugs first |
| 2 | **1b** | **7** | **5** | disjoint: execution+validators / server+refresh+api modes / parse runner+clients |
| 3 | (design 3) | **8** | **6** | 6 needs 5's declared seam |
| 4 | **3** | **9** | -- | 3 waits for 5+6, because it rewrites project-open inside both workers. 9's test-infra edits wait for 3's merge (see the test-infra lease). |
| 5 | **2b** | -- | -- | touches every handler + call_tool, so it goes last, after 3 and 9 |

**File leases.** A shared file is edited by one item at a time, in this order.
The next item rebases onto `main` only after the previous one merges.

- `handlers/execution.py`: 1a, 1b, 3, 2b
- `handlers/api.py`: 2a, 7 (API_MODE_CONFIG ~:159), 8 (search_by_capability ~:1597)
- `server.py`: 7 (APIIndex.load ~:380-526), 9 (main ~:1165), 2b (call_tool ~:903)
- `filing/worker_filing.py`: 4 (:510/:513), 6, 3
- `parse/worker_real_backend.py`: 4 (:604/:665), 5, 3
- `parse/runner.py`: 5 only
- `handlers/parse/sandbox_checks.py`: 4 (:472), 6
- Test infrastructure (`tests/conftest.py`, server-startup fixtures,
  `tests/filing_fakes.py`, the ~26 files that fake RESULT_JSON): 5
  (`filing_fakes`), then 3 (fake-runner adapter), then 9 (startup path). 9
  rebases onto 3's merge, so within wave 4, 9's test-infra edits start only
  after 3 has merged. 9's non-test work (dispatch.py, tool_definitions) can
  proceed earlier.

**Merge.** One PR per item into `main`. If D4 is accepted, the PR uses
`closes #N`. Items merge one at a time. Each merge is followed by a full mock
suite run on `main`.

**Working-tree hygiene.** The primary checkout holds unrelated uncommitted index
JSON changes under `src/flextoolsmcp/index/`. Worktrees are cut from `main`
HEAD, so they do not carry those changes. No agent may `git add -A`,
`git add .`, `git stash`, or `git checkout -- src/flextoolsmcp/index`. Stage
by explicit path only.

**Live-LCM serialization.** Live gates take exclusive access to the project.
Only one lane runs a live gate at a time. Lane A has priority because 1a
closes a confirmed bug.

## Gates

**Off write path (2a, 7, 8, 9, and 4 under D7(a)).** The steps run in this order:

1. lex-programmer writes the tests first, then the change.
2. lex-verification and lex-qc run in parallel. Verification runs the full mock
   suite: `.venv\Scripts\python -m pytest -q -m "not requires_flex"`, plus
   `python scripts/validate_integrity.py server` for 9 and any item that
   touches tool definitions.
3. lex-lead approves.

**Write path (1a, 1b, 3, 5, 6, 2b, and 4 only under D7(b)).** The steps run in this order:

1. lex-programmer writes the tests first, then the change.
2. lex-verification runs the mock suite AND the live gate with
   `FLEXLIBS_REQUIRE_LIVE=1`, against Target, Sena 3, or a tempdir sandbox
   (constitution Principle II, unattended).
3. lex-qc, lex-domain, and (for 1b, 3, 5, 6) lex-author review in parallel.
4. lex-synthesis runs for 1b, 3, and 6.
5. lex-lead approves.

Named live suites. T004 confirms each of these covers the code path it gates.
Where none does, writing one is a prerequisite task:

| item | live suite |
|---|---|
| 1a, 1b, 2b | `tests/test_issue92_write_path_e2e.py` (drives the real `flextools_run_module` handler: set a gloss, reopen, assert). Also `tests/test_issue130_facade_receiver_write_gate.py`. |
| 3 | all of the above, plus a scan run, plus the filing live and parse live suites below. 3 changes project-open in all four runners. |
| 4, 5, 6 | `tests/test_parse_live.py`, `test_parse_live_cp3.py`, `test_parse_live_cp4.py`, `test_parse_live_cp5.py`. T004 names which of them exercises a filing WRITE. |

**Characterization before refactor.** 1b, 3, 5, 6 and 8 each start with a test
that pins current behaviour at the new seam, and land it green on `main` first.
For 1b this is the 1a parity test, extended to every gate. For 3 it is a golden
RESULT_JSON from each of the four runners.

## Per-candidate scope

**1a preflight-parity.** First, write a parity test: for each gate run_module
enforces, the same code plus `write_enabled` gives validate_only a failing
`checks[]` entry. Today the test fails on the three hard blocks above. The
getall advisory gets a non-failing `checks[]` entry. Then add those detectors
to `_build_validate_only_checks`, matching run_module's `write_enabled` gating
and severity exactly. Out of scope: any restructuring. That is 1b.

**1b preflight-module.** Create a new module, e.g. `server/preflight/`. Its
interface: `(code, code_tree, write_enabled, api_mode, session_state, api_idx)`
in, an ordered list of findings out, using one finding shape. Severity
decides reject or warn. `certify_script_readonly` is computed once per code
tree (today ~7 times). run_module maps findings to rejections plus its
side-effecting extras (auto-discovery recording, auto-fix). validate_only maps
the same findings to `checks[]`. validators.py splits along the gate seams.
**Must preserve:** gate order, every `error_code`, the `# --- Gate N ---`
labels shared with `tests/evals/preflight_runner.py`, and the side-effect-free
guarantee of validate_only (issue #49).

**2a envelope-dedupe.** Delete `handlers/api.py:392`. Route api.py through
`response_utils.build_response_with_context`. Add a test that calls each
doc-lookup tool through `call_tool` and validates the real output against
TOOL-CONTRACT (`_contract`, `status`). Doc tools gain a `_contract` field,
which is additive.

**2b envelope-single.** Handlers return data or a typed failure. call_tool
stamps the envelope once and stops re-parsing JSON. Migrate the ~25
`error_response` call sites in execution.py and `_finalize_run_module_response`.
TOOL-CONTRACT stays at 1.x and the dual-emit nested `error` stays.

**3 runner-module.** Move the runner template (~execution.py:5297-5986) and the
scan template (~:6953-7213) into an importable module that the subprocess
runs. It contains one project-open rule (OpenProject plus the `ui=` fallback,
the per-operation-uow capability probe from #144, and `undoable` selection),
SimpleReporter, refresh-from-disk, and the RESULT_JSON protocol. The filing
worker (~:403) and the parse worker (~:243) use the same open. Tests get one
fake-runner adapter at the `run_script_async` seam, replacing ~26 files that
fake the marker string. **Highest-risk item.** It needs a design pass before
any code.

**4 wordform-identity.** Under D7 option (a), the default, #4 is off the
write path. Add one function in the parse package, e.g.
`parse/wordform.py`, and route all 11 sites through it. Move the duplicate
`_nfc` / `_now_iso` helpers there too. The whitespace behaviour at the 4
NFC-only sites (record.py:825, sandbox/classify.py:168, sandbox/store.py:497,
handlers/parse/sandbox_checks.py:472) waits on D2.

**5 parse-worker-seam.** Write a Protocol for what ParseWorkerClient,
FilingWorkerClient, SandboxClient, and the `tests/filing_fakes.py` fakes
already share. Remove the `getattr pid / worker_pid` fallbacks and the private
`_dispatch` override. `start_run`'s ~20 kwargs become one run-mode object per
mode. try_word's morph resolution goes through the runner, not `runner.pool`.
Fakes are checked against the Protocol.

**6 filing-orchestration.** The filing package gets one entry point that owns
the sequence: gate, preview, plan, claim, observe, run. `_handle_filing_request`
(~handlers/parse/filing.py:454, ~380 lines) shrinks to translating arguments and
results. The sandbox `_SandboxPlan` step chain gets the same treatment. Exit
criteria: the ~15 `raising=False` monkeypatches in `test_sandbox_handler.py` are
gone, and role registration no longer depends on import order.

**7 library-registry.** One module owns: name, prefix, index dir, version
detect, file choice, and bridge file. server.py APIIndex.load,
`_library_key_for_prefix`, refresh.py, versioning.py, archive_old_versions.py,
diagnostic_health `_LIBRARY_SPECS` (~:110, and the import cycle it exists to
dodge), api.py API_MODE_CONFIG, and equivalence `_get_bridge` all ask it. First
verify (T003) the two unconfirmed claims: that nav-graph and reverse-mapping
always load the latest version, and that refreshes overlap.

**8 recipe-catalogue.** The 24 inline dict recipes become recipe files.
`recipe_files` stays as the format module. One catalogue owns shipped and local
recipes, one ranker, and list rows. The three matchers become one. The
search_by_capability response gets one recipe answer, with the old fields kept
as deprecated aliases if TOOL-CONTRACT requires it. Tests swap only
`FLEXTOOLSMCP_RECIPE_DIR`.

**9 tool-registry.** Each tool definition carries its handler, and dispatch.py
is deleted. Tests start the server through the same path as `main()`, and
`kernel.initialize_kernel` either becomes that path or is deleted.
`validate_integrity.py server` must stay green, and USAGE.md stays the tool list.

## Skill slots (pending D0)

The crew's agents are fixed. The open question is which skills each slot
loads. The installed candidates are below. lex-lead records the user's choice
here and threads it into every dispatch prompt.

| slot | applies to | installed candidates |
|---|---|---|
| decision interrogation | D1-D6, plus the interface of 1b / 3 / 5 / 6 | `grilling`, `grill-me`, `grill-with-docs` |
| interface design | 1b, 3, 5, 6, 8 (deep-module interfaces) | `codebase-design` (design-it-twice), `improve-codebase-architecture`, `domain-modeling` |
| implementation | every item | `tdd`, `implement` |
| review | alongside lex-qc on every item | `code-review` |
| issue filing | D4 | `to-issues` |
| bug diagnosis | if a live gate fails | `diagnosing-bugs` |

## Decisions

- **D0 (BLOCKER).** Which skill fills each slot above.
- **D1.** Ship 1a, the minimal parity fix, ahead of 1b? Recommended: yes. 1a
  closes the false pass cheaply, and its test is 1b's safety net.
- **D2.** #4 whitespace rule at the persisted sites. Recommended: decide after
  T002. If stored corpora or run records can hold padded forms, strip at
  comparison time and do not rewrite stored data (no migration).
- **D3.** #9 is marked "Speculative" in the review. Keep it in wave 4, or drop
  it? Recommended: keep. It is cheap, and it puts tests on the real startup path.
- **D4.** Open one GitHub issue per item (via `to-issues` or by hand), so each
  PR can `closes #N`? Recommended: yes.
- **D5.** Accept the three-lane parallelism, or run strictly one item at a
  time? Recommended: three lanes, with live gates serialized.
- **D7.** Keep #4 off the write path? The two filing-worker sites
  (`filing/worker_filing.py:510/:513`) already strip.
  - (a) **Recommended.** #4 leaves those two sites alone, and #6 (or #3)
    routes them through the shared rule when it next touches that file. #4
    stays cheap, with an off-path gate.
  - (b) #4 migrates all 11 sites, and takes the write-path gate plus the live
    filing suite.
- **D6.** #8 changes the search_by_capability response (four recipe fields
  become one). Is a deprecation window needed under TOOL-CONTRACT? Recommended:
  keep the old fields as aliases until `tool-responses/2.0`.

## Recommended start (once D0 is answered)

1. Run Wave 0, read-only scoping (T001-T005), in parallel. It does NOT depend
   on D0: re-invoking lex-lead dispatches it immediately, and it can run while
   D0-D7 are being settled. Only Wave 1 and later wait for D0.
2. Wave 1: **1a, 2a and 4 in parallel**, one per lane. 1a goes first in the
   live-gate queue.
