#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: admin lazy kernel dual-mode imports must chain errors (deferred-issues §3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import admin as admin_mod


def test_admin_module_still_imports():
    assert callable(admin_mod.handle_start)


_LAZY_KERNEL_IMPORT_MARKERS = (
    "def _ops_logger():",
    "if resolved and resolved != project_name:",
    "[SESSION-CONFIGURED]",
)


@pytest.mark.parametrize("marker", _LAZY_KERNEL_IMPORT_MARKERS)
def test_lazy_kernel_import_markers_chain_in_source(marker: str):
    text = Path(admin_mod.__file__).read_text(encoding="utf-8")
    idx = text.index(marker)
  # import blocks sit just above the log line for SESSION-CONFIGURED
    if marker == "[SESSION-CONFIGURED]":
        block = text[max(0, idx - 420) : idx + 40]
    else:
        block = text[idx : idx + 640]
    assert "from ..kernel import" in block
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block


def test_three_kernel_lazy_blocks_updated():
    text = Path(admin_mod.__file__).read_text(encoding="utf-8")
    needle = "from ..kernel import get_operations_logger"
    count = text.count(needle)
    assert count >= 2
    assert text.count("except (ImportError, ValueError) as first_exc:") >= 3


def test_dual_import_fallback_valueerror_fallthrough():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ValueError("no known parent package")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "no known parent package" in str(excinfo.value.__cause__)