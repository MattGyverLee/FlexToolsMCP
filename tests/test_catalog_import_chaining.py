#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: catalog dual-mode imports must chain ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import catalog as catalog_mod


def test_catalog_module_still_imports():
    assert callable(catalog_mod.handle_list_categories)
    assert callable(catalog_mod.handle_list_projects)


def test_catalog_dual_imports_chain_in_source():
    path = Path(catalog_mod.__file__)
    text = path.read_text(encoding="utf-8")
    assert text.count("raise second_exc from first_exc") >= 5
    header = text[: text.index("get_api_index = safe_import_api_index")]
    assert "except ImportError:\n    from server" not in header
    projects_block_start = text.index("async def handle_list_projects")
    projects_block = text[projects_block_start : projects_block_start + 2000]
    assert "raise second_exc from first_exc" in projects_block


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