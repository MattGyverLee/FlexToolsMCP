#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Preflight parity (arch-deepening items 1a and 1b/1): a validate-only run
and a real run of the same module must reach the same per-gate verdict, for
EVERY gate in T001 Table A, on write runs and read-only runs.

The seam is `handle_run_module` (flextools_run_module). Each fixture module
runs under write_enabled False and True; each of those runs twice, once with
validate_only=True and once as a real run with script execution faked. A
false pass (validate-only green, real run rejects) is the bug this guards.

Verdicts (see GLOSSARY.md: gate, false pass, false failure):
  validate-only: checks[] entry passed False -> REJECT; passed True with a
                 `note`/`advisory` -> WARN; passed True -> PASS.
  real run:      response `error_code` -> REJECT at that gate; a warning
                 emitted by that gate -> WARN; otherwise PASS.

Adding a row: append a `Row(...)` to ROWS. Each fixture must trip exactly ONE
gate -- the real run short-circuits at the first reject, so multi-gate modules
make per-gate parity ill-defined (multi-gate behaviour is pinned separately,
further down). `real_error_code` is the real run's `error_code` for that gate
(defaults to the gate name).

Intended-change isolation (these tests must stay green, unchanged, through
later 1b tickets, EXCEPT the three named below):
  - checks[] order is asserted by NAME everywhere; today's order lives only in
    test_today_vo_checks_order__updated_by_487.
  - VO's false failure on a fixable casting/typo problem lives only in
    test_vo_predicts_auto_fixes__updated_by_489.
  - The narrow post-fix recheck (D1) lives only in
    test_today_post_fix_recheck_is_narrow__updated_by_488.
Parity rows therefore never use a fixable casting/typo problem on a read-only
run: casting rows use an unfixable typo, and the invalid_api_chain row passes
auto_fix=False for the read-only run.
"""

import enum
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

import pytest

from flextoolsmcp.server.handlers import execution as execution_mod
from flextoolsmcp.server.preflight import helpers as pf_helpers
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
    fresh_session,
    install_env,
    install_fake_flexicon_surface,
    parse,
    run_module,
)


class Verdict(enum.Enum):
    REJECT = "reject"
    WARN = "warn"
    PASS = "pass"


R, W, P = Verdict.REJECT, Verdict.WARN, Verdict.PASS

# T001 Table A, as validate-only gate names (the checks[] `gate` values).
# project_name_required / resolve are argument validation (by-design, no VO
# entry); they are pinned by goldens, not parity.
TABLE_A_GATES = (
    "syntax", "server_state", "partial_module_structure",
    "top_level_main_invocation", "unknown_import", "deprecated_member",
    "atomic_property_iteration", "reflection_bypass", "nested_unit_of_work",
    "unprotected_writes", "raw_addcustomfield_write_risk",
    "hvo_literal_write_risk", "casting", "api_discovery_required",
    "undiscovered_entity", "undefined_variables", "missing_imports",
    "wrong_library_imports", "invalid_api_chain", "unknown_method",
    "getall_unsafe_idiom",
)

_STABLE_GETALL_MODULE = (
    "from flexlibs import FLExProject" + _NL
    + "def Main(project, report, modifyAllowed=False):" + _NL
    + "    senses = project.LexiconAllEntries()" + _NL
    + "    report.Info(str(len(senses)))" + _NL
)


@dataclass(frozen=True)
class Row:
    """One parity fixture: `gate` is the gate under test (VO checks[] name);
    `expected` maps write_enabled -> Verdict."""
    id: str
    code: str
    gate: str
    expected: Dict[bool, Verdict]
    real_error_code: Optional[str] = None
    # Where a real-run WARN shows up: (response key, text the warning starts
    # with). "warnings" is a list of strings; any other key holds one string.
    real_warning: Optional[Tuple[str, str]] = None
    api_mode: str = "flexicon"  # session api_mode the row runs under
    vo_silent: bool = False  # the gate is silent in this mode: VO has NO entry
    discovery_entities: Optional[tuple] = None  # undiscovered_entity fake index
    index: Optional[Any] = None  # explicit index (else _FakeIndex/None)
    skip_api_check: Optional[bool] = None  # None: skip unless undiscovered_entity is under test
    prior_discovery: bool = False  # one unrelated prior discovery in the session
    healthy: bool = True
    surface: bool = False  # install the synthetic flexicon import surface
    extra_args: Dict[str, Any] = field(default_factory=dict)
    extra_args_read_only: Dict[str, Any] = field(default_factory=dict)

    @property
    def error_code(self) -> str:
        return self.real_error_code or self.gate


ROWS = [
    Row("clean_module", _CLEAN_MODULE, "syntax", {False: P, True: P}),
    Row("syntax_error", "def f(:" + _NL, "syntax", {False: R, True: R},
        real_error_code="syntax_error"),
    Row("server_state_unhealthy", _CLEAN_MODULE, "server_state", {False: R, True: R},
        real_error_code="server_state_error", healthy=False),
    Row("partial_module_structure",
        "docs = {FTM_Name: 'x'}" + _NL + _MAIN_WRAPPED_SNIPPET,
        "partial_module_structure", {False: R, True: R}),
    Row("partial_module_main_wrapped_snippet", _MAIN_WRAPPED_SNIPPET,
        "partial_module_structure", {False: W, True: W},
        real_warning=("warnings", "[module scaffold]")),
    Row("wrong_library_imports",
        "from flexlibs import FLExProject" + _NL
        + "def Main(project, report, modifyAllowed=False):" + _NL
        + "    report.Info('ok')" + _NL,
        "wrong_library_imports", {False: R, True: R}),
    Row("top_level_main_invocation", _CLEAN_MODULE + "Main(None, None)" + _NL,
        "top_level_main_invocation", {False: W, True: R},
        real_warning=("warnings", "[double Main execution]")),
    Row("unknown_import", "from flexicon import WfiWordformOperations" + _NL + "x = 1" + _NL,
        "unknown_import", {False: R, True: R}, surface=True),
    Row("deprecated_member", "b = entry.DoNotUseForParsing" + _NL,
        "deprecated_member", {False: R, True: R}),
    Row("atomic_property_iteration",
        "for hf in entry.LexemeFormOA:" + _NL + "    pass" + _NL,
        "atomic_property_iteration", {False: R, True: R}),
    Row("reflection_bypass",
        "getattr(ms, 'set_String')(ws, value)" + _NL,
        "reflection_bypass", {False: W, True: R},
        real_error_code="reflection_bypass_detected",
        real_warning=("warnings", "[reflection bypass]")),
    Row("nested_unit_of_work",
        _HEADER
        + "from SIL.LCModel.Infrastructure import UndoableUnitOfWorkHelper" + _NL
        + "def Main(project, report, modifyAllowed=False):" + _NL
        + "    if modifyAllowed:" + _NL
        + "        UndoableUnitOfWorkHelper.Do('u', 'r', project.project.ActionHandlerAccessor, lambda: None)" + _NL,
        "nested_unit_of_work", {False: P, True: R}),
    Row("unprotected_writes", "project.LexEntry.Create('x')" + _NL,
        "unprotected_writes", {False: R, True: R}, index=PinIndex()),
    Row("raw_addcustomfield_write_risk", ACF_MODULE,
        "raw_addcustomfield_write_risk", {False: W, True: R},
        real_warning=("warnings", "[raw AddCustomField]")),
    Row("hvo_literal_write_risk", HVO_MODULE,
        "hvo_literal_write_risk", {False: W, True: R},
        real_warning=("warnings", "[hvo stability]")),
    # casting: an attribute typo is error-tier and unfixable (no rewrite), so
    # both modes reject; the warning-tier issue downgrades on read-only runs.
    Row("casting_error_tier_typo",
        "d = ILexDb(project)" + _NL + "x = d.EntriesOC" + _NL,
        "casting", {False: R, True: R},
        real_error_code="casting_issues_detected", index=PinIndex()),
    Row("casting_warning_tier",
        "def f(ana):" + _NL + "    return ana.CategoryRA" + _NL,
        "casting", {False: W, True: R},
        real_error_code="casting_issues_detected", index=PinIndex(),
        real_warning=("warnings", "[casting")),
    # api_discovery_required: write runs reject; read-only runs defer to
    # auto-discovery (a warn-level note, never a reject).
    Row("api_discovery_required",
        "x = project.POS.GetAll()" + _NL,
        "api_discovery_required", {False: P, True: R},
        index=PinIndex(), skip_api_check=False),
    Row("undefined_variables", "SomeInternalOperations(project)" + _NL,
        "undefined_variables", {False: R, True: R}),
    Row("missing_imports",
        "def f(LexEntryOperations):" + _NL + "    return LexEntryOperations" + _NL,
        "missing_imports", {False: R, True: R}),
    # invalid_api_chain: a read-only real run auto-fixes a high-confidence
    # typo (by design); auto_fix=False keeps the read-only row a clean reject.
    Row("invalid_api_chain", "project.LexEntrys.GetAll()" + _NL,
        "invalid_api_chain", {False: R, True: R}, index=PinIndex(),
        extra_args_read_only={"auto_fix": False}),
    Row("unknown_method", "project.Parser.TryWord('abc')" + _NL,
        "unknown_method", {False: R, True: R}, index=PinIndex()),
    # getall_unsafe_idiom: advisory only, stable mode only (silent in flexicon).
    Row("getall_unsafe_idiom_stable",
        "from flexlibs import FLExProject" + _NL
        + "def Main(project, report, modifyAllowed=False):" + _NL
        + "    senses = project.LexiconAllEntries()" + _NL
        + "    report.Info(str(len(senses)))" + _NL,
        "getall_unsafe_idiom", {False: W, True: W},
        real_warning=("warnings", "[GetAll() container contract]"),
        api_mode="flexlibs_stable"),
    Row("getall_unsafe_idiom_flexicon_silent",
        "from flexicon import FLExProject" + _NL
        + "def Main(project, report, modifyAllowed=False):" + _NL
        + "    senses = project.LexiconAllEntries()" + _NL
        + "    report.Info(str(len(senses)))" + _NL,
        "getall_unsafe_idiom", {False: P, True: P},
        real_warning=("warnings", "[GetAll() container contract]"),
        vo_silent=True),
    # undiscovered_entity (#473): a read-only real run auto-discovers or
    # redirects; VO must predict that without a false failure.
    Row("undiscovered_none",
        _HEADER + "def Main(project, report, modifyAllowed=False):" + _NL
        + "    report.Info('ok')" + _NL,
        "undiscovered_entity", {False: P, True: P},
        discovery_entities=("POSOperations",)),
    Row("undiscovered_auto_discoverable", _POS_MODULE,
        "undiscovered_entity", {False: W, True: R},
        real_warning=("discovery_note", "Auto-discovered"),
        discovery_entities=("POSOperations",)),
    Row("undiscovered_unresolved_redirect", _POS_MODULE,
        "undiscovered_entity", {False: R, True: R},
        discovery_entities=("LexEntryOperations",)),
]


def row_by_id(row_id: str) -> Row:
    return next(r for r in ROWS if r.id == row_id)


@pytest.fixture
def env(monkeypatch, tmp_path):
    """The deterministic host. `get_api_index` is NOT patched here: each run
    passes its index to `run_module`, the single place that swaps it."""
    install_env(monkeypatch, tmp_path)
    return monkeypatch


def _row_index(row: Row):
    if row.index is not None:
        return row.index
    if row.discovery_entities is not None:
        return _FakeIndex(row.discovery_entities)
    return None


def _run(monkeypatch, row: Row, *, write_enabled: bool, validate_only: bool) -> dict:
    """One run of one row on a fresh session (a read-only real run
    auto-discovers and mutates the session, so it must not poison the paired
    validate-only run)."""
    fresh_session(monkeypatch)
    # healthy is per-row: re-pin the server-health read for this run.
    monkeypatch.setattr("flextoolsmcp.server.validators.validate_server_state", lambda: {
        "is_healthy": row.healthy,
        "issues": [] if row.healthy else [("error", "api_index not loaded")]})
    index = _row_index(row)
    skip = (row.skip_api_check if row.skip_api_check is not None
            else row.discovery_entities is None)
    extra = dict(row.extra_args)
    if not write_enabled:
        extra.update(row.extra_args_read_only)
    return parse(run_module(
        row.code, write_enabled=write_enabled, validate_only=validate_only,
        skip_api_check=skip, index=index,
        # One unrelated prior discovery keeps a write run past the
        # zero-discovery api_discovery_required gate, so a per-entity gate is
        # the one under test.
        discovered=({"OtherOperations.GetAll"}
                    if (row.prior_discovery or row.discovery_entities is not None) else None),
        api_mode=row.api_mode, extra=extra))


def vo_verdict(data: dict, gate: str, silent_ok: bool = False) -> Verdict:
    entry = next((c for c in data["checks"] if c["gate"] == gate), None)
    if entry is None and silent_ok:
        return P
    assert entry is not None, f"validate-only reported no {gate!r} gate: {data['checks']}"
    if not entry["passed"]:
        return R
    return W if (entry.get("note") or entry.get("advisory")) else P


def _warning_present(data: dict, evidence: Tuple[str, str]) -> bool:
    key, prefix = evidence
    value = data.get(key)
    if isinstance(value, list):
        return any(isinstance(w, str) and w.startswith(prefix) for w in value)
    return isinstance(value, str) and value.startswith(prefix)


def real_verdict(data: dict, row: Row) -> Verdict:
    # A read-only graceful redirect is status "ok" with executed False: the
    # module was NOT run, which is a reject-equivalent for parity.
    if data.get("discovery_redirect") and data.get("executed") is False:
        return R
    if data.get("error_code") == row.error_code:
        return R
    assert not data.get("error_code"), (
        f"real run rejected at a different gate than {row.gate!r}: {data}")
    if row.real_warning and _warning_present(data, row.real_warning):
        return W
    return P


@pytest.mark.parametrize("write_enabled", [False, True], ids=["read_only", "write"])
@pytest.mark.parametrize("row", ROWS, ids=lambda r: r.id)
def test_validate_only_and_real_run_agree(env, tmp_path, row, write_enabled):
    if row.surface:
        install_fake_flexicon_surface(env, tmp_path)
    real = real_verdict(_run(env, row, write_enabled=write_enabled, validate_only=False), row)
    vo_data = _run(env, row, write_enabled=write_enabled, validate_only=True)
    vo = vo_verdict(vo_data, row.gate, silent_ok=row.vo_silent)
    if row.vo_silent:
        assert all(c["gate"] != row.gate for c in vo_data["checks"]), (
            f"{row.gate} must be silent (no entry) in {row.api_mode} mode")
    assert real == row.expected[write_enabled], (
        f"real run drifted from table: {real} (row {row.id}, write={write_enabled})")
    assert vo == real, (
        f"{row.gate} write_enabled={write_enabled}: validate-only says {vo.value}, "
        f"real run says {real.value}")


def test_rows_name_every_table_a_gate_with_both_modes():
    """Every T001 Table A gate has a named row with a verdict for BOTH write
    and read-only runs; an unlisted gate is a hole in the pin."""
    named = {r.gate for r in ROWS}
    assert named == set(TABLE_A_GATES), (
        f"missing: {set(TABLE_A_GATES) - named}; unknown: {named - set(TABLE_A_GATES)}")
    for r in ROWS:
        assert set(r.expected) == {False, True}, r.id
        assert all(isinstance(v, Verdict) for v in r.expected.values()), r.id


def test_validate_only_reports_every_table_a_gate(env):
    """A stable-mode module with the getall idiom and discovery on makes
    validate-only emit an entry for every Table A gate (getall_unsafe_idiom
    appears only when it fires, and only in stable mode)."""
    row = Row("all_gates_probe", _STABLE_GETALL_MODULE, "syntax", {False: P, True: P},
              index=PinIndex(), skip_api_check=False, prior_discovery=True,
              api_mode="flexlibs_stable")
    data = _run(env, row, write_enabled=False, validate_only=True)
    assert {c["gate"] for c in data["checks"]} >= set(TABLE_A_GATES)


# ---------------------------------------------------------------------------
# Discovery-state side-effect freedom (#49/#473)
# ---------------------------------------------------------------------------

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
    row = row_by_id(row_id)
    fresh_session(env)
    # run_module adopts the project into the session before it diverts to
    # validate-only; adopt it up front so the snapshot compares discovery only.
    execution_mod.session_state.project_name = "TestProj"
    execution_mod.session_state.discovered_apis = {"OtherOperations.GetAll"}
    before = _session_snapshot()
    run_module(row.code, write_enabled=write_enabled, validate_only=True,
               skip_api_check=False, index=_row_index(row))
    assert _session_snapshot() == before


def test_validate_only_undiscovered_notes(env):
    def entry(row_id: str) -> dict:
        data = _run(env, row_by_id(row_id), write_enabled=False, validate_only=True)
        return next(c for c in data["checks"] if c["gate"] == "undiscovered_entity")

    auto = entry("undiscovered_auto_discoverable")
    assert auto["passed"] is True
    assert "would auto-discover POSOperations" in auto["note"]
    redirect = entry("undiscovered_unresolved_redirect")
    assert redirect["passed"] is False
    assert "would redirect to discovery" in redirect["note"]
    assert "rather than run" in redirect["note"]


# ---------------------------------------------------------------------------
# Multi-gate fixtures. Assertions are by gate NAME and error_code only.
# ---------------------------------------------------------------------------

def _failed_gates(vo_data: dict) -> set:
    return {c["gate"] for c in vo_data["checks"] if not c["passed"]}


def _passed_by_gate(vo_data: dict) -> dict:
    """gate -> passed, for every checks[] entry. Order-independent on purpose:
    the checks[] order changes in #487 and is pinned only by name elsewhere."""
    return {c["gate"]: c["passed"] for c in vo_data["checks"]}


# Every gate a multi-gate fixture can emit (getall_unsafe_idiom is absent: it
# only emits in flexlibs_stable mode). Used to pin `passed` for EVERY gate, so
# a change to any one verdict (not just the named failing gates) is caught.
_ALL_GATES_PASSING = {
    gate: True for gate in (
        "syntax", "server_state", "partial_module_structure",
        "top_level_main_invocation", "unknown_import", "deprecated_member",
        "atomic_property_iteration", "reflection_bypass", "unprotected_writes",
        "casting", "api_discovery_required", "undiscovered_entity",
        "undefined_variables", "missing_imports", "wrong_library_imports",
        "invalid_api_chain", "unknown_method", "nested_unit_of_work",
        "hvo_literal_write_risk", "raw_addcustomfield_write_risk",
    )
}


def _passed_with(**failing: bool) -> dict:
    expected = dict(_ALL_GATES_PASSING)
    expected.update(failing)
    return expected


def _multi(code: str, **kw) -> Row:
    return Row("multi", code, "syntax", {False: P, True: P}, **kw)




def test_multi_gate_hvo_and_acf_on_a_write_run(env):
    """Both write-risk gates fail in validate-only; the real run short-circuits
    at the FIRST one in production order (acf before hvo)."""
    row = _multi(HVO_AND_ACF_MODULE)
    vo = _run(env, row, write_enabled=True, validate_only=True)
    assert {"hvo_literal_write_risk", "raw_addcustomfield_write_risk"} <= _failed_gates(vo)
    assert _passed_by_gate(vo) == _passed_with(
        hvo_literal_write_risk=False, raw_addcustomfield_write_risk=False)
    real = _run(env, row, write_enabled=True, validate_only=False)
    assert real["error_code"] == "raw_addcustomfield_write_risk"


def test_multi_gate_hvo_and_acf_on_a_read_only_run(env):
    """Read-only: neither rejects; both warn, in today's RM warning order."""
    row = _multi(HVO_AND_ACF_MODULE)
    vo = _run(env, row, write_enabled=False, validate_only=True)
    for gate in ("hvo_literal_write_risk", "raw_addcustomfield_write_risk"):
        assert vo_verdict(vo, gate) is W
    assert _passed_by_gate(vo) == _passed_with()  # both warn: passed stays True
    real = _run(env, row, write_enabled=False, validate_only=False)
    assert "error_code" not in real
    tags = [w.split("]")[0] + "]" for w in real["warnings"]
            if w.startswith(("[hvo stability]", "[raw AddCustomField]"))]
    assert tags == ["[hvo stability]", "[raw AddCustomField]"], (
        "today's RM warning order (RM_WARNING_ORDER must preserve it)")




def test_multi_gate_fixable_casting_then_later_failure_read_only(env):
    """Read-only: RM auto-fixes the casting problem, then rejects at the later
    gate. Validate-only must report the later gate failed (by name). It does
    #489: validate-only's casting verdict is a pass with a would-auto-fix note
    (also pinned in test_vo_predicts_auto_fixes__updated_by_489)."""
    row = _multi(CASTING_FIXABLE_THEN_UNDEFINED, index=PinIndex(), skip_api_check=True)
    real = _run(env, row, write_enabled=False, validate_only=False)
    assert real["error_code"] == "undefined_variables"
    vo = _run(env, row, write_enabled=False, validate_only=True)
    assert "undefined_variables" in _failed_gates(vo)
    # #489: the fixable casting problem is a pass (with a would-auto-fix note);
    # only the later gate fails, matching the real run.
    assert _passed_by_gate(vo) == _passed_with(undefined_variables=False)


def test_multi_gate_casting_then_later_failure_write_run(env):
    """Write runs never auto-fix: the real run rejects at casting, before the
    later gate. Validate-only reports both."""
    row = _multi(CASTING_FIXABLE_THEN_UNDEFINED, index=PinIndex(), skip_api_check=True)
    real = _run(env, row, write_enabled=True, validate_only=False)
    assert real["error_code"] == "casting_issues_detected"
    vo = _run(env, row, write_enabled=True, validate_only=True)
    assert {"casting", "undefined_variables"} <= _failed_gates(vo)
    assert _passed_by_gate(vo) == _passed_with(casting=False, undefined_variables=False)


# ---------------------------------------------------------------------------
# ISOLATED intended-change tests. A later 1b ticket updates exactly ONE of
# these (named in the test name); nothing above may need to change.
# ---------------------------------------------------------------------------

def test_today_vo_checks_order__updated_by_487(env):
    """Validate-only checks[] order. #487 changed it from the old hand-written
    order (nested_unit_of_work and the two write-risk gates last) to
    run_module's production order; this is the only test that pins it."""
    row = Row("order_probe", _STABLE_GETALL_MODULE, "syntax", {False: P, True: P},
              index=PinIndex(), skip_api_check=False, prior_discovery=True,
              api_mode="flexlibs_stable")
    data = _run(env, row, write_enabled=False, validate_only=True)
    assert [c["gate"] for c in data["checks"]] == [
        "syntax", "server_state", "partial_module_structure",
        "top_level_main_invocation", "unknown_import", "deprecated_member",
        "atomic_property_iteration", "reflection_bypass",
        "nested_unit_of_work", "unprotected_writes",
        "raw_addcustomfield_write_risk", "hvo_literal_write_risk",
        "casting", "api_discovery_required", "undiscovered_entity",
        "undefined_variables", "missing_imports", "wrong_library_imports",
        "invalid_api_chain", "unknown_method", "getall_unsafe_idiom",
    ]


# `result = entry.HeadWord` is a known-pattern, error-tier, fixable casting
# problem; `project.LexEntrys` is a high-confidence, single-candidate typo.
FIXABLE_CASTING = "result = entry.HeadWord" + _NL
FIXABLE_TYPO = "project.LexEntrys.GetAll()" + _NL


def test_vo_predicts_auto_fixes__updated_by_489(env):
    """#489 (was today's false failure): validate-only reports passed:true at the
    casting and invalid_api_chain gates, with a "would auto-fix" note that names
    the fix, for problems a read-only real run silently auto-fixes and runs."""
    for code, gate, named in (
        (FIXABLE_CASTING, "casting", "ILexEntry(entry).HeadWord"),
        (FIXABLE_TYPO, "invalid_api_chain", "LexEntry"),
    ):
        row = _multi(code, index=PinIndex(), skip_api_check=True)
        real = _run(env, row, write_enabled=False, validate_only=False)
        assert "error_code" not in real and real["success"] is True, (gate, real)
        assert real["auto_fixes_applied"], (gate, real)
        vo = _run(env, row, write_enabled=False, validate_only=True)
        entry = next(c for c in vo["checks"] if c["gate"] == gate)
        assert entry["passed"] is True, (gate, entry)
        assert entry["note"].startswith("would auto-fix:"), (gate, entry)
        assert named in entry["note"], (gate, entry)
        assert vo["status"] == "validated"


class _D1Index(PinIndex):
    """PinIndex plus an ILexEntry that has `HeadWords` but not `HeadWord`: the
    cast the casting fix inserts then fails the attribute-typo check. The
    casting fix is chosen from KNOWN_CASTING_PATTERNS (not from this index),
    so the PRE-fix code has no typo and the fix is accepted."""

    liblcm = {"entities": {
        **PinIndex.liblcm["entities"],
        "ILexEntry": {"properties": [{"name": "HeadWords"}], "methods": []},
    }}


def test_post_fix_recheck_is_the_full_decision__d1_updated_by_488(env):
    """D1 (accepted in ADR-0001), updated by #488. BEFORE #488 run_module
    rechecked the patched code after a casting auto-fix with the NARROW
    `detect_casting_needs_compat` (no typo merge), so this read-only run, whose
    patched code the FULL casting decision rejects, ran anyway. NOW the loop
    rechecks from the first gate with the full decision, so the run is rejected
    at casting, on the typo the cast exposed. That is the intended, stricter
    outcome: a module that ran before may now be rejected.

    The rejection is at the SAME gate as the fix (casting), not an earlier one,
    so it does not carry the auto-fix note (only an earlier-gate rejection does;
    see tests/test_preflight_module.py)."""
    import ast
    index = _D1Index()
    row = _multi(FIXABLE_CASTING, index=index, skip_api_check=True)
    real = _run(env, row, write_enabled=False, validate_only=False)
    assert real["status"] == "error", real
    assert real["error_code"] == "casting_issues_detected", real
    assert [i["kind"] for i in real["casting_issues"]] == ["interface_attribute_typo"]
    assert "auto_fix_note" not in real and "auto_fixes_applied" not in real
    # Prove the fixture: the patched code passes the narrow recheck but the
    # full decision finds the typo the cast exposed.
    patched = "from SIL.LCModel import ILexEntry" + _NL + "result = ILexEntry(entry).HeadWord" + _NL
    tree = ast.parse(patched)
    narrow = pf_helpers.detect_casting_needs_compat(patched, index.casting_index, tree, index)
    full = pf_helpers.compute_casting_decision(patched, index.casting_index, tree, index)
    assert narrow["has_casting_issues"] is False
    assert full["has_casting_issues"] is True and full["has_error_severity"] is True
    assert [i["kind"] for i in full["casting_issues"]] == ["interface_attribute_typo"]
