#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Preflight parity (arch-deepening item 1a): a validate-only run and a real
run of the same module must reach the same per-gate verdict.

The seam is `handle_run_module` (flextools_run_module). Each fixture module
runs under write_enabled False and True; each of those runs twice, once with
validate_only=True and once as a real run with script execution faked. A
false pass (validate-only green, real run rejects) is the bug this guards.

Verdict normalisation (see GLOSSARY.md: gate, false pass, false failure):
  validate-only: checks[] entry passed False -> "reject"; passed True with a
                 `note`/`advisory` -> "warn"; passed True -> "pass".
  real run:      response `error_code` -> "reject" at that gate; a warning
                 emitted by that gate -> "warn"; otherwise "pass".

Adding a row: append a `Row(...)` to ROWS. Each fixture must trip exactly ONE
gate -- the real run short-circuits at the first reject, so multi-gate modules
make per-gate parity ill-defined. `real_error_code` is the real run's
`error_code` for that gate (defaults to the gate name).
"""

import asyncio
import json
from dataclasses import dataclass
from typing import Dict, Optional
from unittest import mock

import pytest

from flextoolsmcp.server import kernel, project_access, project_discovery
from flextoolsmcp.server.handlers import execution as execution_mod
from flextoolsmcp.server.project_access import ProjectAccess


@dataclass(frozen=True)
class Row:
    """One parity fixture: `gate` is the gate under test (VO checks[] name);
    `expected` maps write_enabled -> verdict ("reject" | "pass")."""
    id: str
    code: str
    gate: str
    expected: Dict[bool, str]
    real_error_code: Optional[str] = None
    real_warning_tag: Optional[str] = None  # text a real-run warning carries
    api_mode: str = "flexicon"  # session api_mode the row runs under
    vo_silent: bool = False  # the gate is silent in this mode: VO has NO entry
    discovery_entities: Optional[tuple] = None  # fake index entity table; None = discovery gates skipped

    @property
    def error_code(self) -> str:
        return self.real_error_code or self.gate


_CLEAN_MODULE = (
    "from flexicon import FLExProject\n"
    "def Main(project, report, modifyAllowed=False):\n"
    "    report.Info('ok')\n"
)

_POS_MODULE = (
    "from flexicon import FLExProject\n"
    "def Main(project, report, modifyAllowed=False):\n"
    "    project.POS.GetAll()\n"
)


class _FakeIndex:
    def __init__(self, names):
        self.flexicon = {"entities": {n: {} for n in (*names, "FLExProject")}}
        self.casting_index = None


ROWS = [
    Row("clean_module", _CLEAN_MODULE, "syntax", {False: "pass", True: "pass"}),
    Row(
        "wrong_library_imports",
        "from flexlibs import FLExProject\n"
        "def Main(project, report, modifyAllowed=False):\n"
        "    report.Info('ok')\n",
        "wrong_library_imports",
        {False: "reject", True: "reject"},
    ),
    Row(
        "top_level_main_invocation",
        _CLEAN_MODULE + "Main(None, None)\n",
        "top_level_main_invocation",
        {False: "warn", True: "reject"},
        real_warning_tag="[double Main execution]",
    ),
    Row(
        "nested_unit_of_work",
        "from flexicon import FLExProject\n"
        "from SIL.LCModel.Infrastructure import UndoableUnitOfWorkHelper\n"
        "def Main(project, report, modifyAllowed=False):\n"
        "    if modifyAllowed:\n"
        "        UndoableUnitOfWorkHelper.Do('u', 'r', project.project.ActionHandlerAccessor, lambda: None)\n",
        "nested_unit_of_work",
        {False: "pass", True: "reject"},
    ),
    Row(
        "hvo_literal_write_risk",
        "from flexicon import FLExProject\n"
        "def Main(project, report, modifyAllowed=False):\n"
        "    project.Foo.Bar(sense_or_hvo=12345)\n",
        "hvo_literal_write_risk",
        {False: "warn", True: "reject"},
        real_warning_tag="[hvo stability]",
    ),
    Row(
        "raw_addcustomfield_write_risk",
        "from flexicon import FLExProject\n"
        "def Main(project, report, modifyAllowed=False):\n"
        "    mdc = project.project.MetaDataCacheAccessor\n"
        "    mdc.AddCustomField('LexEntry', 'X', 13, 0)\n",
        "raw_addcustomfield_write_risk",
        {False: "warn", True: "reject"},
        real_warning_tag="[raw AddCustomField]",
    ),
    # getall_unsafe_idiom: advisory only, stable mode only (silent in flexicon).
    Row(
        "getall_unsafe_idiom_stable",
        "from flexlibs import FLExProject\n"
        "def Main(project, report, modifyAllowed=False):\n"
        "    senses = project.LexiconAllEntries()\n"
        "    report.Info(str(len(senses)))\n",
        "getall_unsafe_idiom",
        {False: "warn", True: "warn"},
        real_warning_tag="[GetAll() container contract]",
        api_mode="flexlibs_stable",
    ),
    Row(
        "getall_unsafe_idiom_flexicon_silent",
        "from flexicon import FLExProject\n"
        "def Main(project, report, modifyAllowed=False):\n"
        "    senses = project.LexiconAllEntries()\n"
        "    report.Info(str(len(senses)))\n",
        "getall_unsafe_idiom",
        {False: "pass", True: "pass"},
        real_warning_tag="[GetAll() container contract]",
        vo_silent=True,
    ),
    # undiscovered_entity (#473): a read-only real run auto-discovers or
    # redirects; VO must predict that without a false failure.
    Row(
        "undiscovered_none",
        "from flexicon import FLExProject\n"
        "def Main(project, report, modifyAllowed=False):\n"
        "    report.Info('ok')\n",
        "undiscovered_entity",
        {False: "pass", True: "pass"},
        discovery_entities=("POSOperations",),
    ),
    Row(
        "undiscovered_auto_discoverable",
        _POS_MODULE,
        "undiscovered_entity",
        {False: "warn", True: "reject"},
        real_warning_tag="Auto-discovered",
        discovery_entities=("POSOperations",),
    ),
    Row(
        "undiscovered_unresolved_redirect",
        _POS_MODULE,
        "undiscovered_entity",
        {False: "reject", True: "reject"},
        discovery_entities=("LexEntryOperations",),
    ),
]


def _parse(resp):
    item = resp[0]
    return json.loads(item["text"] if isinstance(item, dict) else item.text)


def _access():
    return ProjectAccess(project_name="TestProj", verdict="free",
                         sharing_enabled=None, holder=None, lock_age_seconds=None)


@pytest.fixture
def env(monkeypatch, tmp_path):
    if kernel.get_operations_logger() is None:
        kernel.init_operations_logger()
    monkeypatch.setattr(project_discovery, "resolve_or_explain", lambda n: (n, None))
    monkeypatch.setattr(project_discovery, "find_lock_file", lambda n: None)
    monkeypatch.setattr(project_access, "probe_project_access", lambda n: _access())
    monkeypatch.setattr(execution_mod, "get_log_dir", lambda: tmp_path)
    monkeypatch.setattr(execution_mod, "get_api_index", lambda: None)
    monkeypatch.setattr(execution_mod, "validate_server_state",
                        lambda: {"is_healthy": True, "issues": []})

    async def fake_run_script_async(path, timeout_seconds=None):
        return {
            "stdout": "===FLEXTOOLS_RESULT_JSON===\n"
                      + json.dumps({"success": True, "messages": []}),
            "stderr": "", "timeout": False, "returncode": 0,
        }
    monkeypatch.setattr(execution_mod, "run_script_async", fake_run_script_async)
    return monkeypatch


@pytest.fixture(autouse=True)
def _restore_session_state():
    """Snapshot the module-global session_state and restore it after each test
    so the resets in _fresh_session never leak into later tests."""
    st = execution_mod.session_state
    names = ("discovered_apis", "validated_apis", "auto_discovered_apis", "api_mode")
    saved = {n: getattr(st, n) for n in names}
    yield
    for n, v in saved.items():
        setattr(st, n, v)


def _fresh_session():
    """A read-only real run auto-discovers entities and mutates the shared
    session; reset so it cannot poison the paired validate-only run.
    (Restored after each test by _restore_session_state.)"""
    st = execution_mod.session_state
    st.discovered_apis = set()
    st.validated_apis = set()
    st.auto_discovered_apis = set()
    st.api_mode = "flexicon"


def _run(row: Row, write_enabled: bool, validate_only: bool) -> dict:
    _fresh_session()
    execution_mod.session_state.api_mode = row.api_mode
    if row.discovery_entities is not None:
        # One unrelated prior discovery: keeps the write path past the
        # zero-discovery api_discovery_required gate, so the per-entity
        # undiscovered_entity gate is the one under test.
        execution_mod.session_state.discovered_apis = {"OtherOperations.GetAll"}
    args = {
        "code": row.code, "project_name": "TestProj",
        "write_enabled": write_enabled, "validate_only": validate_only,
        "skip_api_check": row.discovery_entities is None,
    }
    idx = None if row.discovery_entities is None else _FakeIndex(row.discovery_entities)
    with mock.patch.object(execution_mod, "get_api_index", lambda: idx):
        return _parse(asyncio.run(execution_mod.handle_run_module(args)))


def vo_verdict(data: dict, gate: str, silent_ok: bool = False) -> str:
    entry = next((c for c in data["checks"] if c["gate"] == gate), None)
    if entry is None and silent_ok:
        return "pass"
    assert entry is not None, f"validate-only reported no {gate!r} gate: {data['checks']}"
    if not entry["passed"]:
        return "reject"
    return "warn" if (entry.get("note") or entry.get("advisory")) else "pass"


def real_verdict(data: dict, row: Row) -> str:
    # A read-only graceful redirect is status "ok" with executed False: the
    # module was NOT run, which is a reject-equivalent for parity.
    if data.get("discovery_redirect") and data.get("executed") is False:
        return "reject"
    if data.get("error_code") == row.error_code:
        return "reject"
    assert not data.get("error_code"), (
        f"real run rejected at a different gate than {row.gate!r}: {data}")
    if row.real_warning_tag and row.real_warning_tag in json.dumps(data):
        return "warn"
    return "pass"


@pytest.mark.parametrize("write_enabled", [False, True], ids=["read_only", "write"])
@pytest.mark.parametrize("row", ROWS, ids=lambda r: r.id)
def test_validate_only_and_real_run_agree(env, row, write_enabled):
    real = real_verdict(_run(row, write_enabled, False), row)
    vo_data = _run(row, write_enabled, True)
    vo = vo_verdict(vo_data, row.gate, silent_ok=row.vo_silent)
    if row.vo_silent:
        assert all(c["gate"] != row.gate for c in vo_data["checks"]), (
            f"{row.gate} must be silent (no entry) in {row.api_mode} mode")
    assert real == row.expected[write_enabled], f"real run drifted from table: {real}"
    assert vo == real, (
        f"{row.gate} write_enabled={write_enabled}: validate-only says {vo!r}, "
        f"real run says {real!r}")


def _session_snapshot() -> str:
    """Byte-for-byte serialization of the discovery state a run can touch."""
    st = execution_mod.session_state
    return json.dumps({
        "discovered": sorted(st.discovered_apis),
        "validated": sorted(st.validated_apis),
        "auto": sorted(st.auto_discovered_apis),
        "summary": st.summary(),
    }, sort_keys=True)


@pytest.mark.parametrize("write_enabled", [False, True], ids=["read_only", "write"])
@pytest.mark.parametrize(
    "row_id", ["undiscovered_auto_discoverable", "undiscovered_unresolved_redirect"])
def test_validate_only_does_not_mutate_discovery_state(env, row_id, write_enabled):
    """#49/#473: VO records no discovery and grants no inline docs."""
    row = next(r for r in ROWS if r.id == row_id)
    args = {"code": row.code, "project_name": "TestProj",
            "write_enabled": write_enabled, "validate_only": True,
            "skip_api_check": False}
    _fresh_session()
    execution_mod.session_state.discovered_apis = {"OtherOperations.GetAll"}
    before = _session_snapshot()
    with mock.patch.object(execution_mod, "get_api_index",
                           lambda: _FakeIndex(row.discovery_entities)):
        asyncio.run(execution_mod.handle_run_module(args))
    assert _session_snapshot() == before


def vo_verdict_entry(row: Row) -> dict:
    data = _run(row, False, True)
    return next(c for c in data["checks"] if c["gate"] == "undiscovered_entity")


def test_validate_only_undiscovered_notes(env):
    auto = vo_verdict_entry(next(r for r in ROWS if r.id == "undiscovered_auto_discoverable"))
    assert auto["passed"] is True
    assert "would auto-discover POSOperations" in auto["note"]
    redirect = vo_verdict_entry(next(r for r in ROWS if r.id == "undiscovered_unresolved_redirect"))
    assert redirect["passed"] is False
    assert "would redirect to discovery" in redirect["note"]
    assert "rather than run" in redirect["note"]
