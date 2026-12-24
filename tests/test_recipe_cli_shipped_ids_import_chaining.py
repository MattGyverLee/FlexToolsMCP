#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: recipe_cli._shipped_ids dual-mode load_recipe_library import chaining (#755)."""

import ast
from pathlib import Path

import pytest

from flextoolsmcp import recipe_cli


RECIPE_CLI = Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "recipe_cli.py"


def _chain_harness(primary, fallback):
    try:
        return primary()
    except ImportError as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_dual_import_fallback_chains_when_both_fail():
    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)


def test_load_recipe_library_helper_chains_in_source():
    tree = ast.parse(RECIPE_CLI.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_load_recipe_library":
            src = ast.get_source_segment(RECIPE_CLI.read_text(encoding="utf-8"), node)
            assert src is not None
            assert "raise _recipe_lib_second from _recipe_lib_first" in src
            return
    raise AssertionError("_load_recipe_library not found")


def test_shipped_ids_includes_file_library_keys():
    ids = recipe_cli._shipped_ids()
    assert isinstance(ids, set)
    assert ids, "expected shipped + file-library recipe ids"
    assert any(isinstance(k, str) and k for k in ids)