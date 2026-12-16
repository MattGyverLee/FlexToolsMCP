#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Issue #502: a zero LCM action count is not a no-op for writes LCM never counts.

Writing-system settings (and custom-field definitions) live outside the LCM undo
stack, so a successful change reported `no_observable_effect` and invited a re-run.
"""

import json

import pytest

import preflight_pin_support as pin
from flextoolsmcp.server import APIIndex, get_index_dir

WS_WRITE = "if modifyAllowed:\n    project.WritingSystems.SetFontSize('en', 13)\n"
RAW_WS_WRITE = (
    "lp = project.project.LangProject\n"
    "if modifyAllowed:\n"
    "    for ws in project.WritingSystems.GetAll():\n"
    "        lp.CurrentVernacularWritingSystems.Add(ws)\n"
)
COUNTED_WRITE = (
    "if modifyAllowed:\n"
    "    for entry in project.LexEntry.GetAll():\n"
    "        project.LexEntry.SetLexemeForm(entry, 'x')\n"
)


@pytest.fixture(scope="module")
def real_index():
    return APIIndex.load(get_index_dir())


@pytest.fixture
def run(monkeypatch, tmp_path, real_index):
    """One write-enabled handle_run_module call whose faked run reports `count`."""
    pin.install_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        pin.execution_mod, "perform_pre_write_backup",
        lambda *_a, **_k: {"path": None, "created": False, "skipped_reason": "test"})

    def _run(code, count):
        async def fake(path, timeout_seconds=None, **_k):
            body = {"success": True, "messages": [], "lcm_undoable_action_count": count}
            return {"stdout": "===FLEXTOOLS_RESULT_JSON===\n" + json.dumps(body),
                    "stderr": "", "timeout": False, "returncode": 0}

        monkeypatch.setattr(pin.execution_mod, "run_script_async", fake)
        payload = pin.parse(pin.run_module(
            code, write_enabled=True, skip_module_check=True, index=real_index,
            extra={"confirmed": True}))
        assert payload.get("success") is True, payload
        return payload.get("effect_check")

    return _run


@pytest.mark.parametrize("code, call", [
    (WS_WRITE, "WritingSystemOperations.SetFontSize (line 2)"),
    (RAW_WS_WRITE, "lp.CurrentVernacularWritingSystems.Add (line 4)"),
])
def test_writing_system_change_is_unconfirmed_not_a_no_op(run, code, call):
    check = run(code, 0)
    assert check["verdict"] == "effect_unconfirmed"
    assert call in check["note"]
    assert "could not be confirmed" in check["note"]
    assert "before re-running" in check["note"]


def test_writing_system_change_next_to_a_counted_write_is_unconfirmed(run):
    """The zero may be the counted write's, but the script still changed a
    writing system, so it must not be told that nothing happened."""
    check = run(WS_WRITE + COUNTED_WRITE, 0)
    assert check["verdict"] == "effect_unconfirmed"
    assert "any other write" in check["note"]


def test_counted_write_with_zero_actions_keeps_the_143_advisory(run):
    assert run(COUNTED_WRITE, 0)["verdict"] == "no_observable_effect"


def test_positive_count_attaches_no_zero_count_advisory(run):
    check = run(WS_WRITE + COUNTED_WRITE, 3)
    assert (check or {}).get("verdict") not in ("effect_unconfirmed", "no_observable_effect")


def test_custom_field_definition_change_is_unconfirmed():
    from flextoolsmcp.server.exclusive_access import detect_exclusive_only_operations
    from flextoolsmcp.server.handlers.execution import build_effect_check_payload

    matches = detect_exclusive_only_operations("mdc.AddCustomField('LexEntry', 'X')\n", None, {})
    check = build_effect_check_payload(
        {"success": True, "lcm_undoable_action_count": 0},
        write_enabled=True, is_mutating_script=True, uncounted_writes=matches)
    assert check["verdict"] == "effect_unconfirmed" and "AddCustomField" in check["note"]
