#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: env_config dual-mode import matches handler ValueError fallthrough (#807)."""

from pathlib import Path

import pytest

from flextoolsmcp import env_config
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _module_text() -> str:
    return Path(env_config.__file__).read_text(encoding="utf-8")


def test_env_config_module_still_imports():
    assert callable(env_config.load_project_env)
    assert env_config.OBSOLETE_ENV_VARS


def test_load_project_env_ladder_catches_valueerror_on_package_tier():
    text = _module_text()
    marker = "def load_project_env"
    block = text[text.index(marker) :]
    assert "except (ImportError, ValueError) as _file_utils_first:" in block
    assert "from .file_utils import get_project_root" in block
    assert "from file_utils import get_project_root" in block
    assert "raise _file_utils_second from _file_utils_first" in block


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