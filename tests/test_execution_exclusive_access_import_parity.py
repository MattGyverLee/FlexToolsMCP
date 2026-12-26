#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: execution module-level exclusive_access import ValueError fallthrough (#839)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import execution as execution_mod


def test_execution_module_still_imports():
    assert callable(execution_mod.handle_run_module)
    assert execution_mod.exclusive_access is not None


def test_exclusive_access_import_catches_valueerror_in_source():
    text = Path(execution_mod.__file__).read_text(encoding="utf-8")
    marker = "from .. import exclusive_access"
    start = text.index(marker)
    block = text[start : start + 320]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block


def test_valueerror_on_package_tier_falls_through_to_script_tier():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    sentinel = object()

    def _fallback():
        return sentinel

    assert (
        _chain_harness(
            lambda: (_ for _ in ()).throw(
                ValueError("attempted relative import with no known parent package")
            ),
            _fallback,
        )
        is sentinel
    )