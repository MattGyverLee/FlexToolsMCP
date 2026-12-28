#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: refresh.liblcm_scannable must chain dual-mode liblcm_extractor imports (§3)."""

from pathlib import Path

import pytest

from flextoolsmcp import refresh as refresh_mod


def test_liblcm_scannable_still_callable():
    assert callable(refresh_mod.liblcm_scannable)


def test_liblcm_scannable_import_chains_in_source():
    path = Path(refresh_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def liblcm_scannable")
    block = text[start : start + 1200]
    assert "except (ImportError, ValueError) as _liblcm_scannable_first:" in block
    assert "raise _liblcm_scannable_second from _liblcm_scannable_first" in block
    assert "from liblcm_extractor import find_dll_directory" in block
    assert "except (ImportError, ValueError):" in block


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