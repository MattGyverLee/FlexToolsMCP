#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: kernel helper imports catch ValueError on package tier (issue #795)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import _import_helper as ih_mod
from flextoolsmcp.server.handlers import execution as execution_mod


def _module_text(mod) -> str:
    return Path(mod.__file__).read_text(encoding="utf-8")


def test_execution_module_still_imports():
    assert callable(execution_mod.handle_run_module)


def test_kernel_deps_helper_uses_valueerror_primary_exceptions():
    text = _module_text(ih_mod)
    marker = "def safe_import_kernel_deps"
    block = text[text.index(marker) : text.index("def safe_import_logging_helpers")]
    assert "_PACKAGE_IMPORT_EXCEPTIONS" in block
    assert "primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS" in block


def test_safe_import_kernel_deps_valueerror_falls_through_to_script_server():
    calls = []

    def _package():
        raise ValueError("relative import with no known parent package")

    def _script():
        calls.append("script")
        raise ImportError("bare response_utils missing")

    def _script_server():
        calls.append("server")
        return ("json", "sess", "logdir", "api")

    result = ih_mod._import_with_fallback(
        _package,
        lambda: ih_mod._import_with_fallback(
            _script,
            _script_server,
            primary_exceptions=ih_mod._PACKAGE_IMPORT_EXCEPTIONS,
        ),
        primary_exceptions=ih_mod._PACKAGE_IMPORT_EXCEPTIONS,
    )
    assert result == ("json", "sess", "logdir", "api")
    assert calls == ["script", "server"]


def test_valueerror_chains_when_all_kernel_tiers_fail():
    def _package():
        raise ValueError("package tier failed")

    def _script():
        raise ImportError("script tier failed")

    with pytest.raises(ImportError) as excinfo:
        ih_mod._import_with_fallback(
            _package,
            _script,
            primary_exceptions=ih_mod._PACKAGE_IMPORT_EXCEPTIONS,
        )
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)