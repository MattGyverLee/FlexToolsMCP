# Cycle 2 T005 -- envelope-conformance baseline (read-only)

Anchors as of cdf1c83. Probe: in-process `call_tool` (scratch venv, mcp 2.3.0; repo has NO `.venv`, system python has mcp 1.27.0 and cannot import server.py). No project opened, no write_enabled, no live LCM. Script: scratchpad `probe.py`.

**Side effect (reported, reverted):** the probe's `APIIndex.load` auto-refreshed indexes (scratch venv has pyflexicon 4.13.1 vs repo 4.13.0). I reverted tracked `src/flextoolsmcp/index/**` with `git checkout --` and deleted the three untracked `*4.13.1.json` files. `git status` is back to the 4 pre-existing modified files + `reviews/`. Gitignored `index/archive/` may hold an extra archived copy (not inspected).

Legend: P-ok = success path probed; P-err = error path probed (invalid_input via bad args); S = static read. "nested" = dual-emit `error` object on failure. SC = structured output (#373).

| tool | how | _contract | status | nested error | SC | conforms |
|---|---|---|---|---|---|---|
| get_object_api | P-err (my arg guess was wrong); success S | Y | Y | Y | batch-1 (S) | Y |
| search_by_capability | P-ok + P-err | Y | Y | Y | batch-1 (S) | Y |
| get_navigation_path | P-err; ok S | Y | Y | Y | N | Y |
| find_examples | P-ok | Y | ok | n/a | N | Y |
| list_categories | P-ok | Y | ok | n/a | N | Y |
| list_entities_in_category | P-ok + P-err | Y | Y | Y | N | Y |
| list_projects | P-ok | Y | ok | n/a | N | Y |
| get_module_template | P-ok | Y | ok | n/a | N | Y |
| get_operation_logs | P-ok | Y | ok | n/a | N | Y |
| resolve_property | P-err; ok S | Y | Y | Y | N | Y |
| get_session_history | P-ok | Y | ok | n/a | N | Y |
| get_wrapper_dependencies | P-err; ok S | Y | Y | Y | N | Y |
| resolve_type | P-ok + P-err | Y | Y | Y | N | Y |
| list_skeletons | P-ok | Y | ok | n/a | N | Y |
| list_recipes | P-ok | Y | ok | n/a | N | Y |
| find_wrappers_for_lcm | P-err; ok S | Y | Y | Y | N | Y |
| parse_status / parse_log / parse_diff | P-err; ok S | Y | Y | Y | N | Y |
| unknown tool (`call_tool` gate) | P-err | Y | Y | Y | n/a | Y |
| run_module | S | Y (build_response_with_context, execution.py:1237,3237; error_response) | Y | Y | batch-1; validate_only/failed statuses attach nothing (server.py:912-921) | Y (static) |
| start, start_module, prepare_report | S | Y (handler uses build_response_with_context) | Y | Y | N | Y (static) |
| manage_config, refresh_indexes | S (not invoked) | Y (admin.py:787 pattern) | Y | Y | N | Y (static) |
| health, grammar_health, try_word | S | Y | Y | Y | N | Y (static) |
| parse_text, parse_cancel, parse_sandbox, parse_release | S | Y (parse/filing, sandbox use it) | Y | Y | N | Y (static) |

Notes: the "Y" for static rows is inferred from every handler module routing through `build_response_with_context` (response_utils.py:153) / `error_response` (response_utils.py:274); not executed. Caveats: sandbox.py:621 and sandbox_checks.py:244 strip canonical keys before re-wrapping (worth a targeted check). Several success-path probes used guessed argument names and fell into invalid_input; those success payloads are unobserved.

## (1) Non-conforming tools
None found among 19 probed paths + unknown_tool + bad-arg gates. Static rows: no counter-evidence, but unverified at runtime.

## (2) Existing real-`call_tool` contract tests
- `tests/test_issue89_handler_dispatch_envelope.py` -- real `call_tool`, patched exploding handler; asserts `_contract`, status, error_code, nested `error` (internal_error only).
- `tests/test_issue243_prehandler_dispatch_envelope.py` -- real `call_tool`, pre-handler errors.
- `tests/test_response_contract.py:983-1009` (`TestRecipeToolsKeysSuperset`) -- real `call_tool("flextools_search_by_capability")` but asserts key superset only, not the envelope.
- `tests/test_structured_output.py` -- mostly stub `call_tool_fn` + golden fixtures; `_real_validate_only_content` (line ~253) uses a real handler for one case.
None sweeps all tools and asserts `_contract`/`status`/nested-error on real output. The golden fixtures + `ERROR_CODE_KEYS`-style tables (test_response_contract.py:161-217) test constructors, not dispatched output.

## (3) Verdict for 2a: test-only
No behavioral gap: the envelope holds on every observed path. What is missing is a parametrized test that drives real `call_tool` for all registered tools (error path via bad args, success path for cold-start-safe read tools) and asserts the contract. Not "retire" (no sweep test exists); not "still real" (no defect).

## (4) #373 and 2b ("call_tool stamps the envelope once")
- Structured output is NOT built in `call_tool`. It is derived in the adapter: `derive_structured_content` @ server.py:897, invoked in `_on_call_tool` @ server.py:1435, from the FINAL text (after the `_session_note` rewrite), for the 3-tool `STRUCTURED_OUTPUT_TOOLS` set (server.py:890). Text bytes stay byte-identical (golden-tested in test_structured_output.py).
- `call_tool` already re-parses handler JSON: `json.loads(result[0].text)` + re-dump to inject `_session_note` (server.py:1197-1200), again for log error-code extraction (server.py:1214), and `log_parse_op` takes `result`. So a parse already exists; a parse-and-stamp step would add no new class of cost.
- But stamping is currently per-handler (`build_response_with_context`, ~100 call sites across 17 modules); `call_tool` itself stamps only its own errors via `error_response` (1115,1137,1151,1182). Centralizing would re-serialize every payload (indent=2, ensure_ascii=False) and must preserve text byte-identity and the `data.setdefault` no-overwrite semantics (test_response_contract.py:147), plus ephemeral notices/`session_context`, which depend on `include_session`. Recommend 2b keep handler stamping as-is or move to a single parse/stamp/serialize that feeds both text and `derive_structured_content` (parse once, reuse), guarded by the 2a sweep test first.
