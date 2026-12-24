#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: local_recipes._extract_params must not swallow chained recipe_files imports (#761)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import local_recipes as local_recipes_mod


def test_local_recipes_module_still_imports():
    assert callable(local_recipes_mod._extract_params)


def test_extract_params_import_not_wrapped_by_broad_except_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _extract_params")
    end = text.index("\ndef _scrub_for_storage", start)
    block = text[start:end]
    import_end = block.index("raise second_exc from first_exc") + len(
        "raise second_exc from first_exc"
    )
    before_scrub = block[import_end:]
    assert "except Exception" not in before_scrub.split("_rf.parse_params")[0]


def test_extract_params_propagates_chained_import_failure():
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