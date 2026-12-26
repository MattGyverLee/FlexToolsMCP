#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: refresh dual-mode import matches handler ValueError fallthrough (#809)."""

from pathlib import Path

import pytest

from flextoolsmcp import refresh
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _module_text() -> str:
    return Path(refresh.__file__).read_text(encoding="utf-8")


def test_refresh_module_still_imports():
    assert callable(refresh.load_env)
    assert callable(refresh.get_versioned_output_path)


def test_refresh_utils_ladder_catches_valueerror_on_package_tier():
    text = _module_text()
    block = text.split("if __package__:")[1].split("else:")[0]
    assert "except (ImportError, ValueError) as _refresh_utils_first:" in block
    assert "from .json_utils import sort_json_arrays" in block
    assert "from file_utils import get_project_root, get_index_dir" in block
    assert "raise _refresh_utils_second from _refresh_utils_first" in block


def test_load_env_ladder_catches_valueerror_on_package_tier():
    text = _module_text()
    marker = "def load_env():"
    block = text[text.index(marker) : text.index("def extract_version_from_json")]
    assert "except (ImportError, ValueError) as _env_config_first:" in block
    assert "from .env_config import emit_obsolete_env_warnings, load_project_env" in block
    assert "raise _env_config_second from _env_config_first" in block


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