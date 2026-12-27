#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: versioning.py kernel import matches handler parity (issue #797)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import versioning as versioning_mod
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _module_text() -> str:
    return Path(versioning_mod.__file__).read_text(encoding="utf-8")


def test_versioning_module_still_imports():
    assert callable(versioning_mod._log_ops_info)


def test_versioning_package_tier_catches_valueerror():
    text = _module_text()
    assert "from .kernel import operations_logger" in text
    assert "except (ImportError, ValueError) as _dual_first_exc" in text
    assert "from server.kernel import operations_logger" in text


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