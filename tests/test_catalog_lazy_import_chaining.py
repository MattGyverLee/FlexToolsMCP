#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: catalog lazy recipe import blocks must chain ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import catalog as catalog_mod


def test_catalog_module_still_imports():
    assert callable(catalog_mod.handle_list_recipes)
    assert callable(catalog_mod._list_all_merged)


def test_catalog_lazy_dual_imports_chain_in_source():
    path = Path(catalog_mod.__file__)
    text = path.read_text(encoding="utf-8")
    merged_start = text.index("def _list_all_merged")
    merged_block = text[merged_start : merged_start + 600]
    assert "_shipped = {}" not in merged_block
    assert "raise second_exc from first_exc" in merged_block

    full_row_start = text.index("def _list_full_row")
    full_row_block = text[full_row_start : full_row_start + 900]
    assert "raise second_exc from first_exc" in full_row_block
    assert "except (ImportError, ValueError):\n        raise" in text[
        full_row_start : full_row_start + 1200
    ]

    rank_start = text.index("from ..recipes import rank_recipes")
    rank_block = text[rank_start - 80 : rank_start + 400]
    assert "raise second_exc from first_exc" in rank_block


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