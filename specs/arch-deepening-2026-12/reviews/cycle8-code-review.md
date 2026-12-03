# Cycle 8 /code-review: item 2a (#478, #479, #480)

**Range:** `git diff 743581d HEAD -- src tests`

**Commits:**
- 8d5a105 (#478)
- d45840d (#479)
- 2d78609 (#480, the resolve_property status fix)

**How the review ran:** the main session ran the two axes as parallel sub-agents.
- **Standards:** checked against CONTRIBUTING.md, CLAUDE.md, docs/TOOL-CONTRACT.md and the Fowler smell baseline.
- **Spec:** checked against issues #478-#480 and CAMPAIGN.md "2a envelope-conformance".

Each finding is tagged with the main session's triage: P1 means fix before approval, P2 means follow-up. The two axes are reported separately and not reranked.

## Standards

### Hard violations

None that block.
- The CHANGELOG has an entry for #480.
- No resolve_property golden file exists, so CONTRIBUTING rule 3 (golden regeneration) does not apply.
- The api.py hunk adds `KEY_STATUS: "ok"` three times, which matches the TOOL-CONTRACT success envelope.

**[P2] Missing docstrings on four public test helpers.** `assert_unchanged`, `classification_problems`, `assert_error_envelope` and `call` (lines 170, 254, 286, 296) have none. CONTRIBUTING's "docstrings on public functions" rule binds only loosely on test helpers.

### Judgement calls (tests/test_envelope_sweep.py)

1. **[P2] Mysterious Name: misleading failure message.** `assert_unchanged` hard-codes "src/flextoolsmcp/index/ changed during the test session". `home_tripwire` (:449) and `loaded_index` (:467) reuse it, so a failure there names the wrong directory. Fix: pass a label in.
2. **[P2] Duplicated Code.**
   - `_load_server_module` is now the third copy, after test_issue243 and test_issue89. It belongs in conftest.
   - The success-envelope assertions at :506-509 and :527-529 repeat one shape. Extract `assert_success_envelope`, mirroring `assert_error_envelope`.
   - `STRUCTURED_CASES` re-types two `SUCCESS_ARGS` entries instead of referencing them.
3. **[P2] Message Chains.** `route[0].__globals__["api_index_or_error"].__globals__` (:331) and `monkeypatch.setitem` on handler globals (:687-705) both depend on handler internals.
4. **[P2] Line numbers in docstrings will go stale.** The docstrings cite `sandbox_checks.py:244` and `sandbox.py:621`. Cite the symbol names instead.
5. **[P2] Redundant asserts.**
   - `status in ALLOWED_STATUS` is always followed by an exact `== "error"` or `== "ok"` check (:288-289, :507-508).
   - `rsplit(...)[-1] == "kernel"` is implied by `endswith("server.kernel")`.
6. **[P2] Divergent Change (mild).** One 732-line module covers classification, the error sweep, the success sweep, structured output and the re-emit sites.

### Test hygiene

- **Leaks: sound.**
  - MonkeyPatch contexts are used throughout.
  - The session_state deepcopy is restored in `finally`.
  - The dummy tool is unregistered.
  - `REAL_HOME_DATA` is resolved before the HOME override.
  - One residual: loading server.py by path leaves `server.*` dual-import modules in `sys.modules`. The issue243 tests share this pattern; it is not new.
- **Teardown asserts: fine.** pytest reports fixture-teardown failures as separate errors, so they don't mask the primary failure.
- **[P1] Flakiness: `home_tripwire` can blame this test for another process's write.** It compares (size, mtime_ns) across the real `~/.flextoolsmcp`. If a live MCP server is running on the same machine, as it usually is in this workspace, that server can write config, recipes or backups during the run, and the tripwire blames this test. Fix: scope the check to the files the tools under test could touch.
- **[P2] Runtime.**
  - The module sha256-hashes about 115 MB four times (roughly 460 MB of hashing in total).
  - `stat_fingerprint` `rglob`s all of `~/.flextoolsmcp` and skips `hf` and `logs` only after the walk. Prune those directories during the walk instead.
- **Shebang.** `python3` goes against the CLAUDE.md rule, but 299 of the 344 test files use it. It follows existing convention, so no action.

## Spec

The binding decisions hold.
- **Production code:** the only src change is the #480 handler-local fix on all three branches; `build_response_with_context` is unchanged.
- **Isolated index:** it uses `FLEXTOOLSMCP_INDEX_DIR`.
- **Tool classification:** classification runs against `list_tools()`, and a dummy-tool self-test shows that an unclassified tool fails.
- **Paths:**
  - every tool gets the error path;
  - the project-bound tools are error-path only;
  - both re-emit sites are reached through `call_tool`.
- **Existing tests:** the four partial test files have no diff.

### (a) Missing or partial

1. **[P2] The tripwire takes its fingerprint lazily.** The spec says it "fingerprints ... at session start". The fixture actually fingerprints when this module first requests it, so a test that runs earlier and rewrites the index changes the baseline undetected. This is acceptable while 2a is the only user of the fixture. The docstring should say so.
2. **[P1] The nested `error` contents at the re-emit sites are unchecked.** The spec says "no duplicated or lost keys (... nested `error`)". `_assert_reemit` checks only `after["error"]["code"]`. `error_response` copies the extras into the nested object, and the test never checks that `next_step` or `json_path` survive there.
3. **[P2] Nothing pins the success set to the cold-start-safe tools.** No test asserts `SUCCESS_CHECKED <= COLD_START_SAFE_TOOLS`, so drift would go uncaught.

### (b) Scope creep (mild, all defensible)

- `test_uninitialized_session_gate_envelope`, a second full sweep through the session gate.
- The `home_tripwire` and `isolated_home` fixtures.
- Disabling semantic search, which means `search_by_capability` is checked on its keyword path only.

### (c) Implemented but questionable

1. **[P1] The duplicate-key check cannot fail on real output.** The envelope is `json.dumps` of a dict, so duplicate JSON keys are impossible, and the self-test proves only that the parser works. The real risks are:
   - an extra clobbering a canonical key, which `error_response` already raises on;
   - a key lost from the nested object, as in (a)2.
2. **[P2] The run_module structured-output case checks the adapter, not run_module.** It feeds a golden capture through the real adapter rather than calling `call_tool`. That is consistent with "live success path out of scope", but it should be documented as an adapter check.
3. **[P2] Parametrization comes from the static sets, not the registry.** `_sweep_names()` returns `SUCCESS_CHECKED | ERROR_PATH_ONLY`. A new tool still fails the suite, but through the classification test, not through a missing sweep case.

## Summary

- **Standards:** 0 blocking hard violations, 1 minor hard violation, about 10 judgement calls. Worst: `home_tripwire` is flaky when a live MCP server shares `~/.flextoolsmcp`, and the misleading `assert_unchanged` label would point at the wrong directory.
- **Spec:** 3 partial, 3 creep, 3 questionable. Worst: the re-emit tests' duplicate-key check cannot fail, while the real risk, extras lost from the nested `error` object, is unchecked.
