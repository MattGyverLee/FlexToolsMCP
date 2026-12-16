#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Issue #507: exclusive-only raw writes require confirmation like wrapper writes."""

import json

import pytest

import preflight_pin_support as pin
from flextoolsmcp.server import APIIndex, get_index_dir
from flextoolsmcp.server.validators import build_writeability_payload, certify_script_readonly


@pytest.fixture(scope="module")
def real_index():
    return APIIndex.load(get_index_dir())


_HEADER = "from flexicon import FLExProject\n"
_MAIN = "def Main(project, report, modifyAllowed=False):\n"

RAW_WS_FONT = (
    _HEADER + _MAIN
    + "    for ws in project.WritingSystems.GetAll():\n"
    + "        ws.DefaultFontSize = 13.0\n"
)
WRAPPER_WS_FONT = _HEADER + _MAIN + "    project.WritingSystems.SetFontSize('en', 13)\n"
RAW_ADD_CF = (
    _HEADER + _MAIN
    + "    mdc = project.project.MetaDataCacheAccessor\n"
    + "    mdc.AddCustomField('LexEntry', 'ProbeField')\n"
)
READ_WS_FONT = (
    _HEADER + _MAIN
    + "    for ws in project.WritingSystems.GetAll():\n"
    + "        report.Info(str(ws.DefaultFontSize))\n"
)


class TestIssue507WriteabilityPayload:
    def test_raw_writing_system_property_is_mutating(self, real_index):
        cert = certify_script_readonly(RAW_WS_FONT, real_index)
        payload = build_writeability_payload(RAW_WS_FONT, real_index, cert=cert)
        assert payload["is_mutating_script"] is True
        assert payload["would_require"]["write_enabled"] is True
        assert any("DefaultFontSize" in (m.get("call") or "") for m in payload["mutations_detected"])

    def test_reading_writing_system_property_is_not_mutating(self, real_index):
        cert = certify_script_readonly(READ_WS_FONT, real_index)
        payload = build_writeability_payload(READ_WS_FONT, real_index, cert=cert)
        assert payload["is_mutating_script"] is False
        assert payload["mutations_detected"] == []

    def test_raw_add_custom_field_is_mutating(self, real_index):
        cert = certify_script_readonly(RAW_ADD_CF, real_index)
        payload = build_writeability_payload(RAW_ADD_CF, real_index, cert=cert)
        assert payload["is_mutating_script"] is True
        assert any("AddCustomField" in (m.get("call") or "") for m in payload["mutations_detected"])


class TestIssue507RunModuleConfirmation:
    @pytest.fixture(autouse=True)
    def _env(self, monkeypatch, tmp_path):
        pin.install_env(monkeypatch, tmp_path)

    def _run(self, code: str, *, index):
        resp = pin.parse(pin.run_module(
            code,
            write_enabled=True,
            skip_module_check=True,
            skip_api_check=True,
            index=index,
            extra={"confirmed": False},
        ))
        return resp

    def test_raw_ws_write_requires_confirmation_not_execution(self, real_index, monkeypatch):
        executed = []

        async def fake_run(*_a, **_k):
            executed.append(True)
            return {"stdout": "ok", "stderr": "", "timeout": False, "returncode": 0}

        monkeypatch.setattr(pin.execution_mod, "run_script_async", fake_run)
        data = self._run(RAW_WS_FONT, index=real_index)
        assert data.get("error_code") == "confirmation_required"
        assert executed == []

    def test_wrapper_ws_still_unprotected_writes(self, real_index, monkeypatch):
        executed = []

        async def fake_run(*_a, **_k):
            executed.append(True)
            return {"stdout": "ok", "stderr": "", "timeout": False, "returncode": 0}

        monkeypatch.setattr(pin.execution_mod, "run_script_async", fake_run)
        data = self._run(WRAPPER_WS_FONT, index=real_index)
        assert data.get("error_code") == "unprotected_writes"
        assert executed == []