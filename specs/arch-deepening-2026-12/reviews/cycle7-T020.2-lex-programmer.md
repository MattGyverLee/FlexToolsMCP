# Cycle 7 T020.2 (#479, item 2a part 2) - lex-programmer

**Commit: NONE. Stopped before committing.** The success check found a production non-conformance, left red per the hard rules. Only tests/test_envelope_sweep.py is modified (uncommitted). No src/ edits.

## Non-conformance
`flextools_resolve_property` success payload has `_contract` but NO `status` key (found and not-found both: `{"property_name", "found", "message", "suggestions", "_contract", "session_context"}`). Test: `test_valid_arguments_return_conforming_success_envelope[flextools_resolve_property]`. All other 16 success tools conform.

## SUCCESS_CHECKED (17)
get_object_api, search_by_capability, get_navigation_path, find_examples, list_categories, list_entities_in_category, list_projects, get_module_template, get_operation_logs, resolve_property, get_session_history, get_wrapper_dependencies, resolve_type, list_skeletons, list_recipes, find_wrappers_for_lcm, health.
Exclusions (error-path only): start, start_module (start*); run_module, grammar_health, try_word, parse_* (need FieldWorks); prepare_report (writes ~/.flextoolsmcp/reports); manage_config (writes user config); refresh_indexes (refresh/spawn).

## Isolation
The API index is loaded once from the isolated copy, with semantic search stubbed off (otherwise a ~17 s embedding load and an HF cache write under the user's home). During success and re-emit tests HOME, USERPROFILE and FLEXTOOLSMCP_LOG_DIR point at tmp (monkeypatch, restored). Import-bound ~/.flextoolsmcp constants are read only. A stat tripwire over the real ~/.flextoolsmcp (minus logs/hf) guards the module. One unexplained one-off teardown ERROR appeared on the first run (not reproducible in 4 later runs and the full suite); possibly concurrent activity in the real home.

## Structured output
`srv.make_call_tool_handler(call_tool)` (the client adapter) -> `CallToolResult.structured_content == json.loads(content[0].text)`. get_object_api and search_by_capability use the real call_tool. run_module (needs a project) uses the golden success payload through the same adapter. A coverage test ties the cases to STRUCTURED_OUTPUT_TOOLS.

## Re-emit cases (via real call_tool, mock mode)
- `sandbox_checks._ensure_next_step` (:244): `common._resolve_project` stubbed to a no-next_step refusal. Proof: a spy wraps the site and saw 1 call, input without next_step, output equal to the client envelope.
- `sandbox._with_extra` (:621): earlier steps stubbed and store.load_corpus raising CorpusInvalid. Proof: a spy saw 1 call with extra == {json_path}.
Both assert no duplicate keys (object_pairs_hook, with a self-test showing plain loads hides them), no lost canonical keys, and that data fields and extras survive. Both pass.

## Numbers
Module: 93 passed, 1 skipped, 1 failed (resolve_property), about 7-15 s wall. Full mock suite: 5824 passed, 4 skipped, 1 failed (the same), 826 s. `git status --porcelain src/flextoolsmcp/index` empty.
