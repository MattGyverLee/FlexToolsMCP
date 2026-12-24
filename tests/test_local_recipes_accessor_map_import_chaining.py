#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: local_recipes._accessor_map must not swallow chained imports (#765)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import local_recipes as local_recipes_mod


def test_local_recipes_module_still_imports():
    assert callable(local_recipes_mod._accessor_map)


def test_accessor_map_import_not_wrapped_by_broad_except_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _accessor_map")
    end = text.index("\ndef _entities_from_code", start)
    block = text[start:end]
    val_end = block.index("raise second_exc from first_exc") + len(
        "raise second_exc from first_exc"
    )
    before_kernel = block[val_end : block.index("import kernel as _k")]
    assert "except Exception" not in before_kernel
    kern_end = block.index(
        "raise second_exc from first_exc", block.index("import kernel as _k")
    ) + len("raise second_exc from first_exc")
    before_get_index = block[kern_end : block.index("api_index = _k.get_api_index()")]
    assert "except Exception" not in before_get_index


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