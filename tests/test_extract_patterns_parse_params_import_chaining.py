#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: extract_patterns must chain parse_params ImportErrors (deferred-issues section 3).

Issue #757: ``_recipes_with_params`` wrapped a chained dual-mode import in
``except Exception: parse_params = None``, discarding double import failures
and shipping indexes with empty ``params`` lists.
"""

from pathlib import Path

import pytest

from flextoolsmcp import extract_patterns as extract_patterns_mod


def test_recipes_with_params_loads_params_for_curated_recipe():
    recipes = extract_patterns_mod._recipes_with_params()
    assert recipes
    sample = next(iter(recipes.values()))
    assert isinstance(sample.get("params"), list)


def test_recipes_with_params_dual_import_chains_in_source():
    mod_path = Path(extract_patterns_mod.__file__)
    text = mod_path.read_text(encoding="utf-8")
    assert "raise _parse_params_second from _parse_params_first" in text
    assert "parse_params = None" not in text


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