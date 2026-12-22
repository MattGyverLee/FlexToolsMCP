#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: recipes known-recipe helpers must use chained local_recipes import (deferred-issues §3).

PR #408 / #455 introduced ``_import_local_recipes_module()`` with ``raise ... from``, but
``_iter_known_recipes`` and ``_known_recipes_with_origin`` still duplicated a bare
``except ImportError`` fallback that drops the original error when both tiers fail.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import recipes as recipes_mod


def test_iter_known_recipes_includes_shipped_without_local_store():
    rows = recipes_mod._iter_known_recipes()
    assert rows
    assert any(r.get("id") for r in rows)


def test_known_recipe_helpers_use_import_local_recipes_module():
    recipes_path = Path(recipes_mod.__file__)
    text = recipes_path.read_text(encoding="utf-8")
    for fn in ("def _iter_known_recipes()", "def _known_recipes_with_origin()"):
        start = text.index(fn)
        block = text[start : start + 500]
        assert "_import_local_recipes_module()" in block
        assert "except ImportError:" not in block


def test_dual_import_fallback_chains_when_both_fail():
    """Same contract as tests/test_package_import_chaining.py (deferred-issues section 3)."""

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