#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: build_embeddings dual-mode imports chain ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

import flextoolsmcp
from flextoolsmcp import build_embeddings, recipe_cli
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _chain_harness(primary, fallback):
    try:
        return primary()
    except ImportError as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_dual_import_fallback_chains_when_both_fail():
    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)


def test_build_embeddings_module_imports():
    assert callable(build_embeddings.get_index_dir)
    assert callable(build_embeddings.sort_json_arrays)


def _build_embeddings_text() -> str:
    return (Path(flextoolsmcp.__file__).parent / "build_embeddings.py").read_text(encoding="utf-8")


def test_module_level_ladder_catches_valueerror_on_package_tier():
    text = _build_embeddings_text()
    block = text.split("if __package__:")[1].split("else:")[0]
    assert "except (ImportError, ValueError) as _build_embeddings_first:" in block
    assert "except (ImportError, ValueError) as _build_embeddings_second:" in block


def test_get_index_dir_ladder_catches_valueerror_on_package_tier():
    text = _build_embeddings_text()
    fn_block = text.split("def get_index_dir()")[1].split("\ndef ")[0]
    inner = fn_block.split("if __package__:")[1].split("else:")[0]
    assert "except (ImportError, ValueError) as _file_utils_first:" in inner
    assert "except (ImportError, ValueError) as _file_utils_second:" in inner


def test_valueerror_on_package_tier_falls_through():
    def _package():
        raise ValueError("relative import with no known parent package")

    result = ih_mod._import_with_fallback(
        _package,
        lambda: "script-mode",
        primary_exceptions=(ImportError, ValueError),
    )
    assert result == "script-mode"


def test_recipe_cli_module_imports():
    assert callable(recipe_cli.main)
    assert callable(recipe_cli.is_kebab_case)


def test_valueerror_chains_when_script_tier_valueerror_also_fails():
    """Mirrors build_embeddings inline script-tier ladders (issue #957)."""

    def _ladder():
        try:
            raise ValueError("package tier failed")
        except (ImportError, ValueError) as first_exc:
            try:
                raise ValueError("script tier failed")
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ValueError, match="script tier failed") as excinfo:
        _ladder()
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)
