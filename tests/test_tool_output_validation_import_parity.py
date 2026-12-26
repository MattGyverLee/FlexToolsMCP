#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: tool_output_validation dual-mode imports match handler parity (issue #805)."""

from pathlib import Path

import pytest

from flextoolsmcp import tool_output_validation as tov_mod
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _module_text() -> str:
    return Path(tov_mod.__file__).read_text(encoding="utf-8")


def test_tool_output_validation_module_still_imports():
    assert "flextools_run_module" in tov_mod._STRUCTURED_OUTPUT_TOOLS
    assert tov_mod.TOOLS


def test_registry_import_block_catches_valueerror_on_package_tier():
    text = _module_text()
    head, tail = text.split("async def _capture_payloads_async", 1)[0], text
    assert head.count("except (ImportError, ValueError) as _dual_first_exc") >= 1
    assert "from .server.tool_definitions import TOOLS" in head
    assert "from server.tool_definitions import TOOLS" in head
    capture = tail.split("async def _capture_payloads_async", 1)[1]
    assert capture.count("except (ImportError, ValueError) as _dual_first_exc") >= 1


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