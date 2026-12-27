#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: curated_deprecations._dump dual-mode import chains ImportErrors (deferred-issues section 3)."""

import ast
from pathlib import Path

import pytest

from flextoolsmcp import curated_deprecations as cd

CURATED_DEPRECATIONS_PY = (
    Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "curated_deprecations.py"
)


def _dump_function_import_block_source() -> str:
    tree = ast.parse(CURATED_DEPRECATIONS_PY.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_dump":
            for child in ast.walk(node):
                if isinstance(child, ast.Try):
                    src = ast.get_source_segment(
                        CURATED_DEPRECATIONS_PY.read_text(encoding="utf-8"), child
                    )
                    if src and "sort_json_arrays" in src:
                        return src
    raise AssertionError("_dump sort_json_arrays import block not found")


def test_dump_chains_json_utils_import():
    block = _dump_function_import_block_source()
    assert "raise _json_utils_second from _json_utils_first" in block


def test_dual_import_fallback_chains_when_both_fail():
    def _chain(primary, fallback):
        try:
            return primary()
        except ImportError as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)


def test_curated_deprecations_module_imports():
    assert callable(cd.deprecation_record)
    assert callable(cd.apply_to_api_index)