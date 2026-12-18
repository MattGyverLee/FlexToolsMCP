#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Issue #478 (arch-deepening item 2a): response-envelope sweep over every tool.

What "real call_tool" means here
--------------------------------
``call_tool`` is ``server.py``'s ``async def call_tool(name, arguments)``
awaited DIRECTLY, on a freshly loaded ``server.py`` module (the same harness
as test_issue243 / test_issue89). It is the function the MCP request handler
delegates to, and it owns the session gate, the dispatch route lookup, the
Pydantic ``input_model(**arguments)`` validation and the ``error_response``
envelope. It is NOT the SDK request-handler path. That path
(``make_call_tool_handler``) runs ``jsonschema`` validation against the tool's
``inputSchema`` first and, on failure, returns ``isError`` with the plain
text ``Input validation error: ...`` -- deliberately NOT an envelope -- before
``call_tool`` is ever reached. So the envelope contract is exercised by
calling ``call_tool`` itself; the SDK pre-validation layer is outside the
envelope contract.

Isolation
---------
* ``isolated_index`` (session scope) copies ``src/flextoolsmcp/index`` to a
  temp dir once, and fingerprints the shipped index (content sha256 + file
  list). At teardown it fails if the shipped index changed (tripwire).
* ``sweep_env`` (module scope) points ``FLEXTOOLSMCP_INDEX_DIR`` at the copy
  for THIS module only and snapshots/restores the env var and the server
  session state, so nothing leaks into other tests (random order).
* Every sweep call fails argument validation (or the session gate) before any
  project open, FieldWorks/pythonnet load, refresh, worker spawn or user
  config write, so this module needs no FieldWorks and is not requires_flex.

Classification
--------------
Every REGISTERED tool (``TOOL_DEFINITIONS``, the source of ``list_tools``)
must be in exactly one of ``SUCCESS_CHECKED`` (cold-start-safe read tools,
also driven with VALID arguments, #479) or ``ERROR_PATH_ONLY``. Both sets get
the bad-argument sweep; only ``SUCCESS_CHECKED`` gets the success check.

#479 additions: success path, structured output == text JSON, and the two
parse_sandbox error re-emit sites. Isolation for those (see ``success_env``):
the API index is loaded from the isolated COPY with a disabled semantic
search (no embedding-model download into the user's HF cache); HOME and
USERPROFILE point at a tmp dir and FLEXTOOLSMCP_LOG_DIR at a tmp dir while a
success call runs; the module-level ``~/.flextoolsmcp`` constants bound at
import time (config.CONFIG_DIR/CONFIG_FILE, file_utils.USER_DATA_DIR,
backup.BACKUP_ROOT) are monkeypatched into the isolated home, so the real
home is out of reach; a stat tripwire over the real ``~/.flextoolsmcp``
(minus logs/old logs/hf) is only a backstop.
"""

import asyncio
import copy
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import _load_server_module
from flextoolsmcp.response_utils import CONTRACT_VERSION
from test_response_contract import ALL_ERROR_CODES

# Every documented rejection code (TOOL-CONTRACT.md / RejectionEnvelope), plus
# the three dispatch-layer codes (#243) that ALL_ERROR_CODES omits.
CONTRACT_ERROR_CODES = frozenset(code for code, _ in ALL_ERROR_CODES) | frozenset({
    "session_not_initialized",
    "unknown_tool",
    "invalid_input",
    "internal_error",
})

# Tests run in this module since a tripwire snapshot started (for failure attribution).
_TRIPWIRE_TEST_TRAIL: list[str] = []

REPO_ROOT = Path(__file__).resolve().parent.parent
SHIPPED_INDEX = REPO_ROOT / "src" / "flextoolsmcp" / "index"

# Allowed top-level `status` values per docs/TOOL-CONTRACT.md (success
# envelope "ok", error envelope "error").
ALLOWED_STATUS = frozenset({"ok", "error"})

# Success path checked (#479): every cold-start-safe READ tool that needs no
# FieldWorks project and writes/spawns/refreshes nothing. All other registered
# tools are ERROR_PATH_ONLY; see ERROR_PATH_ONLY_REASONS for why each is
# excluded (including flextools_start, flextools_start_module, flextools_try_word).
SUCCESS_CHECKED = frozenset({
    "flextools_get_object_api",
    "flextools_search_by_capability",
    "flextools_get_navigation_path",
    "flextools_find_examples",
    "flextools_list_categories",
    "flextools_list_entities_in_category",
    "flextools_list_projects",
    "flextools_get_module_template",
    "flextools_get_operation_logs",
    "flextools_resolve_property",
    "flextools_get_session_history",
    "flextools_get_wrapper_dependencies",
    "flextools_resolve_type",
    "flextools_list_skeletons",
    "flextools_list_recipes",
    "flextools_find_wrappers_for_lcm",
    "flextools_health",
})

# Valid arguments for each success-checked tool (values exist in the index).
SUCCESS_ARGS = {
    "flextools_get_object_api": {"object_type": "ILexEntry", "summary_only": True},
    "flextools_search_by_capability": {"query": "add a gloss to a sense"},
    "flextools_get_navigation_path": {"from_object": "ILexEntry", "to_object": "ILexSense"},
    "flextools_find_examples": {"method_name": "GetGloss"},
    "flextools_list_categories": {},
    "flextools_list_entities_in_category": {"category": "lexicon"},
    "flextools_list_projects": {},
    "flextools_get_module_template": {},
    "flextools_get_operation_logs": {},
    "flextools_resolve_property": {"property_name": "Gloss"},
    "flextools_get_session_history": {},
    "flextools_get_wrapper_dependencies": {"method": "AdhocProhibition.as_allomorph_prohibition"},
    "flextools_resolve_type": {"type_name": "ILexEntry"},
    "flextools_list_skeletons": {},
    "flextools_list_recipes": {},
    "flextools_find_wrappers_for_lcm": {"lcm_name": "ILexEntry"},
    "flextools_health": {},
}

# Error path only. Driven by bad arguments in the bad-argument sweep; the
# success-path check (#479) does not run on these tools. Reasons are spelled
# out in ERROR_PATH_ONLY_REASONS (issue #483).
ERROR_PATH_ONLY = frozenset({
    "flextools_start",
    "flextools_start_module",
    "flextools_run_module",
    "flextools_prepare_report",
    "flextools_manage_config",
    "flextools_refresh_indexes",
    "flextools_grammar_health",
    "flextools_try_word",
    "flextools_parse_status",
    "flextools_parse_log",
    "flextools_parse_diff",
    "flextools_parse_text",
    "flextools_parse_cancel",
    "flextools_parse_sandbox",
    "flextools_parse_release",
})

# Why each ERROR_PATH_ONLY tool is excluded from SUCCESS_CHECKED / the #479
# success envelope sweep (not cold-start-safe read-only, or side effects under
# ~/.flextoolsmcp / FieldWorks). Adding a tool to ERROR_PATH_ONLY requires a
# matching entry here; test_error_path_only_tools_have_documented_exclusion_reasons
# enforces that (#483).
ERROR_PATH_ONLY_REASONS: dict[str, str] = {
    "flextools_start": (
        "Initializes session state (write_enabled, discovery context, project "
        "hints); not a side-effect-free read despite cold-start eligibility."
    ),
    "flextools_start_module": (
        "Module-creation wizard; mutates session scaffolding and is not a "
        "single stable read against the loaded index."
    ),
    "flextools_run_module": (
        "Executes user code against a FieldWorks project; may write, spawn a "
        "worker, and load pythonnet."
    ),
    "flextools_prepare_report": (
        "Writes diagnostic artifacts under ~/.flextoolsmcp/reports."
    ),
    "flextools_manage_config": (
        "Reads and writes the user's ~/.flextoolsmcp config.json."
    ),
    "flextools_refresh_indexes": (
        "Regenerates API indexes (subprocess / file writes under the index dir)."
    ),
    "flextools_grammar_health": (
        "Opens the FieldWorks project read-only for grammar checks; needs a live "
        "project, not just the API index copy."
    ),
    "flextools_try_word": (
        "Opens the project in a parse worker and runs HermitCrab; needs "
        "FieldWorks and a resolved project_name."
    ),
    "flextools_parse_status": (
        "Parse batch status; requires an active parse run / worker for a project."
    ),
    "flextools_parse_log": (
        "Reads parse worker logs for a project-bound run_id."
    ),
    "flextools_parse_diff": (
        "Compares parse corpus output; ties to project-local parse state."
    ),
    "flextools_parse_text": (
        "Starts or continues a read-only parse batch (worker + project)."
    ),
    "flextools_parse_cancel": (
        "Cancels an in-flight parse run (worker / run_id lifecycle)."
    ),
    "flextools_parse_sandbox": (
        "Copies projects and writes under ~/.flextoolsmcp/parse/; may spawn "
        "external grammar tools (not index-only)."
    ),
    "flextools_parse_release": (
        "Releases a shared parse worker; process lifecycle side effect."
    ),
}

# Tools whose input model has no properties: no bad argument can fail them
# (driven into their genuine "index not loaded" error state instead).
ZERO_PARAM_TOOLS = frozenset({"flextools_list_categories"})

# ``parse_sandbox`` re-emit tests call into the handler, which imports
# ``flextoolsmcp.server.sandbox.store`` at runtime via ``_sandbox_store()``.
_SANDBOX_STORE_MODULE = "flextoolsmcp.server.sandbox.store"


def _sandbox_store_module_snapshot() -> tuple:
    """Return (was_loaded, module_or_none) for ``sandbox.store``."""
    if _SANDBOX_STORE_MODULE in sys.modules:
        return True, sys.modules[_SANDBOX_STORE_MODULE]
    return False, None


def _restore_sandbox_store_module(had_module: bool, saved_module) -> None:
    """Drop a sweep-time ``sandbox.store`` import unless it predated this module (#483)."""
    if had_module:
        if saved_module is not None:
            sys.modules[_SANDBOX_STORE_MODULE] = saved_module
        else:
            sys.modules.pop(_SANDBOX_STORE_MODULE, None)
    else:
        sys.modules.pop(_SANDBOX_STORE_MODULE, None)


# --------------------------------------------------------------------------
# Fingerprint / tripwire helpers (pure; exercised by the self-tests)
# --------------------------------------------------------------------------

def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint_dir(root: Path, stats_cache: dict | None = None) -> dict:
    """Map each file's posix relative path to its sha256 (content, not mtime).

    When ``stats_cache`` is passed, it is updated in place as
    ``rel_path -> (size, mtime_ns, digest)``. A later call with the same
    cache skips hashing files whose size and mtime are unchanged (#483 P2).
    """
    result = {}
    for path in sorted(Path(root).rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        st = path.stat()
        meta = (st.st_size, st.st_mtime_ns)
        if stats_cache is not None:
            cached = stats_cache.get(rel)
            if cached is not None and cached[:2] == meta:
                result[rel] = cached[2]
                continue
        digest = _sha256_file(path)
        result[rel] = digest
        if stats_cache is not None:
            stats_cache[rel] = (meta[0], meta[1], digest)
    return result


def diff_fingerprints(before: dict, after: dict) -> dict:
    """Return added / removed / modified file lists between two fingerprints."""
    return {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "modified": sorted(
            k for k in set(before) & set(after) if before[k] != after[k]
        ),
    }


def assert_unchanged(before: dict, after: dict, label: str) -> None:
    """Fail naming ``label`` (the directory being guarded) if the trees differ."""
    diff = diff_fingerprints(before, after)
    if any(diff.values()):
        trail = _TRIPWIRE_TEST_TRAIL[-15:]
        raise AssertionError(
            "%s changed during the test session: " % label
            + json.dumps({k: v[:10] for k, v in diff.items()})
            + (
                "; tests in this module since the guard opened (last %d): %s"
                % (len(trail), json.dumps(trail))
            )
        )


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _tripwire_record_test_nodeid(request):
    """Attribute filesystem tripwire failures to tests run in this module."""
    _TRIPWIRE_TEST_TRAIL.append(request.node.nodeid)
    yield


@pytest.fixture(scope="session")
def isolated_index(tmp_path_factory):
    """Session-scoped temp copy of the shipped index, plus the tripwire."""
    _TRIPWIRE_TEST_TRAIL.clear()
    shipped_stats: dict = {}
    before = fingerprint_dir(SHIPPED_INDEX, stats_cache=shipped_stats)
    copy_dir = tmp_path_factory.mktemp("envelope_sweep") / "index"
    shutil.copytree(SHIPPED_INDEX, copy_dir)
    yield copy_dir
    assert_unchanged(
        before,
        fingerprint_dir(SHIPPED_INDEX, stats_cache=shipped_stats),
        "src/flextoolsmcp/index/",
    )


def _kernel_modules() -> list:
    """Every distinct kernel module object (it is dual-imported)."""
    return list({
        id(m): m for n, m in list(sys.modules.items())
        if m is not None and n.rsplit(".", 1)[-1] == "kernel"
        and n.endswith("server.kernel") and hasattr(m, "api_index")
    }.values())


@pytest.fixture(scope="module")
def sweep_env(isolated_index):
    """Module-scoped: index override + session-state snapshot, both restored."""
    had_store, saved_store = _sandbox_store_module_snapshot()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("FLEXTOOLSMCP_INDEX_DIR", str(isolated_index))
        srv = _load_server_module()
        # The process-global API index may have been loaded from the SHIPPED
        # dir by an earlier test, under either import spelling of the kernel
        # module (dual-path). Pin every distinct kernel module object to
        # "unloaded" for this module; restored by the context. (Loading from
        # the copy instead risks the auto-refresh this module must not run.)
        for kernel in _kernel_modules():
            mp.setattr(kernel, "api_index", None)
        state = srv.session_state
        saved = copy.deepcopy(vars(state))
        try:
            yield srv
        finally:
            vars(state).clear()
            vars(state).update(saved)
            _restore_sandbox_store_module(had_store, saved_store)


@pytest.fixture()
def srv(sweep_env):
    """Per-test: restore the session state after each call (cold-start auto-init)."""
    state = sweep_env.session_state
    saved = copy.deepcopy(vars(state))
    try:
        yield sweep_env
    finally:
        vars(state).clear()
        vars(state).update(saved)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def registered_tool_names(srv) -> set:
    """Names from the server's registered tools (what list_tools advertises)."""
    return {t.name for t in asyncio.run(srv.list_tools())}


def classification_problems(registered: set, success: frozenset, error_only: frozenset) -> list:
    problems = []
    for name in sorted(registered - success - error_only):
        problems.append("registered tool not classified: %s" % name)
    for name in sorted(success & error_only):
        problems.append("tool in both sets: %s" % name)
    for name in sorted((success | error_only) - registered):
        problems.append("classified name is not registered: %s" % name)
    return problems


def bad_arguments(schema: dict) -> dict:
    """A deliberately invalid argument dict derived from the tool's schema.

    Missing required arg when any is required; else an invalid enum value,
    else a wrong-type value for the first declared property.
    """
    if schema.get("required"):
        return {}
    for key, spec in schema.get("properties", {}).items():
        types = {spec.get("type")} | {a.get("type") for a in spec.get("anyOf", [])}
        types -= {None, "null"}
        if spec.get("enum"):
            return {key: "__not_a_valid_choice__"}
        if "object" not in types:
            return {key: {"bad": 1}}
        if "string" not in types:
            return {key: "bad"}
        return {key: [1]}
    raise AssertionError("no property to get wrong")


def assert_error_envelope(parsed: dict, tool: str) -> None:
    assert parsed.get("_contract") == CONTRACT_VERSION, (tool, parsed.get("_contract"))
    assert parsed.get("status") in ALLOWED_STATUS, (tool, parsed.get("status"))
    assert parsed.get("status") == "error", (tool, "bad args must fail", parsed.get("status"))
    code = parsed.get("error_code")
    assert code, (tool, "flat error_code missing")
    assert code in CONTRACT_ERROR_CODES, (tool, code, "undocumented error_code")
    nested = parsed.get("error")
    assert isinstance(nested, dict), (tool, "nested error object missing")
    assert nested.get("code") == code, tool


def assert_success_envelope(parsed: dict, tool: str) -> None:
    assert parsed.get("_contract") == CONTRACT_VERSION, (tool, parsed.get("_contract"))
    assert parsed.get("status") in ALLOWED_STATUS, (tool, "status", parsed.get("status"))
    assert parsed.get("status") == "ok", (tool, parsed.get("status"), parsed.get("error_code"))
    assert "error_code" not in parsed and "error" not in parsed, tool


def call(srv, name, arguments):
    result = asyncio.run(srv.call_tool(name, arguments))
    assert result, name
    return json.loads(result[0].text)


def _handler_module(srv, tool: str):
    """The loaded handler function's module (script-mode or packaged)."""
    handler_fn, _ = srv.get_tool_handler(tool)
    return sys.modules[handler_fn.__module__]


def _api_index_module_for_tool(srv, tool: str):
    """Module object that owns ``get_api_index`` for ``api_index_or_error``."""
    handler_mod = _handler_module(srv, tool)
    resolver = handler_mod.api_index_or_error
    return sys.modules[resolver.__module__]


# --------------------------------------------------------------------------
# The sweep
# --------------------------------------------------------------------------

def test_every_registered_tool_is_classified_exactly_once(sweep_env):
    assert classification_problems(
        registered_tool_names(sweep_env), SUCCESS_CHECKED, ERROR_PATH_ONLY
    ) == []


def _sweep_names():
    # Parametrization ids come from the static classification; the test above
    # guarantees it equals the registered set.
    return sorted(SUCCESS_CHECKED | ERROR_PATH_ONLY)


@pytest.mark.parametrize("tool", _sweep_names())
def test_bad_arguments_return_conforming_error_envelope(srv, tool, monkeypatch):
    """Session initialized, so the call reaches Pydantic input validation."""
    srv.session_state.initialized = True
    tool_def = srv.TOOL_DEFINITIONS[tool]
    if tool in ZERO_PARAM_TOOLS:
        assert not tool_def.get_schema().get("properties")
        # No argument can fail it; use its genuine "index not loaded" state.
        # Pin get_api_index on the api handler module api_index_or_error uses,
        # so a process-wide index set by an earlier test cannot change the
        # outcome (#483: avoid chaining through handler __globals__).
        api_mod = _api_index_module_for_tool(srv, tool)
        monkeypatch.setattr(api_mod, "get_api_index", lambda: None)
        parsed = call(srv, tool, {})
        assert parsed.get("error_code") == "server_state_error", (tool, parsed.get("error_code"))
    else:
        args = bad_arguments(tool_def.get_schema())
        parsed = call(srv, tool, args)
        assert parsed.get("error_code") == "invalid_input", (tool, args, parsed.get("error_code"))
        assert parsed.get("tool") == tool
    assert_error_envelope(parsed, tool)


@pytest.mark.parametrize("tool", _sweep_names())
def test_uninitialized_session_gate_envelope(srv, tool):
    """Session NOT initialized: gated tools get session_not_initialized; the
    cold-start-safe ones auto-init and fall through to validation. Both are
    envelopes."""
    srv.session_state.initialized = False
    if tool in ZERO_PARAM_TOOLS:
        pytest.skip("zero-param tool: covered by the initialized-session sweep")
    parsed = call(srv, tool, bad_arguments(srv.TOOL_DEFINITIONS[tool].get_schema()))
    assert_error_envelope(parsed, tool)
    gated = (
        tool not in srv.COLD_START_SAFE_TOOLS
        and tool != "flextools_run_module"
        and tool not in srv._SESSION_INDEPENDENT_TOOLS
    )
    if gated:
        assert parsed["error_code"] == "session_not_initialized"


# Codes asserted by integration tests in this module (#483: not only
# ``invalid_input`` from the per-tool bad-argument sweep).
ERROR_PATH_CODES_IN_THIS_MODULE = frozenset({
    "invalid_input",
    "server_state_error",
    "session_not_initialized",
    "unknown_tool",
    "project_not_found",
    "parse_sandbox_refused",
})


def test_dispatch_unknown_tool_returns_documented_envelope(srv):
    """#483: exercise ``unknown_tool`` through the same call_tool harness."""
    srv.session_state.initialized = True
    parsed = call(srv, "flextools_nonexistent_tool_xyz", {})
    assert parsed.get("error_code") == "unknown_tool"
    assert parsed.get("tool") == "flextools_nonexistent_tool_xyz"
    assert_error_envelope(parsed, "flextools_nonexistent_tool_xyz")


def test_error_path_codes_in_this_module_are_documented():
    """#483: every rejection code this module pins must be in the contract set."""
    undocumented = ERROR_PATH_CODES_IN_THIS_MODULE - CONTRACT_ERROR_CODES
    assert not undocumented, undocumented
    assert ERROR_PATH_CODES_IN_THIS_MODULE - {"invalid_input"}


# --------------------------------------------------------------------------
# Self-tests
# --------------------------------------------------------------------------

def test_selftest_unclassified_dummy_tool_fails_classification(sweep_env):
    """A newly registered but unclassified tool must make the check fail."""
    registered = registered_tool_names(sweep_env)
    assert classification_problems(registered, SUCCESS_CHECKED, ERROR_PATH_ONLY) == []

    # Register a dummy tool for real: list_tools reads TOOL_DEFINITIONS.
    dummy = copy.copy(next(iter(sweep_env.TOOL_DEFINITIONS.values())))
    dummy.name = "flextools_dummy_unclassified"
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(sweep_env.TOOL_DEFINITIONS, dummy.name, dummy)
        with_dummy = registered_tool_names(sweep_env)
    assert dummy.name in with_dummy
    problems = classification_problems(with_dummy, SUCCESS_CHECKED, ERROR_PATH_ONLY)
    assert problems == ["registered tool not classified: flextools_dummy_unclassified"]
    assert dummy.name not in registered_tool_names(sweep_env)  # restored


def test_selftest_classification_detects_overlap_and_stale_names():
    registered = {"a", "b"}
    assert classification_problems(registered, frozenset({"a"}), frozenset({"a", "b"})) == [
        "tool in both sets: a"
    ]
    assert classification_problems(registered, frozenset(), frozenset({"a", "b", "gone"})) == [
        "classified name is not registered: gone"
    ]


def test_selftest_assert_error_envelope_rejects_unknown_error_code():
    bad = {
        "_contract": CONTRACT_VERSION,
        "status": "error",
        "error_code": "__not_a_contract_code__",
        "message": "m",
        "error": {"code": "__not_a_contract_code__"},
    }
    with pytest.raises(AssertionError, match="undocumented error_code"):
        assert_error_envelope(bad, "flextools_dummy")


def test_selftest_tripwire_failure_includes_recent_tests(tmp_path):
    root = tmp_path / "idx"
    root.mkdir()
    (root / "a.json").write_text("{}", encoding="utf-8")
    before = fingerprint_dir(root)
    _TRIPWIRE_TEST_TRAIL.clear()
    _TRIPWIRE_TEST_TRAIL.append("tests/test_envelope_sweep.py::sentinel")
    (root / "a.json").write_text('{"x": 1}', encoding="utf-8")
    with pytest.raises(AssertionError, match="sentinel"):
        assert_unchanged(before, fingerprint_dir(root), "the idx tree")


def test_selftest_fingerprint_dir_reuses_unchanged_files(tmp_path):
    root = tmp_path / "idx"
    root.mkdir()
    (root / "a.json").write_text("{}", encoding="utf-8")
    cache: dict = {}
    first = fingerprint_dir(root, stats_cache=cache)
    second = fingerprint_dir(root, stats_cache=cache)
    assert first == second
    assert len(cache) == 1


def test_selftest_tripwire_detects_change(tmp_path):
    root = tmp_path / "idx"
    (root / "sub").mkdir(parents=True)
    (root / "a.json").write_text("{}", encoding="utf-8")
    (root / "sub" / "b.json").write_text("[]", encoding="utf-8")
    before = fingerprint_dir(root)
    assert_unchanged(before, fingerprint_dir(root), "the idx tree")  # no change: silent

    (root / "a.json").write_text('{"x": 1}', encoding="utf-8")  # modified
    assert diff_fingerprints(before, fingerprint_dir(root))["modified"] == ["a.json"]
    with pytest.raises(AssertionError, match="the idx tree changed during the test session"):
        assert_unchanged(before, fingerprint_dir(root), "the idx tree")

    (root / "a.json").write_text("{}", encoding="utf-8")  # restored content
    (root / "new.json").write_text("1", encoding="utf-8")  # added
    assert diff_fingerprints(before, fingerprint_dir(root))["added"] == ["new.json"]
    (root / "new.json").unlink()
    (root / "sub" / "b.json").unlink()  # removed
    assert diff_fingerprints(before, fingerprint_dir(root))["removed"] == ["sub/b.json"]


def test_isolated_index_override_is_scoped_to_this_module(sweep_env, isolated_index):
    assert os.environ["FLEXTOOLSMCP_INDEX_DIR"] == str(isolated_index)
    from flextoolsmcp.file_utils import get_index_dir

    assert get_index_dir() == isolated_index
    assert isolated_index != SHIPPED_INDEX


# ==========================================================================
# #479: success path, structured output, parse_sandbox re-emit sites
# ==========================================================================

REAL_HOME_DATA = Path.home() / ".flextoolsmcp"  # resolved once, before any HOME override
_HOME_TRIPWIRE_SKIP = frozenset({"logs", "old logs", "hf"})


def stat_fingerprint(root: Path) -> dict:
    """Cheap (size, mtime_ns) fingerprint of a tree; volatile top dirs
    (logs, old logs, hf) are pruned DURING the walk, never descended into."""
    result = {}
    if not root.exists():
        return result
    for dirpath, dirnames, filenames in os.walk(root):
        if Path(dirpath) == root:
            dirnames[:] = [d for d in dirnames if d not in _HOME_TRIPWIRE_SKIP]
        for name in filenames:
            path = Path(dirpath) / name
            try:
                st = path.stat()
            except OSError:  # vanished mid-walk
                continue
            result[path.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
    return result


@pytest.fixture(scope="module")
def home_tripwire():
    """Backstop: fails at module teardown if the real ~/.flextoolsmcp (minus
    logs/old logs/hf) changed. The guarded set is NOT narrowed: it includes
    config, recipes, backups and session state, which a live MCP server also
    writes, so a concurrent real server can still trip it. The redirect in
    isolated_home is the primary defence; this only proves the redirect held.

    The "before" snapshot is taken lazily, at the first use of this fixture
    in this module (first test needing isolated_home), not at session start.
    Changes made earlier in the session are therefore invisible to it.
    """
    _TRIPWIRE_TEST_TRAIL.clear()
    before = stat_fingerprint(REAL_HOME_DATA)
    yield
    assert_unchanged(before, stat_fingerprint(REAL_HOME_DATA), "real ~/.flextoolsmcp")


@pytest.fixture(scope="module")
def loaded_index(sweep_env, isolated_index):
    """The API index loaded ONCE from the isolated copy, semantic search off.

    A disabled semantic search keeps search_by_capability on its keyword
    path: no embedding-model download or load (it would write the user's HF
    cache and take ~17 s). The copy is fingerprinted around the load so a
    surprise auto-refresh is caught.
    """
    from flextoolsmcp.file_utils import get_index_dir
    from flextoolsmcp.server import APIIndex

    assert get_index_dir() == isolated_index
    index_stats: dict = {}
    before = fingerprint_dir(isolated_index, stats_cache=index_stats)
    index = APIIndex.load(get_index_dir())
    assert_unchanged(
        before,
        fingerprint_dir(isolated_index, stats_cache=index_stats),
        "isolated index copy",
    )
    index.semantic_search = SimpleNamespace(enabled=False)
    return index


# Module-level ~/.flextoolsmcp constants bound at import time: (attr, subpath
# under ~/.flextoolsmcp). Found by Grep for Path.home()/.flextoolsmcp across
# src/flextoolsmcp; every other occurrence resolves Path.home() at call time
# and follows the HOME/USERPROFILE override.
#   config.CONFIG_DIR, config.CONFIG_FILE, file_utils.USER_DATA_DIR,
#   server.backup.BACKUP_ROOT
_IMPORT_TIME_HOME_CONSTANTS = (
    ("CONFIG_DIR", ""),
    ("CONFIG_FILE", "config.json"),
    ("USER_DATA_DIR", ""),
    ("BACKUP_ROOT", "backups"),
)


def _ensure_import_time_home_modules_loaded() -> None:
    """Load every module spelling that binds ~/.flextoolsmcp at import time.

    Pytest adds both ``src`` and ``src/flextoolsmcp`` to ``sys.path``, so the
  same source file can appear as ``flextoolsmcp.config`` and ``config``. A path
    imported only after ``redirect_home_constants`` would still bind the real
    home (#483 cycle 10 QC P2).
    """
    import config  # noqa: F401
    import file_utils  # noqa: F401
    import flextoolsmcp.config  # noqa: F401
    import flextoolsmcp.file_utils  # noqa: F401
    import flextoolsmcp.server.backup  # noqa: F401
    import server.backup  # noqa: F401


def redirect_home_constants(mp, new_data_dir: Path) -> list:
    """Point every loaded module's import-time ~/.flextoolsmcp constants at
    ``new_data_dir``. Modules are found by VALUE (== the real path), so a
    dual-imported module is patched under every spelling. Returns the
    patched (module name, attr) pairs."""
    patched = []
    for mod in list(sys.modules.values()):
        if mod is None:
            continue
        for attr, sub in _IMPORT_TIME_HOME_CONSTANTS:
            real = REAL_HOME_DATA / sub if sub else REAL_HOME_DATA
            try:
                current = getattr(mod, attr, None)
            except Exception:
                continue
            try:
                matches = current == real
            except Exception:
                continue
            if matches:
                mp.setattr(mod, attr, new_data_dir / sub if sub else new_data_dir)
                patched.append((mod.__name__, attr))
    return patched


@pytest.fixture()
def isolated_home(srv, monkeypatch, tmp_path, home_tripwire):
    """Session initialized; HOME/USERPROFILE and the log dir point at tmp, and
    the import-time ~/.flextoolsmcp constants are redirected into it.

    Path.home() is read at call time by the log dir, local recipes, skeletons,
    reports and parse-record resolvers, so HOME/USERPROFILE keeps those inside
    tmp. config.CONFIG_DIR/CONFIG_FILE, file_utils.USER_DATA_DIR and
    backup.BACKUP_ROOT are bound at import, so they are monkeypatched here;
    the real home is out of reach and home_tripwire is only a backstop.
    """
    _ensure_import_time_home_modules_loaded()

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("FLEXTOOLSMCP_LOG_DIR", str(tmp_path / "logs"))
    patched = redirect_home_constants(monkeypatch, home / ".flextoolsmcp")
    assert {a for _, a in patched} >= {"CONFIG_DIR", "CONFIG_FILE", "USER_DATA_DIR", "BACKUP_ROOT"}, patched
    srv.session_state.initialized = True
    return home


@pytest.fixture()
def success_env(isolated_home, loaded_index, monkeypatch):
    """isolated_home plus the loaded index pinned into every kernel module."""
    for kernel in _kernel_modules():
        monkeypatch.setattr(kernel, "api_index", loaded_index)
    return loaded_index


def test_success_args_cover_exactly_the_success_checked_set():
    assert set(SUCCESS_ARGS) == set(SUCCESS_CHECKED)


def test_success_checked_tools_are_all_cold_start_safe(sweep_env):
    """The success calls run on a fresh session; a tool outside
    COLD_START_SAFE_TOOLS would be gated, not exercised."""
    assert SUCCESS_CHECKED <= set(sweep_env.COLD_START_SAFE_TOOLS)


def test_error_path_only_tools_have_documented_exclusion_reasons():
    """#483: every ERROR_PATH_ONLY tool has an explicit success-sweep exclusion."""
    assert set(ERROR_PATH_ONLY_REASONS) == ERROR_PATH_ONLY
    for name, reason in ERROR_PATH_ONLY_REASONS.items():
        assert reason.strip(), name


def test_redirect_home_constants_skips_hostile_modules(monkeypatch, tmp_path):
    """#483 P2: a loaded module whose attrs raise must not break the sweep walk."""
    _ensure_import_time_home_modules_loaded()

    new_data = tmp_path / "flextoolsmcp"
    new_data.mkdir()

    class _Hostile:
        __name__ = "hostile_mod_envelope_sweep"

        def __getattribute__(self, name):
            if name in ("CONFIG_DIR", "CONFIG_FILE", "USER_DATA_DIR", "BACKUP_ROOT"):
                raise RuntimeError("lazy getattr failed")
            return super().__getattribute__(name)

        def __eq__(self, other):
            raise RuntimeError("equality check failed")

    sys.modules["hostile_mod_envelope_sweep"] = _Hostile()
    try:
        patched = redirect_home_constants(monkeypatch, new_data)
    finally:
        sys.modules.pop("hostile_mod_envelope_sweep", None)

    assert {a for _, a in patched} >= {
        "CONFIG_DIR",
        "CONFIG_FILE",
        "USER_DATA_DIR",
        "BACKUP_ROOT",
    }


def test_isolated_home_redirects_import_time_constants(isolated_home):
    import config as bare_cfg
    import file_utils as bare_fu
    import flextoolsmcp.config as cfg
    import flextoolsmcp.file_utils as fu
    import flextoolsmcp.server.backup as bk
    import server.backup as bare_bk

    data = isolated_home / ".flextoolsmcp"
    for mod in (cfg, bare_cfg):
        assert mod.CONFIG_DIR == data and mod.CONFIG_FILE == data / "config.json"
    for mod in (fu, bare_fu):
        assert mod.USER_DATA_DIR == data
    for mod in (bk, bare_bk):
        assert mod.BACKUP_ROOT == data / "backups"


def test_redirect_home_constants_patches_both_import_spellings(monkeypatch, tmp_path):
    """#483: bare and package spellings of the same file both redirect."""
    _ensure_import_time_home_modules_loaded()
    new_data = tmp_path / "flextoolsmcp"
    new_data.mkdir()
    redirect_home_constants(monkeypatch, new_data)

    import config as bare_cfg
    import file_utils as bare_fu
    import flextoolsmcp.config as pkg_cfg
    import flextoolsmcp.file_utils as pkg_fu
    import flextoolsmcp.server.backup as pkg_bk
    import server.backup as bare_bk

    for mod in (pkg_cfg, bare_cfg):
        assert mod.CONFIG_DIR == new_data
        assert mod.CONFIG_FILE == new_data / "config.json"
    for mod in (pkg_fu, bare_fu):
        assert mod.USER_DATA_DIR == new_data
    for mod in (pkg_bk, bare_bk):
        assert mod.BACKUP_ROOT == new_data / "backups"


def test_update_check_is_opted_out_under_isolated_home(isolated_home):
    """#482: conftest opts the whole suite out of update checks, so no
    update-check thread can start (and write the real home) in the sweep."""
    from flextoolsmcp import update_check

    assert update_check.opted_out() is True


@pytest.mark.parametrize("tool", sorted(SUCCESS_CHECKED))
def test_valid_arguments_return_conforming_success_envelope(srv, success_env, tool):
    parsed = call(srv, tool, SUCCESS_ARGS[tool])
    assert_success_envelope(parsed, tool)


# -- resolve_property: all three success branches carry status (#480) -------

@pytest.mark.parametrize(
    ("property_name", "expect_found", "branch"),
    [
        ("kclsidWfiGloss", False, "kclsid"),
        ("ZzzNoSuchProp", False, "not_found"),
        ("Gloss", True, "found"),
    ],
)
def test_resolve_property_every_success_branch_carries_status(
    srv, success_env, property_name, expect_found, branch
):
    parsed = call(srv, "flextools_resolve_property", {"property_name": property_name})
    assert parsed.get("found") is expect_found, (branch, parsed)
    assert_success_envelope(parsed, "flextools_resolve_property")


# -- structured output ------------------------------------------------------

def _client_visible_result(srv, name, arguments, call_tool_fn=None):
    """Drive the real client adapter (``make_call_tool_handler``), the path
    that attaches ``structured_content``; same approach as
    test_structured_output._run_adapter, but with the real ``call_tool``."""
    handler = srv.make_call_tool_handler(call_tool_fn or srv.call_tool)
    params = SimpleNamespace(name=name, arguments=arguments)
    return asyncio.run(handler(None, params))


STRUCTURED_CASES = {
    "flextools_get_object_api": {"object_type": "ILexEntry", "summary_only": True},
    "flextools_search_by_capability": {"query": "add a gloss to a sense"},
    # ADAPTER CHECK, not a real run_module call: run_module needs a FieldWorks
    # project for a real success, so its payload is the golden capture fed
    # through the real adapter (make_call_tool_handler). It proves the adapter
    # attaches structured_content for this tool, not that run_module emits it.
    "flextools_run_module": {"code": "pass"},
}


def test_structured_cases_cover_every_structured_output_tool(sweep_env):
    assert set(STRUCTURED_CASES) == set(sweep_env.STRUCTURED_OUTPUT_TOOLS)


@pytest.mark.parametrize("tool", sorted(STRUCTURED_CASES))
def test_structured_content_equals_text_json(srv, success_env, tool):
    fn = None
    if tool == "flextools_run_module":
        from mcp.types import TextContent

        golden = REPO_ROOT / "tests" / "golden" / "responses" / "auto_fix_casting_applied.json"
        text = golden.read_text(encoding="utf-8")

        async def fn(_name, _arguments):
            return [TextContent(type="text", text=text)]
    result = _client_visible_result(srv, tool, STRUCTURED_CASES[tool], fn)
    assert not result.is_error, (tool, result.content[0].text[:200])
    assert result.structured_content is not None, tool
    assert result.structured_content == json.loads(result.content[0].text), tool


# -- parse_sandbox re-emit sites --------------------------------------------

CANONICAL_KEYS = ("_contract", "status", "error_code", "message", "error")


def _assert_reemit(before_text: str, after_text: str, extra_expected: dict):
    before = json.loads(before_text)
    after = json.loads(after_text)
    for key in CANONICAL_KEYS:  # none lost
        assert key in after, ("canonical key lost on re-emit", key, sorted(after))
    assert after["_contract"] == CONTRACT_VERSION
    assert after["status"] == "error"
    assert after["error_code"] == before["error_code"]
    assert after["message"] == before["message"]
    nested = after["error"]
    assert isinstance(nested, dict) and nested.get("code") == after["error_code"]
    for key, value in before.items():  # none of the input's data fields lost
        if key not in CANONICAL_KEYS:
            assert after.get(key) == value, ("input data field changed/lost", key)
    for key, value in extra_expected.items():  # the added extra survived, in BOTH shapes
        assert after.get(key) == value, ("extra field not kept", key, after.get(key))
        assert nested.get(key) == value, (
            "extra field not kept in nested error", key, nested.get(key))
    return after


def _sandbox_handler_module(srv):
    """The flextools_parse_sandbox handler module (script-mode or packaged)."""
    return _handler_module(srv, "flextools_parse_sandbox")


# Independent expected value for sandbox_checks._sandbox_resolve_project's
# project_not_found re-emit (#483 cycle-11 QC P2: do not only equate top-level
# and nested next_step with each other).
_PROJECT_NOT_FOUND_NEXT_STEP = [
    {
        "action": "List the projects this machine has, then retry with an exact name.",
        "tool": "flextools_list_projects",
        "args": None,
        "rationale": "The project named could not be resolved to one project.",
        "est_cost": "instant",
    }
]


def test_reemit_site_ensure_next_step_keeps_envelope_and_extras(srv, isolated_home, monkeypatch):
    """sandbox_checks._ensure_next_step: a project
    refusal WITHOUT next_step (as the shared _resolve_project emits it) is
    re-emitted with next_step added. Reached through call_tool ->
    handle_flextools_parse_sandbox -> _sandbox_resolve_project (step 1)."""
    from flextoolsmcp.response_utils import error_response

    sandbox_mod = _sandbox_handler_module(srv)
    common, sandbox_checks = sandbox_mod.common, sandbox_mod.sandbox_checks
    refusal_fields = {
        "suggestions": ["Sena 3"],
        "reason": "no_match",
        "hint": "Call flextools_list_projects to see all available projects.",
    }

    def resolve(name):
        return None, error_response(
            "project_not_found", f"No project matches '{name}'.", **refusal_fields
        )

    calls = []
    real = sandbox_checks._ensure_next_step

    def spy(envelope, rungs):
        out = real(envelope, rungs)
        calls.append((envelope[0].text, out[0].text))
        return out

    monkeypatch.setattr(common, "_resolve_project", resolve)
    monkeypatch.setattr(sandbox_checks, "_ensure_next_step", spy)

    result = asyncio.run(srv.call_tool(
        "flextools_parse_sandbox", {"action": "list", "project_name": "NoSuchProject"}
    ))
    # Proof the site was reached AND took the re-emit branch: the spy saw
    # exactly one call whose input had no next_step, and the envelope the
    # client got is the one the site produced.
    assert len(calls) == 1
    before_text, site_output = calls[0]
    assert "next_step" not in json.loads(before_text)
    assert json.loads(site_output) == json.loads(result[0].text)
    # next_step is the added extra: pin the rung list independently (#483).
    after_json = json.loads(result[0].text)
    added = after_json["next_step"]
    assert added == _PROJECT_NOT_FOUND_NEXT_STEP
    assert after_json["error"]["next_step"] == _PROJECT_NOT_FOUND_NEXT_STEP
    after = _assert_reemit(
        before_text, result[0].text, dict(refusal_fields, next_step=added)
    )
    assert after["error_code"] == "project_not_found"


def test_reemit_site_with_extra_keeps_envelope_and_extras(srv, isolated_home, monkeypatch):
    """the sandbox handler's _with_extra: a corpus_invalid refusal is
    re-emitted with json_path appended. Reached through call_tool ->
    handle_flextools_parse_sandbox -> _sandbox_load_corpus (step 6) with the
    earlier steps stubbed and the store raising CorpusInvalid (mock mode)."""
    sandbox_mod = _sandbox_handler_module(srv)
    store = sandbox_mod._sandbox_store()

    def resolve_project(plan):
        plan.project_name = "FakeProj"
        return None

    for step in ("_sandbox_check_root", "_sandbox_resolve_source", "_sandbox_read_words",
                 "_sandbox_check_tools", "_sandbox_run_engine_check", "_sandbox_access"):
        monkeypatch.setattr(sandbox_mod, step, lambda plan: None)
    monkeypatch.setattr(sandbox_mod, "_sandbox_resolve_project", resolve_project)

    def boom(project, name):
        raise store.CorpusInvalid(name, "C:/x/c1.json", "$.assertions[1].expected", "must be a list")

    monkeypatch.setattr(store, "load_corpus", boom)

    calls = []
    real = sandbox_mod._with_extra

    def spy(envelope, **extra):
        out = real(envelope, **extra)
        calls.append((envelope[0].text, out[0].text, dict(extra)))
        return out

    monkeypatch.setattr(sandbox_mod, "_with_extra", spy)

    result = asyncio.run(srv.call_tool(
        "flextools_parse_sandbox",
        {"action": "run_corpus", "project_name": "FakeProj", "corpus": "c1"},
    ))
    assert len(calls) == 1  # proof: the site ran, with the json_path extra
    before_text, site_output, extra = calls[0]
    assert extra == {"json_path": "$.assertions[1].expected"}
    assert json.loads(site_output) == json.loads(result[0].text)
    after = _assert_reemit(before_text, result[0].text, {"json_path": "$.assertions[1].expected"})
    assert after["error_code"] == "parse_sandbox_refused"
    assert after["reason"] == "corpus_invalid"


def test_selftest_sandbox_store_module_restore():
    """#483: teardown drops a sweep-time import but preserves a pre-existing module."""
    import types

    had, saved = _sandbox_store_module_snapshot()
    try:
        fake = types.ModuleType(_SANDBOX_STORE_MODULE)
        sys.modules[_SANDBOX_STORE_MODULE] = fake
        _restore_sandbox_store_module(False, None)
        assert _SANDBOX_STORE_MODULE not in sys.modules

        sys.modules[_SANDBOX_STORE_MODULE] = fake
        _restore_sandbox_store_module(True, fake)
        assert sys.modules[_SANDBOX_STORE_MODULE] is fake
    finally:
        _restore_sandbox_store_module(had, saved)


def test_selftest_reemit_check_detects_lost_key_and_dropped_extra():
    good = {"_contract": CONTRACT_VERSION, "status": "error", "error_code": "c",
            "message": "m", "error": {"code": "c", "hint": "h"}, "hint": "h"}
    good_text = json.dumps(good)
    _assert_reemit(good_text, good_text, {"hint": "h"})
    lost = json.dumps({k: v for k, v in good.items() if k != "error"})
    with pytest.raises(AssertionError, match="canonical key lost"):
        _assert_reemit(good_text, lost, {})
    with pytest.raises(AssertionError, match="extra field not kept"):
        _assert_reemit(good_text, good_text, {"json_path": "$"})


def test_selftest_reemit_check_detects_extra_dropped_from_nested_error():
    """RED-first (#479 review P1-b): an extra kept at the top level but dropped
    from the deprecated nested ``error`` object must fail the re-emit check."""
    good = {"_contract": CONTRACT_VERSION, "status": "error", "error_code": "c",
            "message": "m", "hint": "h", "next_step": ["x"],
            "error": {"code": "c", "message": "m", "hint": "h", "next_step": ["x"]}}
    extras = {"hint": "h", "next_step": ["x"]}
    good_text = json.dumps(good)
    _assert_reemit(good_text, good_text, extras)  # both shapes carry: silent
    for dropped in ("hint", "next_step"):
        broken = copy.deepcopy(good)
        del broken["error"][dropped]
        with pytest.raises(AssertionError, match="extra field not kept in nested error"):
            _assert_reemit(good_text, json.dumps(broken), extras)
