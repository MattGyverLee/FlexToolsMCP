# Cycle 2 T003 - library-registry (#7) + startup (#9 half) scoping (read-only, as of cdf1c83)

## 1. Unconfirmed claims

**nav-graph / reverse-mapping load LATEST regardless of detected version: CONFIRMED.**
- `_load_json_with_fallback` @ src/flextoolsmcp/server.py:526 calls `find_latest_versioned_api_file(index_dir, prefix)` (:541), then unversioned fallback (:550). No version parameter exists.
- Callers: `ensure_navigation_graph_loaded` @ server.py:~674 (prefix `navigation_graph_liblcm`), `ensure_casting_index_loaded` @ :~685 (`casting_index_liblcm`), `ensure_reverse_mapping_loaded` @ :~745 (`reverse_mapping_liblcm`). All pass no version, so a liblcm vX.Y can be paired with a nav graph for the newest file on disk. Contrast: liblcm/flexicon/flexlibs go via `_load_library_api_index` @ server.py:~393 (version-aware, with refresh); bridges via `APIIndex._load_lcm_bridge` @ server.py:707 (exact version, then latest).
- Not a regression: this predates the delta window; #373/#375 did not touch it.

**Overlapping refreshes: CONFIRMED, no lock anywhere.**
- grep for Lock/Semaphore/in-flight in server.py, refresh.py, server/versioning.py, server/handlers/admin.py: zero hits (only unrelated `FP_FileLockedError`).
- Guard in-process is `_REFRESH_ATTEMPTED` (plain `set`, server.py:~336) used by `_try_refresh_once` @ server.py:~393. It is check-then-add, non-atomic, and keyed per library. `APIIndex.load` runs three `_load_library_api_index` in a ThreadPoolExecutor(3) (server.py:~590-625). Each library has a distinct key, but each triggers `auto_refresh_missing_api_file` @ server.py:818, which spawns `refresh.py` as a subprocess that scans ALL libraries (comment: "always scans every available API"). So up to 3 concurrent full-refresh subprocesses writing the same index files are possible at cold start.
- The new tool: `handle_refresh_indexes` (admin.py:~1030-1140) runs `refresh_module.run_refresh(...)` via `asyncio.to_thread` with no guard, no check of `_REFRESH_ATTEMPTED`, no cross-process lock. Two tool calls, or tool + startup auto-refresh, or tool + CLI `python -m flextoolsmcp.refresh`, can overlap. Also `contextlib.redirect_stdout` in the worker thread is process-global, so concurrent runs mangle each other's captured logs. Writes use temp-then-versioned path (`refresh.py:310-330`), reducing but not removing corruption risk.
- After the tool succeeds it clears the discovery cache (`clear_file_discovery_cache`) but does NOT reload `api_index` (note text says server keeps serving loaded indexes).

## 2. Sites that re-derive prefix / index dir / version choice

Prefix literals ("liblcm_api"/"flexicon_api"/"flexlibs_api", bridges "flexicon_lcm_bridge"/"flexlibs_lcm_bridge"):
- `_library_key_for_prefix` @ server.py:339 (prefix -> key; default branch returns "flexlibs")
- `APIIndex.load` @ server.py:~590-625 (3 hard-coded tuples) plus `ensure_liblcm_loaded`/`ensure_flexlibs_stable_loaded` @ ~632-660 (duplicate literal tuples)
- `APIIndex._load_lcm_bridge` + `ensure_*_bridge_loaded` @ server.py:707-745 (prefix literals; "flexlibs_stable" vs "flexicon" tag derived via `prefix.startswith`)
- `get_installed_{liblcm,flexicon,flexlibs}_version` @ server.py:780/791/803 (wrap `detect_installed_library_version` @ server/versioning.py:79)
- `_LIBRARY_SPECS` @ server/handlers/diagnostic_health.py:122 (key, display_name, prefix, lib_subdir, detect_kwargs; comment at :115-120 says duplicated to dodge server.py <-> handlers cycle)
- `API_MODE_CONFIG` @ server/handlers/api.py:174 and `_MODE_SOURCES` (~:200): attr names flexicon/flexlibs_stable/liblcm (key vocabulary, not prefix)
- `_get_bridge` @ server/handlers/equivalence.py:85 (library string -> ensure_*_bridge_loaded; allowed set `("flexicon","flexlibs_stable")` at ~:137)
- `refresh_flexlibs_stable`/`refresh_flexicon`/`refresh_liblcm` + `get_versioned_output_path` @ refresh.py:97, 210 (`"python"`), 259/271 (`output_prefix`), 309/348 (`"liblcm"`, `liblcm_api` literals)
- `find_existing_versions` @ refresh.py:~115 (`{prefix}_v*.json`)
- `archive_old_versions.py` @ :36-100 (prefix inferred from filename, generic glob `*.json`); `main` @ :145 uses `get_index_dir`
- Other glob/prefix users: build_navigation_graph.py:380, build_casting_index.py:261 (`liblcm_api_v*.json`), build_element_types.py:419, curated_deprecations.py:482-492 (five literal globs), build_embeddings.py:52 (own `get_index_dir` shim), extract_patterns.py:461/479
- Index dir: `get_index_dir` defined 3x: file_utils.py:105 (canonical), server.py:767, server/kernel.py:794, plus build_embeddings.py:52 shim.
- Version/file choice: `find_versioned_api_file`/`find_latest_versioned_api_file`/`_find_versioned_files` @ server/versioning.py:~260-345; `_version_tuple` @ server.py:~362 duplicates version ordering vs `extract_version` @ versioning/archive_old_versions.py:36 (3 version-parse implementations).

## 3. What #373 / #375 changed in startup

- #373 (3121c8c): server.py +409 lines. MCP server now built at module level via inlined mcp 2.x adapters (`on_list_tools=make_list_tools_handler(...)`, server.py ~1455-1458); `main` @ server.py:1460 reads `.env`, calls `APIIndex.load`, `set_api_index`, `init_operations_logger`, lock sweep, backup prune, filing sweep, then `stdio_server`.
- #375 (2f9551f): added `flextools_refresh_indexes` and `run_refresh` @ refresh.py:~537 (shared step list; `_REFRESH_STEP_TOTAL = 11`). Startup path unchanged.
- `initialize_kernel` @ server/kernel.py:808: sets up logging, PatternTracker, creates a SECOND `Server("flextools-mcp")` into `kernel.mcp_server` (:831) which `main` never uses (production server is module-level in server.py), then `APIIndex.load` with a lazy circular import. `main` does NOT call `initialize_kernel`; it duplicates the load and instead calls `set_api_index` + `init_operations_logger` + sweeps. Tests (test_issue10, 53, 85, 174, 311, curated_deprecations:420) call `initialize_kernel()` then `set_api_index(APIIndex.load(...))` - i.e. a startup sequence that differs from `main()` (no .env load, no sweeps, no pattern-tracker parity, unused Server created). Net: two divergent startups; tests do not exercise main's path.

## 4. Verdicts

- **#7 library-registry: STILL REAL, scope slightly widened.** Not fixed by any commit in c1c751f..9b0ecd2 (only ImportError chaining #409/#410/#435). Add to scope: 3 `get_index_dir` copies, 3 version-parse implementations, curated_deprecations/build_* literal globs, nav/casting/reverse-mapping latest-only version policy (confirmed, needs an explicit policy decision), and #375 raising the stakes on missing refresh serialization (candidate seam: registry owns "refresh in progress" lock).
- **#9 startup half: STILL REAL, scope changed.** #373 moved Server construction to module level, making `kernel.initialize_kernel`'s Server creation dead weight and widening the divergence (main does more, tests call the stale path). Candidate: single `startup()` used by both main and tests; drop kernel's Server. Pure/safe seam, no LCM writes.
