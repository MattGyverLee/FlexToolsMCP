#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: recipe_cli __package__ import ladders match ValueError fallthrough parity (#891)."""

from pathlib import Path

import pytest

from flextoolsmcp import recipe_cli as recipe_cli_mod


def _dual_import_fallback(primary, fallback):
    try:
        return primary()
    except (ImportError, ValueError) as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_recipe_cli_module_still_imports():
    assert callable(recipe_cli_mod.main)
    assert recipe_cli_mod._local_recipes is not None
    assert isinstance(recipe_cli_mod._CURATED, dict)


def test_package_tier_blocks_catch_valueerror():
    text = Path(recipe_cli_mod.__file__).read_text(encoding="utf-8")
    markers = (
        "from .recipe_files import find_scrub_lines, render_draft",
        "from .server import local_recipes as _local_recipes",
        "from .curated_recipes import CURATED_RECIPES as _CURATED",
        "from .recipe_files import load_recipe_library",
    )
    for marker in markers:
        start = text.index(marker)
        block = text[max(0, start - 80) : start + 420]
        assert "except (ImportError, ValueError)" in block, marker
        assert "raise" in block and "from" in block


def test_script_tier_else_blocks_degrade_on_valueerror():
    text = Path(recipe_cli_mod.__file__).read_text(encoding="utf-8")
    for anchor in (
        "else:\n    try:\n        from server import local_recipes",
        "else:\n    try:\n        from curated_recipes import CURATED_RECIPES",
    ):
        start = text.index(anchor)
        block = text[start : start + len(anchor) + 220]
        assert "except (ImportError, ValueError)" in block, anchor


def test_valueerror_on_package_tier_falls_through():
    result = _dual_import_fallback(
        lambda: (_ for _ in ()).throw(
            ValueError("relative import with no known parent package")
        ),
        lambda: "script-tier-ok",
    )
    assert result == "script-tier-ok"


def test_valueerror_chains_when_fallback_also_fails():
    with pytest.raises(ImportError) as excinfo:
        _dual_import_fallback(
            lambda: (_ for _ in ()).throw(ValueError("package tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("script tier failed")),
        )
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)