#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: file_utils dual-mode import matches handler ValueError fallthrough (#811)."""

from pathlib import Path

import pytest

from flextoolsmcp import file_utils
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _module_text() -> str:
    return Path(file_utils.__file__).read_text(encoding="utf-8")


def test_file_utils_module_still_imports():
    assert callable(file_utils.get_project_root)
    assert callable(file_utils.get_index_dir)


def test_json_utils_ladder_catches_valueerror_on_package_tier():
    text = _module_text()
    block = text.split("if __package__:")[1].split("else:")[0]
    assert "except (ImportError, ValueError) as _json_utils_first:" in block
    assert "from .json_utils import sort_json_arrays" in block
    assert "from json_utils import sort_json_arrays" in block
    assert "raise _json_utils_second from _json_utils_first" in block


def test_valueerror_on_package_tier_falls_through():
    def _package():
        raise ValueError("relative import with no known parent package")

    result = ih_mod._import_with_fallback(
        _package,
        lambda: "script-mode",
        primary_exceptions=(ImportError, ValueError),
    )
    assert result == "script-mode"


def test_valueerror_chains_when_fallback_also_fails():
    def _package():
        raise ValueError("package tier failed")

    def _script():
        raise ImportError("script tier failed")

    with pytest.raises(ImportError) as excinfo:
        ih_mod._import_with_fallback(
            _package,
            _script,
            primary_exceptions=(ImportError, ValueError),
        )
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)