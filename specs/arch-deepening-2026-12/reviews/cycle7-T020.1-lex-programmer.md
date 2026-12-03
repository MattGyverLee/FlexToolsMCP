# Cycle 7 T020.1 (#478, item 2a) - lex-programmer

Commit: 8d5a105 (pushed to origin main). Files: tests/test_envelope_sweep.py only. No src/ edits; conftest.py untouched.

**Real call_tool:** server.py `call_tool(name, args)` awaited directly on a fresh server.py load (issue243/89 harness). The SDK path (`make_call_tool_handler`) runs jsonschema first and returns non-envelope `isError` "Input validation error: ..." before call_tool; that layer is outside the envelope contract.

**Rule-2 findings:** `FLEXTOOLSMCP_INDEX_DIR` is read per call in file_utils.get_index_dir; refresh.py, kernel, server, diagnostic_health all resolve through it at run time. Auto-refresh subprocesses use `env=dict(os.environ, ...)` so the override propagates. Bypasses for item 7 (not reached by the sweep): flexicon_analyzer.py:2683 (default read path in-tree), curated_deprecations.py:526 (CLI argparse default), diagnostic_health.py:581 (display only). Caching: `kernel.api_index` is a process global, duplicated under both import spellings; sweep_env pins each to None (restored). `APIIndex.load` is never called (no refresh risk). session `configure()` does no file writes.

**Leaks:** session-scoped copy + tripwire (sha256 per file + file list, teardown assert); module-scoped `pytest.MonkeyPatch.context()` for the env var and api_index; session_state deep-snapshotted per test and per module and restored. A real order failure was caught: `list_categories` first read the global index (failed in full suite), fixed by pinning the resolver's `get_api_index`.

**Classification:** 32 registered; SUCCESS_CHECKED = 0, ERROR_PATH_ONLY = 32. Strategies: missing required arg 16, invalid enum 2 (start, parse_sandbox), wrong type 13, zero-param 1. Only zero-param tool: `flextools_list_categories`; no schema sets additionalProperties:false so unknown args are ignored; it is checked via the real api_index_not_loaded branch under an induced unloaded index. One visible skip (list_categories in the uninitialized-gate test). Second sweep covers session_not_initialized for gated tools.

**Non-conformance:** none; all 32 conform.

**Deferred (not in #478 AC):** structured-output == text, sandbox canonical-key re-emit sites (sandbox.py:621, sandbox_checks.py:244).

**/tdd evidence:** self-tests (dummy unclassified tool, tripwire modified/added/removed, overlap/stale names) plus the real list_categories order failure.

**Numbers:** module 68 passed / 1 skipped, ~4 s (10 s cold). Full mock suite 5799 passed / 4 skipped / 120 deselected (= baseline + 68/+1). `git status --porcelain src/flextoolsmcp/index` empty. Full-suite run predated the final small edit (api_index pin, drift fix); re-ran module plus neighbours green.
