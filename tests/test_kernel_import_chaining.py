#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: kernel.py dual-mode imports chain ImportErrors (issue #711)."""

import ast
from pathlib import Path

import pytest

KERNEL_PY = Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "server" / "kernel.py"


def _try_block_source(marker: str) -> str:
    tree = ast.parse(KERNEL_PY.read_text(encoding="utf-8"))
    source = KERNEL_PY.read_text(encoding="utf-8")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        segment = ast.get_source_segment(source, node)
        if segment and marker in segment:
            return segment
    raise AssertionError(f"try block containing {marker!r} not found in kernel.py")


def test_kernel_get_index_dir_chains_dual_mode_import():
    block = _try_block_source("get_index_dir as _impl")
    assert "raise _index_dir_second_exc from _index_dir_first_exc" in block


def test_kernel_initialize_kernel_chains_apiindex_import():
    block = _try_block_source("from flextoolsmcp.server import APIIndex")
    assert "except (ImportError, ValueError) as _api_index_first_exc:" in block
    assert "raise _api_index_second_exc from _api_index_first_exc" in block


def test_kernel_initialize_kernel_reraises_import_layout_before_index_load_warning():
    text = KERNEL_PY.read_text(encoding="utf-8")
    start = text.index("def initialize_kernel()")
    block = text[start : start + 2200]
    assert "except (ImportError, ValueError):" in block
    warn_idx = block.index("Warning: Could not load API indexes")
    reraise_idx = block.rindex("except (ImportError, ValueError):", 0, warn_idx)
    assert reraise_idx < warn_idx


def test_kernel_no_package_gate_on_get_index_dir():
    text = KERNEL_PY.read_text(encoding="utf-8")
    assert "def get_index_dir()" in text
    # __package__ branching was replaced by try/except ladder (issue #711).
    idx = text.index("def get_index_dir()")
    chunk = text[idx : idx + 600]
    assert "__package__" not in chunk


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