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
must be in exactly one of ``SUCCESS_CHECKED`` (empty in this ticket; the next
ticket fills it) or ``ERROR_PATH_ONLY``.
"""

import asyncio
import copy
import hashlib
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from flextoolsmcp.response_utils import CONTRACT_VERSION

REPO_ROOT = Path(__file__).resolve().parent.parent
SHIPPED_INDEX = REPO_ROOT / "src" / "flextoolsmcp" / "index"

# Allowed top-level `status` values per docs/TOOL-CONTRACT.md (success
# envelope "ok", error envelope "error").
ALLOWED_STATUS = frozenset({"ok", "error"})

# Success path checked: none yet (next ticket).
SUCCESS_CHECKED = frozenset()

# Error path only. Every tool is driven by bad arguments, except
# flextools_list_categories, which takes no arguments (nothing to get wrong);
# it is driven into its genuine "index not loaded" error state instead (see
# ZERO_PARAM_TOOLS).
ERROR_PATH_ONLY = frozenset({
    "flextools_start",
    "flextools_get_object_api",
    "flextools_search_by_capability",
    "flextools_get_navigation_path",
    "flextools_find_examples",
    "flextools_list_categories",
    "flextools_list_entities_in_category",
    "flextools_list_projects",
    "flextools_get_module_template",
    "flextools_start_module",
    "flextools_run_module",
    "flextools_prepare_report",
    "flextools_get_operation_logs",
    "flextools_resolve_property",
    "flextools_manage_config",
    "flextools_get_session_history",
    "flextools_refresh_indexes",
    "flextools_health",
    "flextools_grammar_health",
    "flextools_try_word",
    "flextools_parse_status",
    "flextools_parse_log",
    "flextools_parse_diff",
    "flextools_parse_text",
    "flextools_parse_cancel",
    "flextools_parse_sandbox",
    "flextools_parse_release",
    "flextools_get_wrapper_dependencies",
    "flextools_resolve_type",
    "flextools_list_skeletons",
    "flextools_list_recipes",
    "flextools_find_wrappers_for_lcm",
})

# Tools whose input model has no properties: no bad argument can fail them.
ZERO_PARAM_TOOLS = frozenset({"flextools_list_categories"})


# --------------------------------------------------------------------------
# Fingerprint / tripwire helpers (pure; exercised by the self-tests)
# --------------------------------------------------------------------------

def fingerprint_dir(root: Path) -> dict:
    """Map each file's posix relative path to its sha256 (content, not mtime)."""
    result = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            digest = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
            result[path.relative_to(root).as_posix()] = digest.hexdigest()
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


def assert_unchanged(before: dict, after: dict) -> None:
    diff = diff_fingerprints(before, after)
    if any(diff.values()):
        raise AssertionError(
            "src/flextoolsmcp/index/ changed during the test session: "
            + json.dumps({k: v[:10] for k, v in diff.items()})
        )


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------

@pytest.fixture(scope="session")
def isolated_index(tmp_path_factory):
    """Session-scoped temp copy of the shipped index, plus the tripwire."""
    before = fingerprint_dir(SHIPPED_INDEX)
    copy_dir = tmp_path_factory.mktemp("envelope_sweep") / "index"
    shutil.copytree(SHIPPED_INDEX, copy_dir)
    yield copy_dir
    assert_unchanged(before, fingerprint_dir(SHIPPED_INDEX))


def _load_server_module():
    server_py = REPO_ROOT / "src" / "flextoolsmcp" / "server.py"
    spec = importlib.util.spec_from_file_location("_server_module_envelope_sweep", str(server_py))
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def sweep_env(isolated_index):
    """Module-scoped: index override + session-state snapshot, both restored."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("FLEXTOOLSMCP_INDEX_DIR", str(isolated_index))
        srv = _load_server_module()
        # The process-global API index may have been loaded from the SHIPPED
        # dir by an earlier test, under either import spelling of the kernel
        # module (dual-path). Pin every distinct kernel module object to
        # "unloaded" for this module; restored by the context. (Loading from
        # the copy instead risks the auto-refresh this module must not run.)
        kernels = {
            id(m): m for n, m in list(sys.modules.items())
            if m is not None and n.rsplit(".", 1)[-1] == "kernel"
            and n.endswith("server.kernel") and hasattr(m, "api_index")
        }
        for kernel in kernels.values():
            mp.setattr(kernel, "api_index", None)
        state = srv.session_state
        saved = copy.deepcopy(vars(state))
        try:
            yield srv
        finally:
            vars(state).clear()
            vars(state).update(saved)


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
    assert parsed.get("error_code"), (tool, "flat error_code missing")
    nested = parsed.get("error")
    assert isinstance(nested, dict), (tool, "nested error object missing")
    assert nested.get("code") == parsed.get("error_code"), tool


def call(srv, name, arguments):
    result = asyncio.run(srv.call_tool(name, arguments))
    assert result, name
    return json.loads(result[0].text)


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
def test_bad_arguments_return_conforming_error_envelope(srv, tool):
    """Session initialized, so the call reaches Pydantic input validation."""
    srv.session_state.initialized = True
    tool_def = srv.TOOL_DEFINITIONS[tool]
    if tool in ZERO_PARAM_TOOLS:
        assert not tool_def.get_schema().get("properties")
        # No argument can fail it; use its genuine "index not loaded" state.
        # The handler resolves the index through api_index_or_error, which
        # reads get_api_index from ITS module globals; pin that to "unloaded"
        # so a process-wide index set by an earlier test cannot change the
        # outcome. Restored by the MonkeyPatch context.
        route = srv.get_tool_handler(tool)
        resolver_globals = route[0].__globals__["api_index_or_error"].__globals__
        with pytest.MonkeyPatch.context() as mp:
            mp.setitem(resolver_globals, "get_api_index", lambda: None)
            parsed = call(srv, tool, {})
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


def test_selftest_tripwire_detects_change(tmp_path):
    root = tmp_path / "idx"
    (root / "sub").mkdir(parents=True)
    (root / "a.json").write_text("{}", encoding="utf-8")
    (root / "sub" / "b.json").write_text("[]", encoding="utf-8")
    before = fingerprint_dir(root)
    assert_unchanged(before, fingerprint_dir(root))  # no change: silent

    (root / "a.json").write_text('{"x": 1}', encoding="utf-8")  # modified
    assert diff_fingerprints(before, fingerprint_dir(root))["modified"] == ["a.json"]
    with pytest.raises(AssertionError, match="changed during the test session"):
        assert_unchanged(before, fingerprint_dir(root))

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
