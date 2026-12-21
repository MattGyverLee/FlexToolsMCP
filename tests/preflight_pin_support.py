#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared support for the 1b/1 preflight pin tests (arch-deepening item 1b).

Used by tests/test_preflight_parity.py and tests/test_preflight_goldens.py.
Not a test module (no test_ prefix). Provides:

- PinIndex: one fake API index that backs every index-dependent gate
  (casting, invalid_api_chain, unknown_method, unprotected_writes,
  missing_imports, undiscovered_entity).
- install_env(): stubs the host (project discovery, lock probe, log dir,
  server health, script execution) so a run is deterministic and the module
  run is faked.
- run_module(): drives handle_run_module once at the tool seam.
"""

import asyncio
import importlib.util
import json
import textwrap
from typing import Any, Dict, Optional
from unittest.mock import patch

from flextoolsmcp.server import flexicon_imports as fi
from flextoolsmcp.server import kernel, project_access, project_discovery
from flextoolsmcp.server.handlers import execution as execution_mod
from flextoolsmcp.server.project_access import ProjectAccess
from flextoolsmcp.server.session import SessionState

FIXED_OP_ID = "op-000000000-001"
PROJECT = "TestProj"


class PinIndex:
    """Fake index. `IWfiAnalysis.CategoryRA` backs a warning-tier casting
    hit; `ILexDb.Entries` (not `EntriesOC`) backs the attribute-typo hit."""

    liblcm = {
        "entities": {
            "IWfiAnalysis": {"properties": [{"name": "CategoryRA"}], "methods": []},
            "ILexDb": {"properties": [{"name": "Entries"}], "methods": []},
        }
    }
    flexlibs_stable = {"entities": {}}
    casting_index = {
        "properties": {
            "CategoryRA": {
                "requires_cast_from": ["ICmObject"],
                "defined_on": ["IWfiAnalysis"],
            },
        },
        "polymorphic_collections": {},
    }
    flexicon = {
        "entities": {
            "FLExProject": {
                "methods": [],
                "properties": [
                    {"name": "Parser", "return_type": "ParserOperations"},
                    {"name": "LexEntry", "return_type": "LexEntryOperations"},
                    {"name": "POS", "return_type": "POSOperations"},
                ],
            },
            "BaseOperations": {
                "base_classes": [],
                "methods": [
                    {"name": "MoveUp", "is_mutating": True},
                    {"name": "__init__", "is_mutating": False},
                ],
                "properties": [],
            },
            "ParserOperations": {
                "access_path": "project.Parser",
                "base_classes": ["BaseOperations"],
                "methods": [
                    {"name": "ParseWord", "is_mutating": False},
                    {"name": "ParseWordXml", "is_mutating": False},
                    {"name": "TraceWordXml", "is_mutating": False},
                ],
                "properties": [],
            },
            "LexEntryOperations": {
                "access_path": "project.LexEntry",
                "base_classes": ["BaseOperations"],
                "methods": [
                    {"name": "Create", "is_mutating": True},
                    {"name": "GetAll", "is_mutating": False},
                    {"name": "GetLexemeForm", "is_mutating": False},
                ],
                "properties": [],
            },
            "POSOperations": {
                "access_path": "project.POS",
                "base_classes": ["BaseOperations"],
                "methods": [{"name": "GetAll", "is_mutating": False}],
                "properties": [],
            },
        }
    }


def access() -> ProjectAccess:
    return ProjectAccess(project_name=PROJECT, verdict="free",
                         sharing_enabled=None, holder=None, lock_age_seconds=None)


def raw_text(resp) -> str:
    item = resp[0]
    return item["text"] if isinstance(item, dict) else item.text


def parse(resp) -> dict:
    return json.loads(raw_text(resp))


def _fake_run_script_stdout(
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Deterministic module-run subprocess result for pin tests."""
    body = payload if payload is not None else {"success": True, "messages": []}
    return {
        "stdout": "===FLEXTOOLS_RESULT_JSON===\n" + json.dumps(body),
        "stderr": "",
        "timeout": False,
        "returncode": 0,
    }


async def _fake_run_script_async(path, timeout_seconds=None, **_kwargs):
    """Single fake for ``execution_mod.run_script_async`` (install_env + stop_before_execution)."""
    return _fake_run_script_stdout()


def fresh_session(monkeypatch) -> None:
    """Reset the kernel session and point execution at it (restored by
    monkeypatch). Call before every run that must not see an earlier run's
    discovery or retry state. Uses ``kernel.reset_session()`` so globals left
    configured by other modules cannot diverge from execution's binding."""
    kernel.reset_session()
    monkeypatch.setattr(execution_mod, "session_state", kernel.session_state)


def install_host(monkeypatch, *, healthy: bool = True, health_errors: tuple = (),
                 per_operation_uow: bool = False, stateless: bool = False):
    """Hand the handler a `StaticHost` (ADR-0001 HostProbe) through its one
    injection seam, `execution_mod._host_factory`. Nothing global is patched:
    health, the per-operation undo capability and stateless mode come from the
    fake host, for run_module and validate_only alike. Returns the host."""
    from flextoolsmcp.server.preflight import StaticHost

    errors = tuple(health_errors) or (() if healthy else ("api_index not loaded",))
    host = StaticHost(healthy=healthy, health_errors=errors,
                      per_operation_uow=per_operation_uow, stateless=stateless)
    monkeypatch.setattr(execution_mod, "_host_factory", lambda: host)
    return host


def isolate_config(monkeypatch, tmp_path) -> None:
    """Point BOTH config module instances (`flextoolsmcp.config` and the bare
    `config`, each with its own file path and cache) at an empty temp file, so
    a verdict never depends on the machine's saved config. Isolation, not
    steering: the defaults apply."""
    import config as bare_config_mod

    import flextoolsmcp.config as pkg_config_mod

    for module in {id(pkg_config_mod): pkg_config_mod, id(bare_config_mod): bare_config_mod}.values():
        monkeypatch.setattr(module, "CONFIG_DIR", tmp_path / "pin_config")
        monkeypatch.setattr(module, "CONFIG_FILE", tmp_path / "pin_config" / "config.json")
        monkeypatch.setattr(module, "_config_cache", None)


def install_env(monkeypatch, tmp_path, *, healthy: bool = True) -> None:
    """Deterministic host: fixed op_id, fresh session, free project, the
    module run faked, the host a `StaticHost` (see `install_host`).
    Everything is restored by monkeypatch at test end."""
    if kernel.get_operations_logger() is None:
        kernel.init_operations_logger()
    fresh_session(monkeypatch)
    monkeypatch.setattr(execution_mod, "_next_op_id", lambda: (1, FIXED_OP_ID))
    monkeypatch.setattr(project_discovery, "resolve_or_explain", lambda n: (n, None))
    monkeypatch.setattr(project_discovery, "find_lock_file", lambda n: None)
    monkeypatch.setattr(project_access, "probe_project_access", lambda n: access())
    monkeypatch.setattr(execution_mod, "get_log_dir", lambda: tmp_path)
    install_host(monkeypatch, healthy=healthy)
    isolate_config(monkeypatch, tmp_path)
    monkeypatch.delenv(kernel._ENV_STATELESS_CLIENT, raising=False)
    # The workspace notice depends on cwd (a source checkout) and fires once
    # per process: opt out so it can neither leak a host path nor depend on
    # test order.
    monkeypatch.setenv("FLEXTOOLSMCP_NO_WORKSPACE_CHECK", "1")
    monkeypatch.setattr(execution_mod, "run_script_async", _fake_run_script_async)


def install_fake_flexicon_surface(monkeypatch, tmp_path) -> None:
    """A tiny flexicon-shaped package wired in as the installed one, so the
    unknown_import candidate list does not depend on the pyflexicon version."""
    pkg = tmp_path / "pinned_flexicon_pkg" / "flexicon"
    (pkg / "code" / "Lexicon").mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text(textwrap.dedent("""
        version = "9.9.9"
        from .code.FLExProject import FLExProject
        from .code.Lexicon.LexEntryOperations import LexEntryOperations
        __all__ = ["FLExProject", "LexEntryOperations", "FLExInitialize"]
    """), encoding="utf-8")
    (pkg / "code" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "code" / "Lexicon" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "code" / "Lexicon" / "LexEntryOperations.py").write_text(
        "class LexEntryOperations:\n    pass\n", encoding="utf-8")
    (pkg / "code" / "FLExProject.py").write_text(
        "class FLExProject:\n    pass\n", encoding="utf-8")

    class _Spec:
        origin = str(pkg / "__init__.py")

    real_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        fi.importlib.util, "find_spec",
        lambda name, *a, **k: _Spec() if name == "flexicon" else real_find_spec(name, *a, **k),
    )
    # Do not clear the process-global cache: monkeypatch restores it after the test.
    monkeypatch.setattr(fi, "_SURFACE_CACHE", {})


def run_module(code: str, *, write_enabled: bool = False, validate_only: bool = False,
               skip_api_check: bool = True, skip_module_check: bool = False,
               index: Optional[Any] = None, discovered=None,
               api_mode: str = "flexicon", extra: Optional[Dict[str, Any]] = None,
               project_name: Optional[str] = PROJECT):
    """Drive handle_run_module once; returns the raw response list."""
    st = execution_mod.session_state
    st.api_mode = api_mode
    if discovered is not None:
        st.discovered_apis = set(discovered)
    args = {"code": code, "write_enabled": write_enabled,
            "validate_only": validate_only, "skip_api_check": skip_api_check,
            "skip_module_check": skip_module_check}
    if project_name is not None:
        args["project_name"] = project_name
    # The auto-fix switch goes through the request, not the config file: the
    # call's argument wins over the configured default (_effective_auto_fix),
    # so a verdict never depends on the machine's saved config.
    args.setdefault("auto_fix", True)
    args.update(extra or {})
    with patch.object(execution_mod, "get_api_index", lambda: index):
        return asyncio.run(execution_mod.handle_run_module(args))


# ---------------------------------------------------------------------------
# Fixture modules and the entity-table fake index, shared by the parity,
# golden and preflight-seam tests.
# ---------------------------------------------------------------------------

_NL = "\n"
_HEADER = "from flexicon import FLExProject" + _NL
_CLEAN_MODULE = (
    _HEADER
    + "def Main(project, report, modifyAllowed=False):" + _NL
    + "    report.Info('ok')" + _NL
)

POS_DISCOVERY_SNIPPET = (
    _HEADER
    + "def Main(project, report, modifyAllowed=False):" + _NL
    + "    project.POS.GetAll()" + _NL
)

# Back-compat for golden/parity rows that still import the private name.
_POS_MODULE = POS_DISCOVERY_SNIPPET

_MAIN_WRAPPED_SNIPPET = (
    "def Main(project, report, modifyAllowed):" + _NL
    + "    report.Info('hello')" + _NL
)

HVO_MODULE = (
    _HEADER
    + "def Main(project, report, modifyAllowed=False):" + _NL
    + "    project.Foo.Bar(sense_or_hvo=12345)" + _NL
)

ACF_MODULE = (
    _HEADER
    + "def Main(project, report, modifyAllowed=False):" + _NL
    + "    mdc = project.project.MetaDataCacheAccessor" + _NL
    + "    mdc.AddCustomField('LexEntry', 'X', 13, 0)" + _NL
)

HVO_AND_ACF_MODULE = (
    _HEADER
    + "def Main(project, report, modifyAllowed=False):" + _NL
    + "    mdc = project.project.MetaDataCacheAccessor" + _NL
    + "    mdc.AddCustomField('LexEntry', 'X', 13, 0)" + _NL
    + "    project.Foo.Bar(sense_or_hvo=12345)" + _NL
)

class EntityTableIndex:
    """Minimal flexicon entity table for undiscovered-entity gate rows."""

    def __init__(self, names):
        self.flexicon = {"entities": {n: {} for n in (*names, "FLExProject")}}
        self.casting_index = None

_FakeIndex = EntityTableIndex

# A fixable casting problem (`entry.HeadWord` -> ILexEntry(entry).HeadWord)
# plus a LATER-gate failure (undefined_variables).
CASTING_FIXABLE_THEN_UNDEFINED = (
    "result = entry.HeadWord" + _NL + "SomeInternalOperations(project)" + _NL
)


def validate_only_checks(*, code, api_idx=None, session_state_obj=None,
                         write_enabled=False, api_mode="flexicon",
                         skip_api_check=False, provenance_existing=False,
                         skip_module_check=False, auto_fix=False):
    """validate_only's `(checks, writeability)` for one script, through the one
    request factory (the same one the handler uses). `auto_fix` defaults to
    False so a test about another gate is not shifted by would-auto-fix notes."""
    args = {
        "source": "existing" if provenance_existing else "authored",
        "skip_api_check": skip_api_check,
        "skip_module_check": skip_module_check,
        "auto_fix": auto_fix,
    }
    request = execution_mod._build_preflight_request(
        args, code=code, write_enabled=write_enabled, api_mode=api_mode,
        auto_fix=auto_fix,
    )
    return execution_mod._build_validate_only_checks(
        request, api_idx=api_idx,
        session_state_obj=session_state_obj if session_state_obj is not None else SessionState(),
    )


def stop_before_execution(monkeypatch) -> None:
    """Fake the module run (success, no messages) so a test that only cares
    about preflight does not open a project."""

    async def _ok(path, timeout_seconds=None, **_kwargs):
        return _fake_run_script_stdout(
            {
                "success": True,
                "summary": {"info_count": 0, "warning_count": 0, "error_count": 0},
                "messages": [],
            }
        )

    monkeypatch.setattr(execution_mod, "run_script_async", _ok)
