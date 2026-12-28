#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: _ops_log_candidates kernel probe chains dual-mode ImportErrors (#767)."""

from pathlib import Path

from flextoolsmcp.server import local_recipes as local_recipes_mod


def test_ops_log_candidates_kernel_import_ladder_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "# Also try kernel log dir if importable."
    start = text.index(marker)
    end = text.index("\n    seen = set()", start)
    block = text[start:end]
    assert "from . import kernel" in block
    assert "import kernel as _k" in block
    assert "raise second_exc from first_exc" in block
    assert "except (ImportError, ValueError):" in block
    # Runtime failures from get_log_dir stay best-effort; imports must not use broad except.
    ladder_end = block.index("raise second_exc from first_exc") + len(
        "raise second_exc from first_exc"
    )
    between_import_and_get_log = block[ladder_end : block.index("ld = _k.get_log_dir()")]
    assert "except Exception" not in between_import_and_get_log


def test_ops_log_candidates_returns_list():
    assert isinstance(local_recipes_mod._ops_log_candidates(), list)