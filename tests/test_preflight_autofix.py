#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The preflight() seam after #488 (arch-deepening item 1b/4): session updates
as data, and the auto-fix loop.

Everything here calls `preflight()` directly (no handler, no host patching):

- the update rule: updates come back as data, only for the gates a real run
  reaches (up to and including the first reject), and preflight applies none;
- the auto-fix loop: read-only only, at most one casting fix and one typo fix,
  accepted under today's rule, rechecked from the first gate, and a rejection
  at a gate EARLIER than the fixed one carries the auto-fix note.
"""

import pytest

from flextoolsmcp.server.preflight import (
    PreflightEnv,
    PreflightRequest,
    ReadOnlySession,
    StaticHost,
    apply_session_updates,
    autofix,
    gates,
    preflight,
)
from flextoolsmcp.server.preflight.types import (
    GRANT_AUTO_DISCOVERED,
    GRANT_COVERED_BY_INLINE,
    OP_SIGNAL_SUCCESS,
)
from flextoolsmcp.server.session import SessionState
from preflight_pin_support import EntityTableIndex, PinIndex, POS_DISCOVERY_SNIPPET

_NL = "\n"
FIXABLE_CASTING = "result = entry.HeadWord" + _NL
FIXABLE_TYPO = "project.LexEntrys.GetAll()" + _NL
# A warning-tier casting issue: read-only runs proceed, with a success signal.
WARNING_CASTING = "def f(ana):" + _NL + "    return ana.CategoryRA" + _NL


def _run(code, *, write_enabled=False, auto_fix=True, index=None, session=None,
         skip_api_check=True):
    session = session if session is not None else SessionState()
    request = PreflightRequest(
        code=code, write_enabled=write_enabled, api_mode="flexicon",
        skip_api_check=skip_api_check, skip_module_check=True, auto_fix=auto_fix)
    report = preflight(
        request,
        PreflightEnv(api_index=index if index is not None else PinIndex(),
                     session=ReadOnlySession(session), host=StaticHost()))
    return request, report, session


def _kinds(updates):
    return [u.kind for u in updates]


# ---------------------------------------------------------------------------
# The update rule
# ---------------------------------------------------------------------------

class TestUpdateRule:
    def test_preflight_applies_nothing_it_only_returns_updates(self):
        # Read-only, one undiscovered entity that qualifies for auto-discovery.
        _request, report, session = _run(
            POS_DISCOVERY_SNIPPET, skip_api_check=False,
            index=EntityTableIndex(("POSOperations",)))
        assert GRANT_AUTO_DISCOVERED in _kinds(report.session_updates)
        assert session.auto_discovered_apis == set()
        apply_session_updates(
            session, report.session_updates, api_index=PinIndex(), code_size_bytes=10)
        assert any("POS" in e for e in session.auto_discovered_apis)

    def test_casting_warn_signal_fires_even_when_a_later_gate_rejects(self):
        code = WARNING_CASTING + "SomeInternalOperations(project)" + _NL
        _request, report, _session = _run(code)
        assert report.first_reject.gate == "undefined_variables"
        assert report.outcome("casting").passed is True
        assert _kinds(report.session_updates) == [OP_SIGNAL_SUCCESS]

    def test_grants_survive_a_later_reject(self):
        code = POS_DISCOVERY_SNIPPET + "SomeInternalOperations(project)" + _NL
        _request, report, _session = _run(
            code, skip_api_check=False, index=EntityTableIndex(("POSOperations",)))
        assert report.first_reject.gate == "undefined_variables"
        assert GRANT_AUTO_DISCOVERED in _kinds(report.session_updates)

    def test_updates_stop_at_the_first_reject(self):
        # unprotected_writes rejects BEFORE the discovery gates and the casting
        # gate, so their updates are not part of what a real run would apply.
        code = (WARNING_CASTING + "project.LexEntry.Create('x')" + _NL
                + "y = project.POS.GetAll()" + _NL)
        _request, report, _session = _run(code, skip_api_check=False)
        assert report.first_reject.gate == "unprotected_writes"
        assert report.outcome("casting") is not None  # the gate still RAN ...
        assert report.session_updates == ()           # ... its update is not owed

    def test_redirect_carries_the_inline_grant_as_data(self):
        # POSOperations cannot be auto-resolved here: a read-only redirect.
        _request, report, session = _run(
            POS_DISCOVERY_SNIPPET, skip_api_check=False,
            index=EntityTableIndex(("LexEntryOperations",)))
        assert report.first_reject.gate == "undiscovered_entity"
        assert GRANT_COVERED_BY_INLINE in _kinds(report.session_updates)
        assert session.auto_discovered_apis == set()  # nothing applied by preflight
        rejection = report.render_first_reject("op-1", {})
        assert rejection.kind == "redirect"
        assert rejection.redirect["reason"] == "undiscovered_entity"
        assert rejection.redirect["undiscovered"]

    def test_rendering_places_op_id_and_session_summary(self):
        _request, report, _session = _run(
            "x = project.POS.GetAll()" + _NL, write_enabled=True,
            skip_api_check=False)
        assert report.first_reject.gate == "api_discovery_required"
        rejection = report.render_first_reject("op-7", {"discovered": 0})
        assert rejection.extras["op_id"] == "op-7"
        assert rejection.extras["session"] == {"discovered": 0}
        assert rejection.error_code == "api_discovery_required"

    def test_the_request_is_never_mutated(self):
        request, report, _session = _run(FIXABLE_CASTING)
        assert request.code == FIXABLE_CASTING
        assert report.code != FIXABLE_CASTING

    def test_casting_reject_does_not_mutate_shared_issue_dicts(self):
        """render() enriches casting issues; shared gate data must stay stable."""
        _request, report, _session = _run(FIXABLE_CASTING, write_enabled=True)
        assert report.first_reject.gate == "casting"
        outcome = report.outcome("casting")
        assert "correct_cast_expression" not in outcome.data["casting_issues"][0]
        check_before = outcome.check()
        assert "correct_cast_expression" not in check_before["issues"][0]
        rejection = outcome.render("op-1", {})
        assert "correct_cast_expression" in rejection.extras["casting_issues"][0]
        assert "correct_cast_expression" not in outcome.data["casting_issues"][0]
        check_after = outcome.check()
        assert "correct_cast_expression" not in check_after["issues"][0]


# ---------------------------------------------------------------------------
# The auto-fix loop: switches
# ---------------------------------------------------------------------------

class TestAutoFixSwitches:
    @pytest.mark.parametrize("code", [FIXABLE_CASTING, FIXABLE_TYPO])
    def test_off_by_default(self, code):
        _request, report, _session = _run(code, auto_fix=False)
        assert report.auto_fixes is None and report.code == code
        assert report.first_reject is not None

    @pytest.mark.parametrize("code", [FIXABLE_CASTING, FIXABLE_TYPO])
    def test_write_runs_never_auto_fix_even_when_asked(self, code):
        _request, report, _session = _run(code, write_enabled=True, auto_fix=True)
        assert report.auto_fixes is None and report.code == code

    def test_casting_fix_is_accepted_and_rechecked(self):
        _request, report, _session = _run(FIXABLE_CASTING)
        assert report.passed
        assert [f["kind"] for f in report.auto_fixes] == ["casting"]
        assert "ILexEntry(entry).HeadWord" in report.code
        assert report.auto_fix_note and "[AUTO-FIX]" in report.auto_fix_note
        assert _kinds(report.session_updates) == [OP_SIGNAL_SUCCESS]

    def test_typo_fix_is_accepted_and_rechecked(self):
        _request, report, _session = _run(FIXABLE_TYPO)
        assert report.passed
        assert [f["kind"] for f in report.auto_fixes] == ["typo"]
        assert "project.LexEntry.GetAll()" in report.code
        assert _kinds(report.session_updates) == [OP_SIGNAL_SUCCESS]

    def test_the_final_report_describes_the_patched_code(self):
        _request, report, _session = _run(FIXABLE_CASTING)
        assert report.code_tree is not None
        assert "ILexEntry" in report.code


# ---------------------------------------------------------------------------
# The auto-fix loop: acceptance
# ---------------------------------------------------------------------------

class TestAcceptance:
    def test_typo_fix_that_would_add_an_unprotected_write_is_declined(self):
        # MovUp -> MoveUp turns an unknown (non-write) call into a mutating one.
        code = "project.LexEntry.MovUp(e, s)" + _NL
        _request, report, _session = _run(code)
        assert report.auto_fixes is None and report.code == code
        assert report.first_reject.gate == "unknown_method"
        assert autofix.typo_fix_introduces_unprotected_write(
            "project.LexEntry.MoveUp(e, s)" + _NL, PinIndex()) is True

    def test_fix_failing_validate_patched_code_is_declined(self, monkeypatch):
        monkeypatch.setattr(autofix, "validate_patched_code", lambda *a, **k: False)
        for code in (FIXABLE_CASTING, FIXABLE_TYPO):
            _request, report, _session = _run(code)
            assert report.auto_fixes is None and report.code == code
            assert report.first_reject is not None

    def test_a_declined_fix_leaves_the_original_rejection(self, monkeypatch):
        monkeypatch.setattr(autofix, "try_auto_fix_casting", lambda *a, **k: None)
        _request, report, _session = _run(FIXABLE_CASTING)
        assert report.first_reject.gate == "casting"
        assert report.session_updates == ()

    def test_a_non_trigger_first_reject_is_never_fixed(self):
        # unprotected_writes rejects first (an earlier gate than casting), so
        # the fixable casting problem behind it is NOT fixed: only a first
        # reject at casting / invalid_api_chain / unknown_method triggers a fix.
        code = "project.LexEntry.Create('x')" + _NL + FIXABLE_CASTING
        _request, report, _session = _run(code)
        assert report.first_reject.gate == "unprotected_writes"
        assert report.auto_fixes is None and report.code == code
        assert report.session_updates == ()

    def test_a_later_gate_failure_after_a_casting_fix_is_reported_not_fixed(self):
        code = FIXABLE_CASTING + "SomeInternalOperations(project)" + _NL
        _request, report, _session = _run(code)
        assert [f["kind"] for f in report.auto_fixes] == ["casting"]
        assert report.first_reject.gate == "undefined_variables"


# ---------------------------------------------------------------------------
# The auto-fix loop: limits
# ---------------------------------------------------------------------------

def _count_calls(monkeypatch, module, name, make_result):
    calls = []

    def fake(code, *args, **kwargs):
        calls.append(code)
        return make_result(code)

    monkeypatch.setattr(module, name, fake)
    return calls


class TestLimits:
    def test_at_most_one_casting_fix(self, monkeypatch):
        # A fix that is always accepted but never cures the issue: a loop
        # without a limit would never end.
        calls = _count_calls(
            monkeypatch, autofix, "try_auto_fix_casting",
            lambda code: {"patched_code": code + "# again" + _NL,
                          "fixes": [{"kind": "casting", "line": 1, "original": "a",
                                     "replacement": "b", "cast_interface": "I"}]})
        monkeypatch.setattr(autofix, "validate_patched_code", lambda *a, **k: True)
        _request, report, _session = _run(FIXABLE_CASTING)
        assert len(calls) == 1
        assert len(report.auto_fixes) == 1
        assert report.first_reject.gate == "casting"  # still rejected, after ONE try

    def test_at_most_one_typo_fix(self, monkeypatch):
        calls = _count_calls(
            monkeypatch, autofix, "try_auto_fix_typos",
            lambda code: {"patched_code": code + "# again" + _NL,
                          "fixes": [{"kind": "typo", "line": 1, "original": "a",
                                     "replacement": "b", "match_ratio": 1.0}]})
        monkeypatch.setattr(autofix, "validate_patched_code", lambda *a, **k: True)
        monkeypatch.setattr(
            autofix, "typo_fix_introduces_unprotected_write", lambda *a, **k: False)
        _request, report, _session = _run(FIXABLE_TYPO)
        assert len(calls) == 1
        assert len(report.auto_fixes) == 1

    def test_one_casting_fix_and_one_typo_fix_can_both_happen(self, monkeypatch):
        # Casting first, then (after the recheck from gate 1) the typo: exactly
        # two passes. (The real validate_patched_code would refuse the casting
        # patch while the typo is still in the code; stub it to reach the limit.)
        code = FIXABLE_CASTING + FIXABLE_TYPO
        monkeypatch.setattr(autofix, "validate_patched_code", lambda *a, **k: True)
        _request, report, _session = _run(code)
        assert [f["kind"] for f in report.auto_fixes] == ["casting", "typo"]
        assert report.passed
        assert _kinds(report.session_updates) == [OP_SIGNAL_SUCCESS, OP_SIGNAL_SUCCESS]

    def test_a_typo_fix_can_be_followed_by_a_casting_fix(self, monkeypatch):
        # Because the recheck starts from the first gate, the order is not fixed.
        seen = []
        real_casting = autofix.try_auto_fix_casting
        real_typos = autofix.try_auto_fix_typos

        def casting(*a, **k):
            seen.append("casting")
            return real_casting(*a, **k)

        def typos(*a, **k):
            seen.append("typo")
            return real_typos(*a, **k)

        monkeypatch.setattr(autofix, "try_auto_fix_casting", casting)
        monkeypatch.setattr(autofix, "try_auto_fix_typos", typos)
        monkeypatch.setattr(autofix, "validate_patched_code", lambda *a, **k: True)
        # The patched typo code now has a casting issue only the recheck sees.
        monkeypatch.setattr(
            gates.helpers, "compute_casting_decision",
            lambda code, ci, tree, api, **k: (
                {"has_casting_issues": False, "casting_issues": [],
                 "has_error_severity": False, "severity": None}
                if "LexEntry.GetAll" not in code else
                {"has_casting_issues": True, "has_error_severity": True,
                 "severity": "error",
                 "casting_issues": [{"line": 1, "property": "HeadWord",
                                     "severity": "error", "cast_interface": "ILexEntry",
                                     "found_at": "project.LexEntry.GetAll()",
                                     "rewrite": "ILexEntry(project.LexEntry.GetAll())",
                                     "imports_needed": [], "pattern": "x"}]}))
        _request, report, _session = _run(FIXABLE_TYPO)
        assert seen[0] == "typo" and "casting" in seen
        assert [f["kind"] for f in report.auto_fixes] == ["typo", "casting"]


# ---------------------------------------------------------------------------
# The recheck from the first gate, and the earlier-gate note
# ---------------------------------------------------------------------------

class TestRecheckFromTheFirstGate:
    def _patching_casting_fix(self, monkeypatch, patched_tail):
        monkeypatch.setattr(
            autofix, "try_auto_fix_casting",
            lambda code, issues, api, tree: {
                "patched_code": (
                    "from SIL.LCModel import ILexEntry" + _NL
                    + "result = ILexEntry(entry).HeadWord" + _NL + patched_tail),
                "fixes": [{"kind": "casting", "line": 1, "original": "entry.HeadWord",
                           "replacement": "ILexEntry(entry).HeadWord",
                           "cast_interface": "ILexEntry"}]})
        monkeypatch.setattr(autofix, "validate_patched_code", lambda *a, **k: True)

    def test_an_earlier_gate_that_now_rejects_wins_and_carries_the_note(self, monkeypatch):
        # The patch introduces a curated-deprecated member (deprecated_member
        # runs BEFORE casting): the recheck from gate 1 must catch it.
        self._patching_casting_fix(monkeypatch, "b = entry.DoNotUseForParsing" + _NL)
        _request, report, _session = _run(FIXABLE_CASTING)
        assert report.first_reject.gate == "deprecated_member"
        rejection = report.render_first_reject("op-1", {})
        assert rejection.extras["auto_fix_note"] == report.auto_fix_note
        assert "[AUTO-FIX]" in rejection.extras["auto_fix_note"]

    def test_a_later_gate_rejection_carries_the_auto_fix_note(self, monkeypatch):
        self._patching_casting_fix(monkeypatch, "SomeInternalOperations(project)" + _NL)
        _request, report, _session = _run(FIXABLE_CASTING)
        assert report.first_reject.gate == "undefined_variables"
        rejection = report.render_first_reject("op-1", {})
        assert rejection.extras["auto_fix_note"] == report.auto_fix_note
        assert "[AUTO-FIX]" in rejection.extras["auto_fix_note"]

    def test_a_same_gate_rejection_carries_the_auto_fix_note(self):
        # D1: the cast the fix inserts is rejected at casting itself.
        class _D1Index(PinIndex):
            liblcm = {"entities": {
                **PinIndex.liblcm["entities"],
                "ILexEntry": {"properties": [{"name": "HeadWords"}], "methods": []},
            }}

        _request, report, _session = _run(FIXABLE_CASTING, index=_D1Index())
        assert report.auto_fixes and report.first_reject.gate == "casting"
        rejection = report.render_first_reject("op-1", {})
        assert [i["kind"] for i in rejection.extras["casting_issues"]] == [
            "interface_attribute_typo"]
        assert rejection.extras["auto_fix_note"] == report.auto_fix_note
        assert "[AUTO-FIX]" in rejection.extras["auto_fix_note"]

    def test_no_fix_no_note(self):
        _request, report, _session = _run(
            "SomeInternalOperations(project)" + _NL)
        assert report.auto_fix_note is None
        assert "auto_fix_note" not in report.render_first_reject("op-1", {}).extras

    def test_the_recheck_runs_the_gates_on_the_patched_code(self, monkeypatch):
        seen = []
        real = gates.detect_undefined_variables

        def spy(code, tree):
            seen.append(code)
            return real(code, tree)

        monkeypatch.setattr(gates, "detect_undefined_variables", spy)
        _request, report, _session = _run(FIXABLE_CASTING)
        assert report.passed
        assert seen[0] == FIXABLE_CASTING and seen[-1] == report.code
        assert len(seen) == 2


# ---------------------------------------------------------------------------
# Through the handler: an earlier-gate rejection after a fix carries the note
# ---------------------------------------------------------------------------

def test_handler_earlier_gate_rejection_carries_the_auto_fix_note(monkeypatch, tmp_path):
    from flextoolsmcp.server.response_models import RejectionEnvelope
    from preflight_pin_support import install_env, parse, run_module

    install_env(monkeypatch, tmp_path)
    # The "fix" introduces a curated-deprecated member; deprecated_member runs
    # BEFORE casting, so the recheck from the first gate rejects there.
    monkeypatch.setattr(
        autofix, "try_auto_fix_casting",
        lambda code, issues, api, tree: {
            "patched_code": "from SIL.LCModel import ILexEntry" + _NL
            + "result = ILexEntry(entry).HeadWord" + _NL + "b = entry.DoNotUseForParsing" + _NL,
            "fixes": [{"kind": "casting", "line": 1, "original": "entry.HeadWord",
                       "replacement": "ILexEntry(entry).HeadWord",
                       "cast_interface": "ILexEntry"}]})
    monkeypatch.setattr(autofix, "validate_patched_code", lambda *a, **k: True)
    data = parse(run_module(
        FIXABLE_CASTING, write_enabled=False, skip_api_check=True,
        index=PinIndex(), extra={"auto_fix": True}))
    assert data["status"] == "error" and data["error_code"] == "deprecated_member"
    assert "[AUTO-FIX]" in data["auto_fix_note"]
    assert data["error"]["auto_fix_note"] == data["auto_fix_note"]  # nested shape too
    RejectionEnvelope(**data)  # the envelope accepts the extra key
    assert data["op_id"]


def test_handler_a_later_gate_rejection_carries_the_auto_fix_note(monkeypatch, tmp_path):
    from flextoolsmcp.server.response_models import RejectionEnvelope
    from preflight_pin_support import install_env, parse, run_module

    install_env(monkeypatch, tmp_path)
    data = parse(run_module(
        FIXABLE_CASTING + "SomeInternalOperations(project)" + _NL,
        write_enabled=False, skip_api_check=True, index=PinIndex(),
        extra={"auto_fix": True}))
    assert data["error_code"] == "undefined_variables"
    assert "[AUTO-FIX]" in data["auto_fix_note"]
    assert data["error"]["auto_fix_note"] == data["auto_fix_note"]
    RejectionEnvelope(**data)

