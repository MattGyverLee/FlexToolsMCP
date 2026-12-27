#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: list_skeletons failure logger import must chain ImportErrors (deferred-issues §3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import catalog as catalog_mod


def test_catalog_module_still_imports():
    assert callable(catalog_mod.handle_list_skeletons)


def test_list_skeletons_logger_import_chains_in_source():
    path = Path(catalog_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("async def handle_list_skeletons")
    block = text[start : start + 2000]
    assert "get_operations_logger" in block
    assert "raise second_exc from first_exc" in block
    assert "except (ImportError, ValueError):\n            from server.kernel" not in block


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