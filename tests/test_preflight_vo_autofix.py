#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#489 (arch-deepening 1b/5): validate_only predicts auto-fixes.

On a READ-ONLY validate_only run the shared auto-fix loop runs and the casting /
invalid_api_chain gates report pass with a "would auto-fix: ..." note that names
the fix; later gates describe the fixed code. Nothing is applied to the session
(#49), and write runs are unchanged (no auto-fix, no note).
"""

import copy
import json

import pytest

from flextoolsmcp.server.handlers import execution as execution_mod
from preflight_pin_support import (
    CASTING_FIXABLE_THEN_UNDEFINED,
    PinIndex,
    _FakeIndex,
    _POS_MODULE,
    fresh_session,
    install_env,
    parse,
    run_module,
)

_NL = "\n"
FIXABLE_CASTING = "result = entry.HeadWord" + _NL
FIXABLE_TYPO = "project.LexEntrys.GetAll()" + _NL
# Unfixable (an attribute typo has no rewrite): both callers reject.
UNFIXABLE_CASTING = "d = ILexDb(project)" + _NL + "x = d.EntriesOC" + _NL
CLEAN = "x = 1" + _NL

# fixture id -> (code, gate that predicts the fix or None, text naming the fix)
FIXTURES = {
    "casting": (FIXABLE_CASTING, "casting", "ILexEntry(entry).HeadWord"),
    "typo": (FIXABLE_TYPO, "invalid_api_chain", "LexEntrys' -> 'LexEntry"),
    "casting_then_undefined": (CASTING_FIXABLE_THEN_UNDEFINED, "casting", "ILexEntry"),
    "unfixable_casting": (UNFIXABLE_CASTING, None, None),
    "clean": (CLEAN, None, None),
}


@pytest.fixture
def env(monkeypatch, tmp_path):
    install_env(monkeypatch, tmp_path)
    return monkeypatch


def _go(monkeypatch, code, *, write_enabled, validate_only, extra=None):
    fresh_session(monkeypatch)
    return parse(run_module(
        code, write_enabled=write_enabled, validate_only=validate_only,
        skip_api_check=True, index=PinIndex(), extra=extra))


def _real_rejected(real):
    return bool(real.get("error_code")) or real.get("success") is False


# validate_only gate name -> the run_module error_code of the same reject.
_REAL_CODE_OF_GATE = {"casting": "casting_issues_detected"}


@pytest.mark.parametrize("fixture_id", FIXTURES)
def test_vo_verdict_matches_the_real_runs_outcome(env, fixture_id):
    """(a) Per fixture, validate_only's verdict (validated / validation_failed,
    and WHICH gates fail) matches what run_module actually does."""
    code, _gate, _named = FIXTURES[fixture_id]
    real = _go(env, code, write_enabled=False, validate_only=False)
    vo = _go(env, code, write_enabled=False, validate_only=True)
    assert (vo["status"] == "validation_failed") == _real_rejected(real), (real, vo)
    failed = [c["gate"] for c in vo["checks"] if not c["passed"]]
    if _real_rejected(real):
        # The real run stops at its first reject: it must be vo's first failure.
        real_code = real["error_code"]
        assert failed, vo
        assert _REAL_CODE_OF_GATE.get(failed[0], failed[0]) == real_code, (failed, real_code)
    else:
        assert not failed


@pytest.mark.parametrize("fixture_id", ["casting", "typo", "casting_then_undefined"])
def test_note_names_the_fix(env, fixture_id):
    """(b) The pass carries 'would auto-fix: ...' naming the rewrite."""
    code, gate, named = FIXTURES[fixture_id]
    vo = _go(env, code, write_enabled=False, validate_only=True)
    entry = next(c for c in vo["checks"] if c["gate"] == gate)
    assert entry["passed"] is True
    assert entry["note"].startswith("would auto-fix:"), entry
    assert named in entry["note"], entry
    assert "line 1" in entry["note"], entry


def test_later_gates_are_reported_for_the_fixed_code(env):
    """After the fix the later gate still fails, and the report is for the
    patched code: casting passes, undefined_variables fails."""
    code = FIXTURES["casting_then_undefined"][0]
    vo = _go(env, code, write_enabled=False, validate_only=True)
    by_gate = {c["gate"]: c for c in vo["checks"]}
    assert by_gate["casting"]["passed"] is True
    assert by_gate["undefined_variables"]["passed"] is False
    real = _go(env, code, write_enabled=False, validate_only=False)
    assert real["error_code"] == "undefined_variables"


def test_auto_fix_argument_off_means_no_prediction(env):
    """The call's auto_fix=False is honoured exactly as run_module honours it."""
    for validate_only in (False, True):
        data = _go(env, FIXABLE_CASTING, write_enabled=False,
                   validate_only=validate_only, extra={"auto_fix": False})
        if validate_only:
            entry = next(c for c in data["checks"] if c["gate"] == "casting")
            assert entry["passed"] is False and "would auto-fix" not in json.dumps(entry)
        else:
            assert data["error_code"] == "casting_issues_detected"


@pytest.mark.parametrize("fixture_id", ["casting", "typo"])
def test_write_runs_are_unchanged_no_autofix_no_note(env, fixture_id):
    """(d) Write runs never auto-fix: no note in validate_only, and the same
    reject as the real run (casting rejects; a typo rejects at invalid_api_chain)."""
    code, gate, _ = FIXTURES[fixture_id]
    vo = _go(env, code, write_enabled=True, validate_only=True)
    entry = next(c for c in vo["checks"] if c["gate"] == gate)
    assert entry["passed"] is False
    assert "would auto-fix" not in json.dumps(vo["checks"])
    real = _go(env, code, write_enabled=True, validate_only=False)
    # The real write run's reject IS validate_only's first failing gate for
    # this fixture (casting reports as casting_issues_detected).
    first_failed = next(c["gate"] for c in vo["checks"] if not c["passed"])
    assert real["error_code"] == _REAL_CODE_OF_GATE.get(first_failed, first_failed), (
        first_failed, real)
    assert "auto_fixes_applied" not in real and "auto_fix_note" not in real


# Set by handle_run_module's request bookkeeping BEFORE preflight, on every call
# (validate_only included, and before #489): not preflight's doing.
_HANDLER_BOOKKEEPING = {"current_code_sha256", "current_code_size_bytes", "project_name"}


def _snapshot(session):
    return copy.deepcopy({k: v for k, v in vars(session).items()
                          if k not in _HANDLER_BOOKKEEPING})


@pytest.mark.parametrize("write_enabled", [False, True], ids=["read_only", "write"])
@pytest.mark.parametrize("fixture_id", ["casting", "typo", "casting_then_undefined", "clean"])
def test_validate_only_changes_nothing_on_the_session(env, fixture_id, write_enabled):
    """(c) #49 and #487 QC P2-4: validate_only leaves the session untouched in
    read-only AND write mode, including the discovery cache and op signals, even
    when it predicts an auto-fix (which a real run records a success signal for)."""
    code = FIXTURES[fixture_id][0]
    fresh_session(env)
    st = execution_mod.session_state
    st.discovered_apis = {"OtherOperations.GetAll"}
    before = _snapshot(st)
    run_module(code, write_enabled=write_enabled, validate_only=True,
               skip_api_check=False, index=PinIndex(), discovered=None)
    after = _snapshot(execution_mod.session_state)
    assert execution_mod.session_state.discovered_apis == {"OtherOperations.GetAll"}
    assert execution_mod.session_state.auto_discovered_apis == set()
    assert execution_mod.session_state.validated_apis == set()
    assert after == before


def test_real_run_does_change_the_session_so_the_test_can_fail(env):
    """Guard: the snapshot comparison can see a real read-only run's
    auto-discovery grant (the same module under validate_only changes nothing)."""
    fresh_session(env)
    before = _snapshot(execution_mod.session_state)
    run_module(_POS_MODULE, write_enabled=False, validate_only=False,
               skip_api_check=False, index=_FakeIndex(("POSOperations",)),
               discovered={"OtherOperations.GetAll"})
    assert execution_mod.session_state.auto_discovered_apis == {"POSOperations"}
    assert _snapshot(execution_mod.session_state) != before


# ---------------------------------------------------------------------------
# #489 QC P2s: note merging, combined fixes, no note on a failing gate.
# ---------------------------------------------------------------------------

def test_a_combined_casting_and_typo_script_agrees_with_the_real_run(env):
    """One script with a casting problem AND a chain typo. The casting fix is
    declined while the typo is still in the patched code (the patch must pass
    the whole re-check), and the typo fix is only tried when casting passes;
    so no fix applies. validate_only must say exactly what the real run does:
    casting fails, no note, and the real run rejects with no fix applied."""
    code = FIXABLE_CASTING + FIXABLE_TYPO
    vo = _go(env, code, write_enabled=False, validate_only=True)
    by_gate = {c["gate"]: c for c in vo["checks"]}
    assert vo["status"] == "validation_failed", vo
    assert by_gate["casting"]["passed"] is False
    assert "would auto-fix" not in json.dumps(vo["checks"]), vo
    real = _go(env, code, write_enabled=False, validate_only=False)
    assert real["error_code"] == "casting_issues_detected", real
    assert "auto_fixes_applied" not in real and "auto_fix_note" not in real, real


def _preflight_with_a_faked_casting_fix(monkeypatch, code, patched):
    """Direct preflight() with the casting fix engine faked on its owning
    module (a real fix cannot leave a warning-tier remainder behind: the patch
    must pass the whole re-check)."""
    from flextoolsmcp.server.preflight import (
        PreflightEnv, PreflightRequest, ReadOnlySession, StaticHost, autofix, preflight,
    )
    from flextoolsmcp.server.session import SessionState

    fix = {"kind": "casting", "line": 1, "original": "entry.HeadWord",
           "replacement": "ILexEntry(entry).HeadWord", "cast_interface": "ILexEntry"}
    monkeypatch.setattr(autofix, "try_auto_fix_casting",
                        lambda c, issues, api, tree: {"patched_code": patched, "fixes": [fix]})
    monkeypatch.setattr(autofix, "validate_patched_code", lambda *a, **k: True)
    report = preflight(
        PreflightRequest(code=code, write_enabled=False, api_mode="flexicon",
                         skip_api_check=True, skip_module_check=True, auto_fix=True),
        PreflightEnv(api_index=PinIndex(), session=ReadOnlySession(SessionState()),
                     host=StaticHost()))
    return next(c for c in report.checks() if c["gate"] == "casting")


def test_the_would_auto_fix_note_is_appended_to_an_existing_note(monkeypatch):
    """The casting gate already carries a note on the patched code (a surviving
    warning-tier advisory): the would-fix text is appended after it, not lost."""
    warn = "def f(ana):" + _NL + "    return ana.CategoryRA" + _NL
    entry = _preflight_with_a_faked_casting_fix(
        monkeypatch, FIXABLE_CASTING + warn,
        "result = ILexEntry(entry).HeadWord" + _NL + warn)
    assert entry["passed"] is True, entry
    head, sep, tail = entry["note"].partition("; would auto-fix:")
    assert sep and "warning-tier casting issues" in head, entry
    assert "ILexEntry(entry).HeadWord" in tail, entry


def test_a_gate_that_still_fails_on_the_patched_code_gets_no_note(monkeypatch):
    """A fix whose patched code STILL fails the trigger gate leaves the reject
    standing, so the entry must not claim "would auto-fix" (it would be false)."""
    entry = _preflight_with_a_faked_casting_fix(
        monkeypatch, FIXABLE_CASTING, FIXABLE_CASTING + "# patched" + _NL)
    assert entry["passed"] is False, entry
    assert "would auto-fix" not in json.dumps(entry), entry
