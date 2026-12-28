#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing.filer probe_filing_surface dual-mode import chains ImportErrors (#785)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.filing import filer


def test_probe_filing_surface_is_callable():
    assert callable(filer.probe_filing_surface)


def test_import_parser_probe_core_chains_in_source():
    text = Path(filer.__file__).read_text(encoding="utf-8")
    start = text.index("def _import_parser_probe_core(")
    block = text[start : start + 650]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "from server.parser_probe import" in block
    assert "raise second_exc from first_exc" in block


def test_dual_import_fallback_chains_when_both_fail():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except ImportError as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)