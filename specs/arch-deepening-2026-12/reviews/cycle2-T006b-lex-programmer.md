# Cycle 2 T006b - Lane B scoping (read-only), HEAD cdf1c83

## #8 recipe-catalogue: STILL REAL (scope-corrected)

Evidence:
- Inline recipes: 24 dict entries in `CURATED_RECIPES @ src/flextoolsmcp/curated_recipes.py:45` (top-level package, NOT server/). 44 recipe files already in `src/flextoolsmcp/recipe_library/`. They are merged at import: `merge_recipes(...) @ curated_recipes.py:662` (calls `recipe_files.load_recipe_library/merge_recipes @ recipe_files.py:384/418`). So the file format and a partial migration already exist; the 24 inline dicts remain.
- Lease correction: the CAMPAIGN scope names server/recipes.py but not curated_recipes.py; add it.
- Matchers/rankers (server/recipes.py, 913 lines). There are still three matcher paths plus a fourth for write-gating:
  1. Ranker (IDF + weights): `rank_recipes @ server/recipes.py:286` (`_score_one :225`, `_all_ranked_recipes :268`, `compute_idf :201`); consumed by `search_recipes :373` (emits `to_compact_row :338` / `to_full_row :357`) and by `handle_list_recipes @ server/handlers/catalog.py:363` (rank call at ~:416).
  2. Boolean word matcher: `_recipe_matches_query :412` -> `find_recipe_for_search :429` (search top-hit nested recipe) and `find_recipes_for_examples :455` (`handle_find_examples` @ api.py ~1894).
  3. Threshold recommender: `recommend_recipe :603` (RECOMMEND_* consts :509-515), plus `closest_recipes :561` / `closest_recipes_step :585` (failure hints, execution.py:1300-1303) and `recipe_hint_for_run :889`.
  4. Code-overlap matcher for discovery gate (#380): `code_is_from_recipe :667`, `existing_source_discovery_assessment :765`. Not a query matcher; leave out of the "three become one" merge but it shares `_iter_known_recipes :687` / `_known_recipes_with_origin :710`, so it must be re-pointed.
- Local recipes: `server/local_recipes.py` (1228 lines): `load_local_recipes :971`, `capture :806`, `get_recipe_dir :71`, injected into ranking via `set_local_recipe_provider @ recipes.py:82`. Handlers also read local rows directly (api.py ~118-122, 1691, 1857, 1905). So "one catalogue" must absorb those call sites.
- Row shapes: `to_compact_row`/`to_full_row` (list/search), `find_recipe_for_search` full dict, `recommend_recipe` {id,intent,params,requires_write,how_to_run}, and the find_examples ad-hoc `{**rec}` merge (api.py:1922). Still 3+ shapes.
- Delta since c1c751f: #377/#380/#408/#447 added the discovery-gate code (item 4), which enlarges the surface, does not fix it.

search_by_capability recipe fields today (`handle_search_by_capability @ server/handlers/api.py:1421`):
- `results[0]["recipe"]` (legacy nested, from `find_recipe_for_search`, api.py:1673-1675)
- `recommended_recipe` (top-level, conditional, from `recommend_recipe`, api.py:1708-1716; KEY_RECOMMENDED_RECIPE)
- `recipes`, `recipes_count`, `recipes_ambiguous`, optional `recipes_hint` (from `search_recipes`, api.py:1694-1736)
- `worked_examples*` (separate concept, not recipes).
- Pinned in output schema: `SearchByCapabilitySuccess @ server/response_models.py:~229-261` (recipes, recipes_count, recipes_ambiguous, recommended_recipe, recipes_hint). A D6 single-answer change needs this model + docs/TOOL-CONTRACT.md + tool description text (tool_definitions.py:233, 346) updated.
- Env var: `FLEXTOOLSMCP_RECIPE_DIR` is read in `local_recipes.py` and used by 8 test files (test_issue335_surface_recipes, test_list_recipes, test_local_recipes, test_local_recipe_capture, test_recipe_cli, test_recipe_search, test_tool_poisoning_regression, test_tool_search). Many tests may also monkeypatch `set_local_recipe_provider`; check before narrowing "tests swap only RECIPE_DIR".

## #9 tool-registry: STILL REAL (not fixed by #373)

Evidence:
- #373's structure did not bind handlers: `ToolDef @ tool_definitions.py:63` has only name/description/input_model/annotations/output_model (ctor :66-73); `TOOLS: dict[str, ToolDef] @ :151` (32 tools). `server.json` (registry manifest) carries package/env-var metadata and no handler binding. `structured output` is `derive_structured_content @ server.py:897` plus output_model wiring; unrelated to handler binding.
- dispatch.py (541 lines) organisation: 32 `TOOL_*` name constants (:74-136), `ALL_TOOL_NAMES :139`, `_handler_map :174`, two dual-mode import functions `_import_package_handlers :245` / `_import_script_handlers :327` / `_import_handlers :409` (duplicated ~80-line lists of handlers), module-level `handle_*` rebinding (:~420-480), `DISPATCH_ROUTES` dict name -> (handler, InputModel) at ~:485-520, `get_tool_handler :527`, `get_all_tool_names :539`. Models are imported in dispatch.py and again in tool_definitions.py, so the input_model pairing is duplicated: that is the seam to fold.
- Consumers: `call_tool @ server.py:1015` uses `get_tool_handler` (imports at server.py:87/110; lookup at :1133); `list_tools @ server.py:963` uses TOOLS. 10 test files reference dispatch/get_tool_handler/DISPATCH_ROUTES. `tool_definitions.py:146` comment cites dispatch.ALL_TOOL_NAMES as the authoritative set; `tests/test_tool_poisoning_regression.py` T1/T8 pin it.
- Server start paths: production `main() @ server.py:1460` (loads APIIndex, `set_api_index`, `init_operations_logger`, stale-lock sweep, backup prune...; server wiring at server.py:~1440-1456 via `make_call_tool_handler :1358` / `make_list_tools_handler :1313`). Tests instead use `kernel.initialize_kernel @ server/kernel.py:808` (sets logger, PatternTracker, creates `Server("flextools-mcp")`, loads indexes; exported in server/__init__.py:63,270). Callers in tests: test_curated_deprecations:420, test_issue10_session_persistence:165, test_issue174:48, test_issue311:118, test_issue53_cold_start:280, test_issue85:70, test_issue86:62, test_issue92_write_path_e2e, test_mcp_tools (11 files). A further 13 test files import `call_tool` directly. conftest.py has no server-start fixture (only `reset_session_state :165`, parse-runner reset :150). So the "same path as main()" goal needs a new shared startup function plus conftest fixture; main() currently has no extractable bootstrap.
- validate_integrity: `check_server_tools :203` (parses tool_definitions; also reads execution.py at :398) and `check_server_internal_consistency :394`, `cmd_server :618`. Must be checked against a decorator/registry-style definition if ToolDef gains a handler field (AST/regex checks may break).
- Circularity hazard: tool_definitions importing handlers (to carry them) while handlers import models/kernel; dispatch currently isolates this. Dual-mode import (package vs script) must be kept or collapsed deliberately.

## Refreshed anchors / revised file leases

Lane B leases (CAMPAIGN should add the starred files):
- #8: `server/recipes.py`, `server/local_recipes.py`, `recipe_files.py`, *`curated_recipes.py`, *`recipe_library/`, `server/handlers/api.py` (search_by_capability :1421-1750, find_examples :1850-1955 only), *`server/handlers/catalog.py` (handle_list_recipes :363), *`server/handlers/execution.py` (closest_recipes use :1300-1352), *`server/response_models.py` (SearchByCapabilitySuccess), `docs/TOOL-CONTRACT.md`, 8 recipe tests.
- #9: `server/tool_definitions.py`, `server/dispatch.py` (delete), `server.py` (call_tool :1015-1170, main :1460, imports :87/:110), `server/kernel.py` (initialize_kernel :808), `server/__init__.py` (:63,:270), `tests/conftest.py`, 11 initialize_kernel tests + 10 dispatch-referencing tests, `scripts/validate_integrity.py`, USAGE.md.
- Conflict: both lanes touch `api.py` (different regions: #8 owns search_by_capability/find_examples; #9 touches none unless handler binding adds decorators to handle_* functions, which would touch every handlers/*.py). Recommend #9 use a registry table in tool_definitions (no handler-file edits) or sequence #9 after #8. Both touch `server.py` only if #8 changes nothing there; #8 should NOT edit server.py.
- `handlers/execution.py`, `parse/runner.py`, large files: read by offset only (read_guard).
