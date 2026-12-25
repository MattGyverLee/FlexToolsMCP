#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parser_probe versioning import matches handler parity (issue #801)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import parser_probe as parser_probe_mod
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _versioning_import_block() -> str:
    text = Path(parser_probe_mod.__file__).read_text(encoding="utf-8")
    marker = "from .versioning import get_resolved_fieldworks_dir"
    start = text.index(marker)
    block = text[start - len("try:\n    ") :]
    end = block.index("\n\n", block.index("raise _dual_second_exc"))
    return block[: end + 1]


def test_parser_probe_module_still_imports():
    assert callable(parser_probe_mod.discover_generate_hc_config)


def test_parser_probe_versioning_import_catches_valueerror_on_package_tier():
    block = _versioning_import_block()
    assert "except (ImportError, ValueError) as _dual_first_exc" in block
    assert "from server.versioning import get_resolved_fieldworks_dir" in block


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