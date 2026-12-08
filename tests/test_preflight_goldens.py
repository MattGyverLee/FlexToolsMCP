#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Golden test of every preflight rejection of flextools_run_module
(arch-deepening item 1b/1, issue #485).

Each case drives `handle_run_module` once (module run faked, fresh session,
fixed op_id, fixed tmp names) and compares the response TEXT, byte for byte,
to tests/golden/preflight/<case>.json. The text is the handler's own
serialization, so error_code, message and extras are all covered, in their
production key order. Never compare with dict ==: that ignores key order.

Scope: the pre-op rejects (project_name_required, project_not_found) and every
T001 Table A gate rejection. Table B (post-preflight: exclusive access,
confirmation, project lock, runtime classifiers) is out of scope for 1b.

Normalisation: NONE. Every field is made deterministic at the source (op_id
generator patched, fresh SessionState, fixed tmp names, host reads pinned in
preflight_pin_support.install_env). If a normalisation is ever unavoidable,
list every normalised field in NORMALISED_FIELDS below; an unlisted field is a
hole.

Regenerating goldens: goldens NEVER regenerate on their own. To rewrite them
deliberately (for example after an intended change in a later 1b ticket), run

    FLEXTOOLSMCP_REGEN_GOLDENS=1 .venv/Scripts/python -m pytest -m "not requires_flex" tests/test_preflight_goldens.py

and review the git diff of tests/golden/preflight/. A missing golden is a
failure, never an auto-create; a golden file with no case (an orphan) fails too.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import pytest

from flextoolsmcp.server import project_discovery
from flextoolsmcp.server.handlers import execution as execution_mod
from preflight_pin_support import (
    ACF_MODULE,
    CASTING_FIXABLE_THEN_UNDEFINED,
    HVO_AND_ACF_MODULE,
    HVO_MODULE,
    PinIndex,
    _CLEAN_MODULE,
    _FakeIndex,
    _MAIN_WRAPPED_SNIPPET,
    _POS_MODULE,
    fresh_session,
    install_env,
    install_fake_flexicon_surface,
    raw_text,
    run_module,
)

GOLDEN_DIR = Path(__file__).parent / "golden" / "preflight"
REGEN_ENV_VAR = "FLEXTOOLSMCP_REGEN_GOLDENS"

# Every field normalised before comparison. Empty: nothing is normalised.
NORMALISED_FIELDS: tuple = ()

_NL = "\n"


@dataclass(frozen=True)
class Case:
    id: str
    code: str
    write_enabled: bool = False
    index: Optional[Callable[[], Any]] = None  # factory: a fresh index per run
    skip_api_check: bool = True
    healthy: bool = True
    surface: bool = False
    project_name: Optional[str] = "TestProj"
    resolve_error: bool = False
    prior_discovery: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)


CASES = [
    Case("project_name_required", _CLEAN_MODULE, project_name=None),
    Case("project_not_found", _CLEAN_MODULE, project_name="Nope", resolve_error=True),
    Case("syntax_error", "def f(:" + _NL),
    Case("server_state_error", _CLEAN_MODULE, healthy=False),
    Case("partial_module_structure",
         "docs = {FTM_Name: 'x'}" + _NL + _MAIN_WRAPPED_SNIPPET),
    Case("top_level_main_invocation", _CLEAN_MODULE + "Main(None, None)" + _NL,
         write_enabled=True),
    Case("unknown_import", "from flexicon import WfiWordformOperations" + _NL + "x = 1" + _NL,
         surface=True),
    Case("deprecated_member", "b = entry.DoNotUseForParsing" + _NL),
    Case("atomic_property_iteration",
         "for hf in entry.LexemeFormOA:" + _NL + "    pass" + _NL),
    Case("reflection_bypass_detected",
         "if modifyAllowed:" + _NL + "    getattr(ms, 'set_String')(ws, value)" + _NL,
         write_enabled=True),
    Case("nested_unit_of_work",
         "from flexicon import FLExProject" + _NL
         + "from SIL.LCModel.Infrastructure import UndoableUnitOfWorkHelper" + _NL
         + "def Main(project, report, modifyAllowed=False):" + _NL
         + "    if modifyAllowed:" + _NL
         + "        UndoableUnitOfWorkHelper.Do('u', 'r', project.project.ActionHandlerAccessor, lambda: None)" + _NL,
         write_enabled=True),
    Case("unprotected_writes", "project.LexEntry.Create('x')" + _NL, index=PinIndex),
    Case("raw_addcustomfield_write_risk", ACF_MODULE, write_enabled=True),
    Case("hvo_literal_write_risk", HVO_MODULE, write_enabled=True),
    Case("casting_issues_error_tier_typo",
         "d = ILexDb(project)" + _NL + "x = d.EntriesOC" + _NL, index=PinIndex),
    Case("casting_issues_write_warning_tier",
         "def f(ana):" + _NL + "    return ana.CategoryRA" + _NL,
         write_enabled=True, index=PinIndex),
    Case("api_discovery_required", "x = project.POS.GetAll()" + _NL,
         write_enabled=True, index=PinIndex, skip_api_check=False),
    Case("undiscovered_entity", _POS_MODULE,
         write_enabled=True, index=lambda: _FakeIndex(("POSOperations",)),
         skip_api_check=False, prior_discovery=True),
    Case("undefined_variables", "SomeInternalOperations(project)" + _NL),
    Case("missing_imports",
         "def f(LexEntryOperations):" + _NL + "    return LexEntryOperations" + _NL),
    Case("wrong_library_imports",
         "from flexlibs import FLExProject" + _NL
         + "def Main(project, report, modifyAllowed=False):" + _NL
         + "    report.Info('ok')" + _NL),
    Case("invalid_api_chain", "project.LexEntrys.GetAll()" + _NL,
         write_enabled=True, index=PinIndex),
    Case("unknown_method", "project.Parser.TryWord('abc')" + _NL, index=PinIndex),
    # Multi-gate rejections: which gate wins, and what its payload says.
    Case("multi_hvo_and_acf_write", HVO_AND_ACF_MODULE, write_enabled=True),
    Case("multi_fixable_casting_then_undefined_read_only",
         CASTING_FIXABLE_THEN_UNDEFINED, index=PinIndex),
    Case("multi_casting_then_undefined_write",
         CASTING_FIXABLE_THEN_UNDEFINED, write_enabled=True, index=PinIndex),
]

EXPECTED_GOLDENS = sorted(f"{c.id}.json" for c in CASES)


def _golden_path(case: Case) -> Path:
    return GOLDEN_DIR / f"{case.id}.json"


def _produce(monkeypatch, tmp_path, case: Case) -> str:
    """The response text for one case, from one call on a fresh session."""
    install_env(monkeypatch, tmp_path, healthy=case.healthy)
    # project_name_required / project_not_found embed host project listings.
    monkeypatch.setattr(execution_mod, "_available_projects_payload", lambda: {
        "available_projects": ["Alpha", "Beta"], "total_count": 2})
    if case.resolve_error:
        monkeypatch.setattr(project_discovery, "resolve_or_explain", lambda n: (None, {
            "error_code": "project_not_found",
            "message": f"Project '{n}' was not found.",
            "reason": "no_match", "hint": "Pick one of available_projects.",
            "suggestions": ["Alpha"], "available_projects": ["Alpha", "Beta"],
            "total_count": 2}))
    if case.surface:
        install_fake_flexicon_surface(monkeypatch, tmp_path)
    fresh_session(monkeypatch)
    return raw_text(run_module(
        case.code, write_enabled=case.write_enabled, validate_only=False,
        skip_api_check=case.skip_api_check,
        index=case.index() if case.index else None,
        discovered={"OtherOperations.GetAll"} if case.prior_discovery else None,
        extra=case.extra, project_name=case.project_name))


# One production per case, shared by the golden and expected-code tests; the
# determinism test then compares it with a second, independent production (2N
# runs in all, not 4N). Sound because that test proves production is stable.
_PRODUCED = {}


def _first_production(monkeypatch, tmp_path, case: Case) -> str:
    if case.id not in _PRODUCED:
        _PRODUCED[case.id] = _produce(monkeypatch, tmp_path, case)
    return _PRODUCED[case.id]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_rejection_matches_golden_byte_for_byte(monkeypatch, tmp_path, case):
    text = _first_production(monkeypatch, tmp_path, case)
    path = _golden_path(case)
    if os.environ.get(REGEN_ENV_VAR) == "1":
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        # Writing the golden and then comparing the output with it can only
        # pass: that is a false green. Skip so the run is visibly not a check.
        pytest.skip(f"{case.id}: golden regenerated; rerun without {REGEN_ENV_VAR} to verify")
    assert path.exists(), (
        f"no golden for {case.id}; regenerate deliberately with {REGEN_ENV_VAR}=1")
    expected = path.read_bytes().decode("utf-8")
    assert text == expected, f"{case.id}: response text drifted from its golden"


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_golden_is_a_rejection_with_the_expected_code(monkeypatch, tmp_path, case):
    """Guards the fixtures themselves: each case really is a rejection (or the
    documented multi-gate outcome), so a fixture that silently starts passing
    cannot hide behind a regenerated golden."""
    import json
    data = json.loads(_first_production(monkeypatch, tmp_path, case))
    assert data["status"] == "error", data
    expected_code = {
        "casting_issues_error_tier_typo": "casting_issues_detected",
        "casting_issues_write_warning_tier": "casting_issues_detected",
        "multi_hvo_and_acf_write": "raw_addcustomfield_write_risk",
        "multi_fixable_casting_then_undefined_read_only": "undefined_variables",
        "multi_casting_then_undefined_write": "casting_issues_detected",
    }.get(case.id, case.id)
    assert data["error_code"] == expected_code


def test_golden_directory_holds_exactly_the_expected_files():
    """A missing, extra or orphaned golden is a failure, never silent."""
    present = sorted(p.name for p in GOLDEN_DIR.glob("*.json"))
    assert present == EXPECTED_GOLDENS


def test_goldens_are_deterministic_across_two_runs(monkeypatch, tmp_path):
    """The same case twice (the shared first production, then a fresh one), each
    on a fresh session, yields identical bytes:
    nothing time-, host- or order-dependent is left in the output."""
    for case in CASES:
        first = _first_production(monkeypatch, tmp_path, case)
        second = _produce(monkeypatch, tmp_path, case)
        assert first == second, case.id


def test_no_host_path_or_timestamp_in_any_golden():
    forbidden = ("pytest-of", "AppData", "\\\\Users\\\\", "/Users/", "Temp\\\\", "op-2")
    for path in GOLDEN_DIR.glob("*.json"):
        text = path.read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in text, f"{path.name} contains host-dependent {needle!r}"
