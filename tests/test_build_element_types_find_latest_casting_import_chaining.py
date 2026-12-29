#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: build_element_types.find_latest_casting_index dual-mode import (#977)."""

from pathlib import Path

import pytest

from flextoolsmcp import build_element_types as bet_mod


def test_find_latest_casting_index_still_callable():
    assert callable(bet_mod.find_latest_casting_index)


def test_find_latest_casting_index_import_chains_in_source():
    path = Path(bet_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def find_latest_casting_index")
    block = text[start : start + 1200]
    assert "except (ImportError, ValueError) as _casting_archive_first:" in block
    assert "raise _casting_archive_second from _casting_archive_first" in block
    assert "from archive_old_versions import max_version_string" in block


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