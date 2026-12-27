#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: flexicon_analyzer dual-mode imports chain ImportErrors (issue #687)."""

from pathlib import Path

import pytest

from flextoolsmcp.flexicon_analyzer import infer_unified_output_behavior

REPO = Path(__file__).resolve().parents[1]
FLEXICON_ANALYZER = REPO / "src" / "flextoolsmcp" / "flexicon_analyzer.py"


def _chain_harness(primary, fallback):
    try:
        return primary()
    except ImportError as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_dual_import_fallback_chains_when_both_fail():
    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)


def test_flexicon_analyzer_package_import_block_chains_in_source():
    text = FLEXICON_ANALYZER.read_text(encoding="utf-8")
    assert "raise _flexicon_analyzer_second from _flexicon_analyzer_first" in text
    assert "except (ImportError, ValueError) as _flexicon_analyzer_first:" in text


def test_flexicon_analyzer_still_imports():
    assert callable(infer_unified_output_behavior)