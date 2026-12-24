#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: server.py dual-mode import chains ImportErrors (deferred-issues section 3).

Open PRs #405-#409 cover handlers, dispatch, core recipes, and the server
package tree; this module tracks remaining sites in the top-level server entry
module (liblcm reload, shutdown reap, etc.).
"""

import ast
from pathlib import Path

import pytest

SERVER_PY = Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "server.py"


def _dual_import_block_source(marker: str) -> str:
    src_text = SERVER_PY.read_text(encoding="utf-8")
    tree = ast.parse(src_text)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        src = ast.get_source_segment(src_text, node)
        if src and marker in src:
            return src
    raise AssertionError(f"{marker} import block not found")


def test_server_py_chains_clear_inherited_members_cache_import():
    block = _dual_import_block_source("clear_inherited_members_cache")
    assert "raise _dual_second_exc from _dual_first_exc" in block


def test_server_py_main_chains_aclose_runner_import():
    text = SERVER_PY.read_text(encoding="utf-8")
    marker = "Imported here rather than at module scope"
    start = text.index(marker)
    block = text[start : start + 900]
    assert "raise _aclose_second_exc from _aclose_first_exc" in block
    assert "if __package__:" not in block.split("await aclose_runner()")[0]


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