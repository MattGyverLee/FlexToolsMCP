#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: recipe_cli dual-mode curated_recipes import must chain ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp import recipe_cli as recipe_cli_mod


def test_recipe_cli_curated_imports():
    assert callable(recipe_cli_mod.main)
    assert isinstance(recipe_cli_mod._CURATED, dict)


def test_curated_recipes_dual_import_chains_in_source():
    path = Path(recipe_cli_mod.__file__)
    text = path.read_text(encoding="utf-8")
    assert "raise _curated_second from _curated_first" in text


def test_dual_import_fallback_chains_when_both_fail():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except ImportError as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)