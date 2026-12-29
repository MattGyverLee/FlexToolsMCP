#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: tool_search._tools TOOLS import matches handler parity (issue #799)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import tool_search as tool_search_mod
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _tools_loader_source() -> str:
    text = Path(tool_search_mod.__file__).read_text(encoding="utf-8")
    marker = "def _tools()"
    block = text[text.index(marker) :]
    end = block.index("\n\n", block.index("return TOOLS"))
    return block[:end]


def test_tool_search_module_still_imports():
    assert callable(tool_search_mod.find_mcp_tools)


def test_tools_loader_package_tier_catches_valueerror():
    block = _tools_loader_source()
    assert "from .tool_definitions import TOOLS" in block
    assert "except (ImportError, ValueError) as _dual_first_exc" in block
    assert "from server.tool_definitions import TOOLS" in block
    assert "except (ImportError, ValueError) as _dual_second_exc" in block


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


def test_valueerror_chains_when_script_tier_valueerror_also_fails():
    """Mirrors tool_search._tools inline ladder (issue #955)."""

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