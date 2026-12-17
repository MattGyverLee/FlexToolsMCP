#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The shared preflight module at its own seam (arch-deepening item 1b/3, #487).

These tests call `preflight(request, env)` directly: a fake API index, a fake
session that RAISES on any write, and the static host. No handler, no log
directory, no patching of execution.py. They cover:

- each gate's verdict for a write run and a read-only run;
- the gate order (run_module's production order) and "every gate runs";
- the syntax early stop;
- that preflight changes nothing.

The parity and golden tests (1b/1) cover the same gates through the tool
seam; this file covers the module itself.
"""

import ast
import copy
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import pytest

from flextoolsmcp.server.preflight import (
    GATE_ORDER,
    PreflightEnv,
    PreflightRequest,
    ReadOnlySession,
    StaticHost,
    preflight,
)
from flextoolsmcp.server.session import SessionState
from preflight_pin_support import (
    ACF_MODULE,
    CASTING_FIXABLE_THEN_UNDEFINED,
    HVO_AND_ACF_MODULE,
    HVO_MODULE,
    PinIndex,
    _CLEAN_MODULE,
    _FakeIndex,
    _HEADER,
    _MAIN_WRAPPED_SNIPPET,
    _NL,
    _POS_MODULE,
    install_fake_flexicon_surface,
)

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class StrictSession:
    """A SessionView fake that raises on ANY write or unexpected access."""

    def __init__(self, discovered=(), auto=(), validated=()):
        object.__setattr__(self, "_d", frozenset(discovered))
        object.__setattr__(self, "_a", frozenset(auto))
        object.__setattr__(self, "_v", frozenset(validated))

    def __setattr__(self, name, value):
        raise AssertionError(f"preflight wrote to the session: {name} = {value!r}")

    def __getattr__(self, name):  # only reached for names the view does not define
        raise AssertionError(f"preflight touched the session beyond the read view: {name}")

    @property
    def discovered_apis(self):
        return self._d

    @property
    def validated_apis(self):
        return self._v

    @property
    def auto_discovered_apis(self):
        return self._a

    def get_discovered_apis(self):
        return self._d

    def was_auto_discovered(self, entity):
        return entity in self._a


_SESSION_RECORD_NAMES = (
    "record_auto_discovered_api",
    "record_discovered_api",
    "record_validated_api",
    "record_op_signal",
    "configure",
)


class RecordTrapSession(StrictSession):
    """SessionView fake that exposes ``record_*`` writers so a gate regression
    fails loudly instead of slipping through on a read-only adapter (#497)."""

    def __init__(self, discovered=(), auto=(), validated=()):
        super().__init__(discovered, auto, validated)
        for name in _SESSION_RECORD_NAMES:
            def _trap(*_a, _method=name, **_k):
                raise AssertionError(f"preflight gate invoked session.{_method}()")

            object.__setattr__(self, name, _trap)


class ExplodingHost:
    """A HostProbe that fails the test if any global read happens."""

    def server_health(self):
        raise AssertionError("server_health read")

    def per_operation_uow(self):
        raise AssertionError("per_operation_uow read")

    def stateless_mode(self):
        raise AssertionError("stateless_mode read")


def run(code: str, *, write: bool, index: Any = None, session: Optional[StrictSession] = None,
        host: Any = None, api_mode: str = "flexicon", skip_api_check: bool = True,
        skip_module_check: bool = False, provenance_existing: bool = False,
        provenance_assessment: Optional[dict] = None):
    request = PreflightRequest(
        code=code, write_enabled=write, api_mode=api_mode,
        skip_api_check=skip_api_check, skip_module_check=skip_module_check,
        provenance_existing=provenance_existing, provenance_assessment=provenance_assessment,
    )
    env = PreflightEnv(
        api_index=index,
        session=session if session is not None else StrictSession(),
        host=host if host is not None else StaticHost(),
    )
    return preflight(request, env)


def verdict(report, gate: str) -> str:
    """reject: passed False; warn: passed True with a note/advisory; else pass."""
    outcome = report.outcome(gate)
    assert outcome is not None, f"no outcome for {gate}: {[o.gate for o in report.outcomes]}"
    if not outcome.passed:
        return "reject"
    check = outcome.check()
    return "warn" if ("note" in check or "advisory" in check) else "pass"


# ---------------------------------------------------------------------------
# Per-gate verdicts, write and read-only
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    id: str
    gate: str
    code: str
    read_only: str
    write: str
    index: Any = None
    api_mode: str = "flexicon"
    skip_api_check: bool = True
    surface: bool = False
    healthy: bool = True
    kw: Dict[str, Any] = field(default_factory=dict)
    # Text the gate's note/advisory must carry whenever the expected verdict
    # is "warn" (a bare note is not enough to call it the right warning).
    warn: str = ""


_STABLE_GETALL = (
    "from flexlibs import FLExProject" + _NL
    + "def Main(project, report, modifyAllowed=False):" + _NL
    + "    senses = project.LexiconAllEntries()" + _NL
    + "    report.Info(str(len(senses)))" + _NL
)

CASES = [
    Case("syntax_ok", "syntax", _CLEAN_MODULE, "pass", "pass"),
    Case("syntax_bad", "syntax", "def f(:" + _NL, "reject", "reject"),
    Case("server_state", "server_state", _CLEAN_MODULE, "reject", "reject", healthy=False),
    Case("partial_module", "partial_module_structure",
         "docs = {FTM_Name: 'x'}" + _NL + _MAIN_WRAPPED_SNIPPET, "reject", "reject"),
    Case("partial_snippet", "partial_module_structure", _MAIN_WRAPPED_SNIPPET, "warn", "warn", warn='no docs/FlexToolsModule scaffold'),
    Case("partial_skipped", "partial_module_structure",
         "docs = {FTM_Name: 'x'}" + _NL + _MAIN_WRAPPED_SNIPPET, "warn", "warn",
         kw={"skip_module_check": True}, warn='skip_module_check'),
    Case("top_level_main", "top_level_main_invocation",
         _CLEAN_MODULE + "Main(None, None)" + _NL, "warn", "reject", warn='calls `Main(...)` at module level'),
    Case("unknown_import", "unknown_import",
         "from flexicon import WfiWordformOperations" + _NL + "x = 1" + _NL,
         "reject", "reject", surface=True),
    Case("deprecated_member", "deprecated_member",
         "b = entry.DoNotUseForParsing" + _NL, "reject", "reject"),
    Case("atomic_iteration", "atomic_property_iteration",
         "for hf in entry.LexemeFormOA:" + _NL + "    pass" + _NL, "reject", "reject"),
    Case("reflection_bypass", "reflection_bypass",
         "getattr(ms, 'set_String')(ws, value)" + _NL, "warn", "reject", warn='reflection present'),
    Case("nested_uow", "nested_unit_of_work",
         _HEADER + "from SIL.LCModel.Infrastructure import UndoableUnitOfWorkHelper" + _NL
         + "def Main(project, report, modifyAllowed=False):" + _NL
         + "    if modifyAllowed:" + _NL
         + "        UndoableUnitOfWorkHelper.Do('u', 'r', project.project.ActionHandlerAccessor, lambda: None)" + _NL,
         "pass", "reject"),
    Case("unprotected_writes", "unprotected_writes",
         "project.LexEntry.Create('x')" + _NL, "reject", "reject", index=PinIndex()),
    Case("raw_addcustomfield", "raw_addcustomfield_write_risk", ACF_MODULE, "warn", "reject", warn='[raw AddCustomField]'),
    Case("hvo_literal", "hvo_literal_write_risk", HVO_MODULE, "warn", "reject", warn='[hvo stability]'),
    Case("casting_error_tier", "casting",
         "d = ILexDb(project)" + _NL + "x = d.EntriesOC" + _NL, "reject", "reject",
         index=PinIndex()),
    Case("casting_warning_tier", "casting",
         "def f(ana):" + _NL + "    return ana.CategoryRA" + _NL, "warn", "reject",
         index=PinIndex(), warn='warning-tier casting issues'),
    Case("api_discovery_required", "api_discovery_required",
         "x = project.POS.GetAll()" + _NL, "pass", "reject",
         index=PinIndex(), skip_api_check=False),
    Case("undiscovered_none", "undiscovered_entity",
         _HEADER + "def Main(project, report, modifyAllowed=False):" + _NL
         + "    report.Info('ok')" + _NL, "pass", "pass",
         index=_FakeIndex(("POSOperations",)), skip_api_check=False),
    Case("undiscovered_auto_discoverable", "undiscovered_entity", _POS_MODULE, "warn", "reject",
         index=_FakeIndex(("POSOperations",)), skip_api_check=False, warn='auto-discover POSOperations'),
    Case("undiscovered_redirect", "undiscovered_entity", _POS_MODULE, "reject", "reject",
         index=_FakeIndex(("LexEntryOperations",)), skip_api_check=False),
    Case("discovery_skipped", "undiscovered_entity", _POS_MODULE, "warn", "warn",
         index=_FakeIndex(("LexEntryOperations",)), skip_api_check=True, warn='skipped (skip_api_check)'),
    Case("undefined_variables", "undefined_variables",
         "SomeInternalOperations(project)" + _NL, "reject", "reject"),
    Case("missing_imports", "missing_imports",
         "def f(LexEntryOperations):" + _NL + "    return LexEntryOperations" + _NL,
         "reject", "reject"),
    Case("wrong_library_imports", "wrong_library_imports",
         "from flexlibs import FLExProject" + _NL
         + "def Main(project, report, modifyAllowed=False):" + _NL
         + "    report.Info('ok')" + _NL, "reject", "reject"),
    Case("invalid_api_chain", "invalid_api_chain",
         "project.LexEntrys.GetAll()" + _NL, "reject", "reject", index=PinIndex()),
    Case("unknown_method", "unknown_method",
         "project.Parser.TryWord('abc')" + _NL, "reject", "reject", index=PinIndex()),
    Case("getall_stable", "getall_unsafe_idiom", _STABLE_GETALL, "warn", "warn",
         api_mode="flexlibs_stable", warn='[GetAll() container contract]'),
]


@pytest.mark.parametrize("write", [False, True], ids=["read_only", "write"])
@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_gate_verdict(monkeypatch, tmp_path, case: Case, write: bool):
    if case.surface:
        install_fake_flexicon_surface(monkeypatch, tmp_path)
    host = StaticHost(healthy=case.healthy, health_errors=() if case.healthy else ("boom",))
    report = run(case.code, write=write, index=case.index, host=host,
                 api_mode=case.api_mode, skip_api_check=case.skip_api_check, **case.kw)
    expected = case.write if write else case.read_only
    assert verdict(report, case.gate) == expected, report.outcomes
    if expected == "warn":
        assert case.warn, f"{case.id}: a warn case must pin its note text"
        check = report.outcome(case.gate).check()
        assert case.warn in (check.get("note") or check.get("advisory") or ""), check


def test_getall_gate_is_silent_in_flexicon_mode():
    report = run(_STABLE_GETALL.replace("flexlibs", "flexicon"), write=False)
    assert report.outcome("getall_unsafe_idiom") is None


def test_getall_note_has_one_suggestion_per_issue():
    report = run(_STABLE_GETALL, write=False, api_mode="flexlibs_stable")
    note = report.outcome("getall_unsafe_idiom").check()["note"]
    assert note.startswith("[GetAll() container contract] ")
    assert note.count("[GetAll() container contract]") == 1  # one issue, one prefix


def test_read_only_risk_note_lists_every_finding_without_a_cap():
    calls = "".join(f"    project.Foo.Bar(sense_or_hvo={1000 + i})" + _NL for i in range(7))
    code = _HEADER + "def Main(project, report, modifyAllowed=False):" + _NL + calls
    report = run(code, write=False)
    note = report.outcome("hvo_literal_write_risk").check()["note"]
    assert note.count("line ") == 7  # run_module wording: no five-finding cap


def test_stateless_host_skips_discovery_gates_with_its_own_note():
    report = run(_POS_MODULE, write=True, index=_FakeIndex(("LexEntryOperations",)),
                 skip_api_check=False, host=StaticHost(stateless=True))
    for gate in ("api_discovery_required", "undiscovered_entity"):
        entry = report.outcome(gate).check()
        assert entry["passed"] is True and "FLEXTOOLS_STATELESS" in entry["note"]


def test_provenance_existing_skips_discovery_gates():
    report = run(_POS_MODULE, write=True, index=_FakeIndex(("LexEntryOperations",)),
                 skip_api_check=False, provenance_existing=True)
    assert report.outcome("undiscovered_entity").check()["note"] == "skipped (source=existing)"


def test_revoked_existing_source_names_its_match_on_a_write_run():
    assessment = {"match": "recipe-x"}
    report = run("x = project.POS.GetAll()" + _NL, write=True, index=PinIndex(),
                 skip_api_check=False, provenance_assessment=assessment)
    entry = report.outcome("api_discovery_required").check()
    assert entry["passed"] is False
    assert entry["existing_source_revocation"] == assessment


def test_prior_discovery_satisfies_the_write_discovery_gate():
    report = run("x = project.POS.GetAll()" + _NL, write=True, index=PinIndex(),
                 skip_api_check=False, session=StrictSession(discovered={"POSOperations.GetAll"}))
    assert report.outcome("api_discovery_required").passed is True


# ---------------------------------------------------------------------------
# Gate order and "every gate runs"
# ---------------------------------------------------------------------------


def test_gate_order_is_run_modules_production_order():
    assert list(GATE_ORDER) == [
        "syntax", "server_state", "partial_module_structure",
        "top_level_main_invocation", "unknown_import", "deprecated_member",
        "atomic_property_iteration", "reflection_bypass", "nested_unit_of_work",
        "unprotected_writes", "raw_addcustomfield_write_risk",
        "hvo_literal_write_risk", "casting", "api_discovery_required",
        "undiscovered_entity", "undefined_variables", "missing_imports",
        "wrong_library_imports", "invalid_api_chain", "unknown_method",
        "getall_unsafe_idiom",
    ]


def test_a_full_run_reports_every_gate_in_that_order():
    report = run(_STABLE_GETALL, write=False, index=PinIndex(), api_mode="flexlibs_stable",
                 skip_api_check=False, session=StrictSession(discovered={"x.y"}))
    assert [o.gate for o in report.outcomes] == list(GATE_ORDER)
    assert [c["gate"] for c in report.checks()] == list(GATE_ORDER)


def test_every_gate_runs_after_a_reject():
    code = "b = entry.DoNotUseForParsing" + _NL + "SomeInternalOperations(project)" + _NL
    report = run(code, write=True, index=PinIndex(), host=StaticHost(healthy=False))
    assert {"server_state", "deprecated_member", "undefined_variables"} <= set(report.failed_gates)
    assert [o.gate for o in report.outcomes][-2:] == ["invalid_api_chain", "unknown_method"]
    assert report.passed is False


def test_first_failing_gate_is_the_one_run_module_stops_at():
    # run_module short-circuits at the FIRST reject in production order: acf, then hvo.
    report = run(HVO_AND_ACF_MODULE, write=True)
    assert report.failed_gates[:2] == ["raw_addcustomfield_write_risk", "hvo_literal_write_risk"]
    # A write-gate that precedes casting in production order is reported before it.
    report = run(CASTING_FIXABLE_THEN_UNDEFINED, write=True, index=PinIndex())
    assert report.failed_gates == ["casting", "undefined_variables"]


# ---------------------------------------------------------------------------
# Syntax early stop
# ---------------------------------------------------------------------------


def test_syntax_failure_stops_every_later_gate():
    # ExplodingHost proves no global read happened; StrictSession proves no
    # session read happened.
    report = run("def broken(:" + _NL, write=True, host=ExplodingHost(),
                 index=PinIndex(), skip_api_check=False)
    assert [o.gate for o in report.outcomes] == ["syntax"]
    assert report.failed_gates == ["syntax"]
    entry = report.outcome("syntax").check()
    assert entry["issues"][0]["message"]
    assert report.code_tree is None


def test_syntax_gate_rejection_matches_shared_message_builder():
    """Gate render() and run_module's early return share helpers (#497 spec P2-3)."""
    from server.preflight import helpers as pf_helpers

    code = "def broken(:" + _NL
    try:
        ast.parse(code)
    except SyntaxError as exc:
        lineno, msg = exc.lineno, exc.msg
    else:  # pragma: no cover
        raise AssertionError("expected SyntaxError")
    report = run(code, write=False)
    reject_outcome = report.first_reject
    assert reject_outcome is not None and reject_outcome.gate == "syntax"
    rejection = reject_outcome.render("op-test", None)
    assert rejection.error_code == "syntax_error"
    assert rejection.message == pf_helpers.syntax_error_message(lineno, msg)
    assert rejection.log_detail == pf_helpers.syntax_error_log_detail(lineno, msg)
    assert rejection.extras["guidance"] == pf_helpers.SYNTAX_ERROR_GUIDANCE
    assert rejection.extras["line_number"] == lineno
    assert report.writeability() == {
        "is_mutating_script": False,
        "mutations_detected": [],
        "would_require": {"write_enabled": False, "project_lock": False},
    }


def test_clean_syntax_does_not_stop():
    report = run(_CLEAN_MODULE, write=False)
    assert len(report.outcomes) > 1 and report.passed is True


# ---------------------------------------------------------------------------
# preflight() changes nothing
# ---------------------------------------------------------------------------


def _snapshot_index(index) -> str:
    return json.dumps(
        [index.liblcm, index.flexlibs_stable, index.casting_index, index.flexicon],
        sort_keys=True, default=str)


def test_preflight_changes_nothing():
    # Trip as many gates as possible, then render EVERYTHING (lazy renders can
    # mutate too), and compare against deep copies taken beforehand.
    code = (
        HVO_AND_ACF_MODULE
        + "SomeInternalOperations(project)" + _NL
        + "x = project.POS.GetAll()" + _NL
        + "d = ILexDb(project)" + _NL + "y = d.EntriesOC" + _NL
        + "project.LexEntrys.GetAll()" + _NL
    )
    index = PinIndex()
    index_before = _snapshot_index(index)
    session = StrictSession(discovered={"a.b"}, auto={"POSOperations"})
    request = PreflightRequest(code=code, write_enabled=False, api_mode="flexicon")
    request_before = copy.deepcopy(request)
    tree_before = ast.dump(ast.parse(code))
    host = StaticHost()

    first = preflight(request, PreflightEnv(index, session, host))
    first_checks = copy.deepcopy(first.checks())
    first.writeability()
    second = preflight(request, PreflightEnv(index, session, host))

    assert _snapshot_index(index) == index_before
    assert request == request_before and request.code == code
    assert (session.discovered_apis, session.auto_discovered_apis, session.validated_apis) == (
        frozenset({"a.b"}), frozenset({"POSOperations"}), frozenset())
    assert ast.dump(ast.parse(code)) == tree_before
    assert second.checks() == first_checks  # and it is repeatable


def test_preflight_on_a_live_session_view_leaves_session_state_untouched():
    state = SessionState()
    state.discovered_apis = {"OtherOperations.GetAll"}
    state.auto_discovered_apis = {"POSOperations"}
    before = copy.deepcopy(state.__dict__)
    summary_before = json.dumps(state.summary(), sort_keys=True, default=str)
    report = run(_POS_MODULE, write=False, index=_FakeIndex(("POSOperations", "LexEntryOperations")),
                 skip_api_check=False, session=ReadOnlySession(state))
    report.checks()
    report.writeability()
    assert state.__dict__ == before
    assert json.dumps(state.summary(), sort_keys=True, default=str) == summary_before


def test_read_only_session_view_has_no_write_surface():
    view = ReadOnlySession(SessionState())
    for write_method in ("record_auto_discovered_api", "record_discovered_api",
                         "record_validated_api", "configure"):
        with pytest.raises(AttributeError):
            getattr(view, write_method)
    with pytest.raises(AttributeError):
        view.discovered_apis = frozenset()
    assert isinstance(view.discovered_apis, frozenset)


@pytest.mark.parametrize("write", [False, True], ids=["read_only", "write"])
@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_gates_never_call_session_record_methods(monkeypatch, tmp_path, case: Case, write: bool):
    """#497 author P2-7: gates read the session view only; writes are SessionUpdates."""
    if case.surface:
        install_fake_flexicon_surface(monkeypatch, tmp_path)
    host = StaticHost(healthy=case.healthy, health_errors=() if case.healthy else ("boom",))
    session = RecordTrapSession(discovered={"OtherOperations.GetAll"})
    report = run(
        case.code,
        write=write,
        index=case.index,
        host=host,
        session=session,
        api_mode=case.api_mode,
        skip_api_check=case.skip_api_check,
        **case.kw,
    )
    report.checks()
    report.writeability()
    if report.first_reject is not None:
        report.first_reject.render(op_id="test", session_summary={})


def test_outcome_rendering_is_lazy_and_cached():
    report = run("b = entry.DoNotUseForParsing" + _NL, write=False)
    outcome = report.outcome("deprecated_member")
    assert outcome._cached is None  # not rendered until asked
    first = outcome.check()
    assert outcome.check() is first
