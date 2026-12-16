#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Issue #507: exclusive-only raw LCM writes must hit the confirmation gate."""

import asyncio
import ast
import sys
from functools import lru_cache

import pytest

sys.path.insert(0, "src")

from flextoolsmcp.server import project_access  # noqa: E402
from flextoolsmcp.server.handlers import execution as execution_mod  # noqa: E402
from flextoolsmcp.server.validators import (  # noqa: E402
    build_writeability_payload,
    certify_script_readonly,
    compute_is_mutating_script,
    detect_cud_operations,
)
from test_exclusive_access_detect import load_index, main  # noqa: E402
from test_shared_mode_write_gate import (  # noqa: E402
    _access,
    _parse,
    _refuse_execution,
    _stub_env,
)


@lru_cache(maxsize=1)
def _index():
    return load_index()


def _cert_and_cud(code: str):
    tree = ast.parse(code)
    cert = certify_script_readonly(code, _index(), tree)
    cud = detect_cud_operations(code)
    return cert, cud, tree


# Shapes called out in #507 (certifier alone misses them; exclusive detector finds them).
MUTATING_RAW_SHAPES = [
    ("ws_default_font_size", main("for ws in project.WritingSystems.GetAll():\n    ws.DefaultFontSize = 13.0")),
    ("ws_default_font_name", main("ws.DefaultFontName = 'Arial'")),
    ("ws_rtl", main("ws.RightToLeftScript = True")),
    ("lp_default_vern", main("lp.DefaultVernacularWritingSystem = ws")),
    ("ws_manager_save", main("project.project.ServiceLocator.WritingSystemManager.Save()")),
    ("ws_services_delete", main("WritingSystemServices.DeleteWritingSystem(cache, ws)")),
    ("mdc_add_custom", main("mdc.AddCustomField('LexEntry', 'X')")),
    ("fd_mark_delete", main("fd.MarkForDeletion = True")),
]


@pytest.mark.parametrize("label,code", MUTATING_RAW_SHAPES, ids=[x[0] for x in MUTATING_RAW_SHAPES])
def test_writeability_flags_exclusive_raw_shapes(label, code):
    cert, cud, tree = _cert_and_cud(code)
    # Certifier/index path alone still misses these (issue #507); the shared builder must not.
    assert compute_is_mutating_script(cert, cud) is False
    payload = build_writeability_payload(code, _index(), tree, cud_info=cud, cert=cert)
    assert payload["is_mutating_script"] is True, label
    assert payload["mutations_detected"], label


@pytest.mark.parametrize(
    "body",
    [
        "size = ws.DefaultFontSize\nreport.Info(str(size))",
        "report.Info(str(ws.DefaultFontSize))",
        "x = 1\nlocal_ws = object()\nlocal_ws.DefaultFontSize = 12",
        "wsList = []\nwsList.Add(3)",
    ],
)
def test_reads_and_plain_locals_stay_non_mutating(body):
    code = main(body)
    cert, cud, tree = _cert_and_cud(code)
    payload = build_writeability_payload(code, _index(), tree, cud_info=cud, cert=cert)
    assert payload["is_mutating_script"] is False
    assert payload["mutations_detected"] == []


class _FreeAccessIndex:
    """Minimal index so wrapper SetFontSize is classified; not used for raw shapes."""

    flexicon = {
        "entities": {
            "FLExProject": {
                "methods": [],
                "properties": [
                    {"name": "WritingSystems", "return_type": "WritingSystemOperations"},
                ],
            },
            "WritingSystemOperations": {
                "access_path": "project.WritingSystems",
                "base_classes": [],
                "methods": [{"name": "SetFontSize", "is_mutating": True}, {"name": "GetAll", "is_mutating": False}],
                "properties": [],
            },
        }
    }


def test_run_module_raw_ws_assignment_needs_confirmation(monkeypatch, tmp_path):
    """Integration: same script that used to return status ok without confirmed."""
    _stub_env(monkeypatch, tmp_path, is_cud=False)
    monkeypatch.setattr(execution_mod, "get_api_index", lambda: _FreeAccessIndex())
    monkeypatch.setattr(
        project_access, "probe_project_access",
        lambda _n: _access("free", sharing=False),
    )
    _refuse_execution(monkeypatch)

    code = (
        "if modifyAllowed:\n"
        "    for ws in project.WritingSystems.GetAll():\n"
        "        ws.DefaultFontSize = 13.0\n"
    )
    data = _parse(asyncio.run(execution_mod.handle_run_module({
        "code": code,
        "project_name": "TestProj_507",
        "write_enabled": True,
        "confirmed": False,
        "skip_api_check": True,
        "skip_module_check": True,
    })))
    assert data["error_code"] == "confirmation_required"
    assert data["writeability"]["is_mutating_script"] is True
    assert any("DefaultFontSize" in (m.get("call") or "") for m in data["writeability"]["mutations_detected"])


def test_validate_only_writeability_matches_run_module(monkeypatch, tmp_path):
    """validate_only / confirmation preview must agree on is_mutating_script."""
    from test_issue49_validate_only import validate_only_checks

    code = main("ws.DefaultFontSize = 13.0")
    _, writeability = validate_only_checks(code=code, api_idx=_index())
    assert writeability["is_mutating_script"] is True
    assert any("DefaultFontSize" in m["call"] for m in writeability["mutations_detected"])