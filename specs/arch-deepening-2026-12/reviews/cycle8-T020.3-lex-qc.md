# QC report: T020.3, item 2a (cycle 8)

The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

**Score: 88/100. Verdict: APPROVE.** Only P2 notes; no P0 or P1.

**Gate 1 (pattern audit):** not re-checked from the artifact.
- The fix has one shape: a success dict that lacks `status`.
- The three branches in api.py are fixed consistently.
- The sibling sweep is itself the success-path test, covering all 17 read tools.

**Gate 2 (live LCM):** N/A.
- The tests need no FieldWorks.
- The handler change adds a dict key on an index-lookup tool, not an LCM write.

## Verified OK

**The fix is local.**
- `status: "ok"` is set explicitly at api.py:1980, 2012 and 2045.
- `build_response_with_context` (response_utils.py:153-167) only does `setdefault("_contract")`. There is no central status default.

**An unclassified tool fails the sweep.**
- `classification_problems` reports unclassified, overlapping and stale tool names (tests/test_envelope_sweep.py:254-262).
- A self-test registers a real dummy tool (:366).

**The index is isolated.**
- The index copy is session-scoped, and teardown checks its sha256 fingerprint (:183-190).
- The module-scoped env var and session state are restored afterwards.
- Kernel `api_index` is pinned with monkeypatch.
- The index load is fingerprinted. Semantic search loads its model lazily (server.py:255), so stubbing it is sound.

**Home is isolated.**
- HOME, USERPROFILE and LOG_DIR are redirected.
- The home tripwire skips `logs` and `hf` (:426-449).
- The real `~/.flextoolsmcp` is guarded: a write there would fail the module.

**Structured output.**
- The test compares `result.structured_content` with `json.loads(content[0].text)` through the real adapter (:570).
- `test_structured_cases_cover_every_structured_output_tool` (:552) ties the cases to `STRUCTURED_OUTPUT_TOOLS`.

**Re-emit tests.**
- Both use spies that assert exactly one call, and compare the site's output with the client's result.
- Duplicate keys are caught by an `object_pairs_hook` parser, which has its own self-test.

## P2

1. **Import-time paths escape the HOME patch** (tests/test_envelope_sweep.py:473-488). The docstring admits that some modules bind `~/.flextoolsmcp` at import time, so redirecting HOME does not cover them. The tripwire only detects a write after the fact, and it starts on first use. The claim that those tools only read is unproven. Acceptable, but note it.
2. **The tripwire checks size and mtime, not content** (:433-441). A same-size rewrite within mtime granularity would be missed. The real HF cache at `~/.cache/flextoolsmcp` is also unguarded; it is safe only because semantic search is stubbed.
3. **Exclusions are justified per group, not per tool** (:70-75, :546). The reasoning holds: each excluded tool writes, spawns or needs a project. But `start`, `start_module` and `try_word` are not argued individually. `run_module` is covered only by a golden replay (:548), which is not a real success envelope.
4. **The "found" branch depends on the shipped index** (:526-529). It relies on "Gloss" being in the shipped index. If the index changes, the test fails with a `parsed` dump instead of a clear message. Minor.
5. **Thin error-path coverage** (:338-340, :351). The error sweep checks only `invalid_input` for tools with parameters. The uninitialized-session test is silently skipped for `list_categories` (:350).
6. **Tripwire failures name no culprit** (:401). The stat tripwire fails only at module teardown, so the failure is attributed to the last test, and its message does not say which test caused the write.

## Over-mocking

Moderate and justified. The re-emit tests stub six `_sandbox_*` steps (:687-690), which couples them somewhat to the handler's internals.
