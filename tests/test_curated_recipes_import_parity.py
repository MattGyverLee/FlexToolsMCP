#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: curated_recipes module-level imports match handler ValueError parity (#827).

``curated_recipes`` is imported by ``server.recipes``, ``extract_patterns``, and
CI preflight tests. Both dual-mode ladders must catch ``(ImportError, ValueError)``
on the package-mode tier so layout failures fall through to script-tier imports.
"""

from pathlib import Path

import pytest

from flextoolsmcp import curated_recipes as curated_mod


def _dual_import_fallback(primary, fallback):
    try:
        return primary()
    except (ImportError, ValueError) as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_curated_recipes_module_still_imports():
    assert isinstance(curated_mod.CURATED_RECIPES, dict)
    assert curated_mod.FLEXICON_VERIFIED_VERSION


def test_curated_deprecations_block_catches_valueerror_on_package_tier():
    text = Path(curated_mod.__file__).read_text(encoding="utf-8")
    marker = "from .curated_deprecations import CURATED_DEPRECATIONS"
    start = text.index(marker)
    end = text.index("\nelse:", start)
    block = text[start:end]
    assert "except (ImportError, ValueError) as _curated_dep_first:" in block
    assert "raise _curated_dep_second from _curated_dep_first" in block


def test_recipe_files_block_catches_valueerror_on_package_tier():
    text = Path(curated_mod.__file__).read_text(encoding="utf-8")
    marker = "from .recipe_files import load_recipe_library, merge_recipes"
    start = text.index(marker)
    end = text.index("\nelse:", start)
    block = text[start:end]
    assert "except (ImportError, ValueError) as _recipe_files_first:" in block
    assert "raise _recipe_files_second from _recipe_files_first" in block


def test_valueerror_on_package_tier_falls_through():
    result = _dual_import_fallback(
        lambda: (_ for _ in ()).throw(
            ValueError("relative import with no known parent package")
        ),
        lambda: "script-tier-ok",
    )
    assert result == "script-tier-ok"


def test_valueerror_chains_when_fallback_also_fails():
    def _package():
        raise ValueError("package tier failed")

    def _script():
        raise ImportError("script tier failed")

    with pytest.raises(ImportError) as excinfo:
        _dual_import_fallback(_package, _script)
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)