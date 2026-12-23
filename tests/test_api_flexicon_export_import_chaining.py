#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: api.py dual-mode flexicon_analyzer export helper import (issue #709)."""

import ast
from pathlib import Path

API_PY = (
    Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "server" / "handlers" / "api.py"
)


def _flexicon_export_import_block_source() -> str:
    tree = ast.parse(API_PY.read_text(encoding="utf-8"))
    source = API_PY.read_text(encoding="utf-8")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        segment = ast.get_source_segment(source, node)
        if segment and "extract_flexicon_top_level_exports_from_init" in segment:
            return segment
    raise AssertionError("extract_flexicon_top_level_exports_from_init import block not found")


def test_api_py_chains_flexicon_analyzer_export_import():
    block = _flexicon_export_import_block_source()
    assert "raise _flexicon_exports_second from _flexicon_exports_first" in block
    assert "from flextoolsmcp.flexicon_analyzer import" not in block


def test_api_py_module_has_no_lazy_flextoolsmcp_flexicon_import():
    text = API_PY.read_text(encoding="utf-8")
    assert "from flextoolsmcp.flexicon_analyzer import" not in text