#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: flexicon_analyzer package-tier dual-mode imports catch ValueError (#895)."""

from pathlib import Path

import pytest

from flextoolsmcp.flexicon_analyzer import infer_unified_output_behavior


def test_flexicon_analyzer_module_still_imports():
    assert callable(infer_unified_output_behavior)


def test_flexicon_analyzer_package_import_block_catches_valueerror():
    path = Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "flexicon_analyzer.py"
    text = path.read_text(encoding="utf-8")
    head = text.split("COMMON_LCM_PROPERTIES", 1)[0]
    assert "except (ImportError, ValueError) as _flexicon_analyzer_first:" in head
    assert "raise _flexicon_analyzer_second from _flexicon_analyzer_first" in head


def test_valueerror_on_package_tier_falls_through_to_script_tier():
    def _ladder(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    ok = object()
    assert (
        _ladder(
            lambda: (_ for _ in ()).throw(ValueError("relative import with no known parent package")),
            lambda: ok,
        )
        is ok
    )


def test_valueerror_chains_when_script_tier_fails():
    def _ladder(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _ladder(
            lambda: (_ for _ in ()).throw(ValueError("package tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("script tier failed")),
        )
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)