#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: execution module-level kernel sibling import must fall through ValueError (#847)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import execution as execution_mod


def test_execution_module_still_imports():
    assert callable(execution_mod.handle_run_module)
    assert callable(execution_mod.get_pattern_tracker)


def test_kernel_sibling_import_chains_in_source():
    path = Path(execution_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ..kernel import (\n        get_pattern_tracker,"
    start = text.index(marker)
    block = text[start : start + 420]
    assert "should_skip_discovery_gates" in block
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block


def test_dual_import_fallback_chains_valueerror_on_package_tier():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    sentinel = object()

    def ok_fallback():
        return sentinel

    assert (
        _chain_harness(
            lambda: (_ for _ in ()).throw(
                ValueError("attempted relative import with no known parent package")
            ),
            ok_fallback,
        )
        is sentinel
    )

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ValueError("package-tier layout broke")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-tier layout broke" in str(excinfo.value.__cause__)