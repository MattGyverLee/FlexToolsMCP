#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: recipe_validator dual-mode imports catch ValueError on package tier (issue #875)."""

from pathlib import Path

import pytest

from flextoolsmcp import recipe_validator


def test_recipe_validator_still_imports_and_runs_minimal_check():
    assert callable(recipe_validator.validate_recipe)
    result = recipe_validator.validate_recipe({"code": "x = 1\n", "requires_write": False})
    assert result["passed"] is True


_RECIPE_FILES_MARKER = "from .recipe_files import PARAMS_END, PARAMS_START, find_scrub_lines, parse_params"
_VALIDATORS_MARKER = "from .server.validators import ("


@pytest.mark.parametrize(
    "marker, second_var",
    (
        (_RECIPE_FILES_MARKER, "_recipe_files_second from _recipe_files_first"),
        (_VALIDATORS_MARKER, "_validators_second from _validators_first"),
    ),
)
def test_package_tier_blocks_catch_value_error_in_source(marker: str, second_var: str):
    text = Path(recipe_validator.__file__).read_text(encoding="utf-8")
    idx = text.index(marker)
    block = text[idx : idx + 1200]
    assert "except (ImportError, ValueError) as" in block
    assert f"raise {second_var}" in block


def test_dual_import_fallback_chains_when_package_tier_raises_value_error():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ValueError("attempted relative import beyond top-level package")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "relative import" in str(excinfo.value.__cause__)