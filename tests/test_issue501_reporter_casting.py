#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Issue #501: report.Result() was rejected on write runs as a casting issue.

`Result` is also a property of IScrCheckRun, and the casting-index scan matched
on the member name without excluding the runner's reporter.
"""

import pytest

import preflight_pin_support as pin
from flextoolsmcp.server import APIIndex, get_index_dir
from flextoolsmcp.server.validators import detect_casting_needs

REPORTER_METHODS = [
    "Info", "Warning", "Error", "Blank", "Debug", "FileURL", "Result",
    "ProgressStart", "ProgressUpdate", "ProgressStop",
]

# Only `Result` collides in today's shipped index; make every name collide so
# the test pins the receiver rule rather than the current index contents.
COLLIDING_INDEX = {
    "properties": {
        name: {"requires_cast_from": ["ICmObject"], "defined_on": ["IScrCheckRun"]}
        for name in REPORTER_METHODS
    },
}

ISSUE_REPRO = (
    "if modifyAllowed:\n"
    "    for r in project.PhonRules.GetAll():\n"
    "        project.PhonRules.SetDisabled(r, True)\n"
    "report.Result({'a': 1})\n"
)


@pytest.fixture(scope="module")
def real_index():
    idx = APIIndex.load(get_index_dir())
    idx.ensure_casting_index_loaded()
    assert "Result" in idx.casting_index["properties"], "the collision this issue is about is gone"
    return idx


def _flagged(code, index):
    return [i["property"] for i in detect_casting_needs(code, index)["casting_issues"]]


@pytest.mark.parametrize("method", REPORTER_METHODS)
def test_reporter_method_is_not_a_casting_issue(method):
    assert _flagged(f"report.{method}('x')\n", COLLIDING_INDEX) == []


@pytest.mark.parametrize("method", REPORTER_METHODS)
def test_same_member_on_another_receiver_is_still_flagged(method):
    assert _flagged(f"x = run.{method}\n", COLLIDING_INDEX) == [method]


def test_reporter_call_does_not_hide_a_real_result_access(real_index):
    """Issues are de-duplicated by property name, so an exempt reporter call
    must not stand in for the LCM access that follows it."""
    code = "report.Result({'a': 1})\nx = run.Result\n"
    issues = detect_casting_needs(code, real_index.casting_index)["casting_issues"]
    assert [(i["property"], i["line"]) for i in issues] == [("Result", 2)]


@pytest.mark.parametrize("validate_only", [False, True])
def test_issue_repro_passes_preflight_on_a_write_run(monkeypatch, tmp_path, real_index, validate_only):
    pin.install_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        pin.execution_mod, "perform_pre_write_backup",
        lambda *_a, **_k: {"path": None, "created": False, "skipped_reason": "test"})
    payload = pin.parse(pin.run_module(
        ISSUE_REPRO, write_enabled=True, validate_only=validate_only,
        skip_module_check=True, index=real_index, extra={"confirmed": True}))
    if validate_only:
        assert payload["status"] == "validated", payload
    else:
        assert payload.get("success") is True, payload


def test_lcm_result_access_is_still_rejected_on_a_write_run(monkeypatch, tmp_path, real_index):
    pin.install_env(monkeypatch, tmp_path)
    payload = pin.parse(pin.run_module(
        ISSUE_REPRO + "x = r.Result\n", write_enabled=True,
        skip_module_check=True, index=real_index, extra={"confirmed": True}))
    assert payload["error_code"] == "casting_issues_detected", payload
