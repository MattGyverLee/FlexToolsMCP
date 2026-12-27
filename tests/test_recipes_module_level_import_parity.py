#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: recipes.py module-level imports match handler ValueError parity (issue #889)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import recipes as recipes_mod
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def test_recipes_module_still_imports():
    assert isinstance(recipes_mod.CURATED_RECIPES, dict)
    assert recipes_mod._extract_code_terms is not None


def test_curated_recipes_block_catches_valueerror_on_package_tier():
    text = Path(recipes_mod.__file__).read_text(encoding="utf-8")
    marker = "from ..curated_recipes import CURATED_RECIPES"
    start = text.index(marker)
    end = text.index("\n\ntry:", start)
    block = text[start - len("try:\n    ") : end]
    assert "except (ImportError, ValueError) as _curated_first:" in block
    assert "raise _curated_second from _curated_first" in block


def test_recipe_files_block_catches_valueerror_on_package_tier():
    text = Path(recipes_mod.__file__).read_text(encoding="utf-8")
    marker = "from ..recipe_files import extract_code_terms as _extract_code_terms"
    start = text.index(marker)
    end = text.index("\n\ndef _normalize", start)
    block = text[start - len("try:\n    ") : end]
    assert "except (ImportError, ValueError) as _recipe_files_first:" in block
    assert "raise _recipe_files_second from _recipe_files_first" in block


def test_valueerror_on_package_tier_falls_through():
    def _package():
        raise ValueError("relative import with no known parent package")

    result = ih_mod._import_with_fallback(
        _package,
        lambda: "script-mode",
        primary_exceptions=(ImportError, ValueError),
    )
    assert result == "script-mode"


def test_valueerror_chains_when_fallback_also_fails():
    def _package():
        raise ValueError("package tier failed")

    def _script():
        raise ImportError("script tier failed")

    with pytest.raises(ImportError) as excinfo:
        ih_mod._import_with_fallback(
            _package,
            _script,
            primary_exceptions=(ImportError, ValueError),
        )
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)