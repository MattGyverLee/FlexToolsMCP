#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: _legacy_candidates skeleton_storage probe chains dual-mode ImportErrors (#769)."""

from pathlib import Path

from flextoolsmcp.server import local_recipes as local_recipes_mod


def test_legacy_candidates_skeleton_import_ladder_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "# skeleton_storage default location (best-effort, read-only)."
    start = text.index(marker)
    end = text.index("\n    # Dedupe, preserve order.", start)
    block = text[start:end]
    assert "from . import skeleton_storage" in block
    assert "import skeleton_storage as _skel" in block
    assert "raise second_exc from first_exc" in block
    assert "except (ImportError, ValueError):" in block
    ladder_end = block.index("raise second_exc from first_exc") + len(
        "raise second_exc from first_exc"
    )
    between_import_and_path = block[ladder_end : block.index("cands.append(")]
    assert "except Exception" not in between_import_and_path


def test_legacy_candidates_returns_list():
    assert isinstance(local_recipes_mod._legacy_candidates(), list)