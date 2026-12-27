#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: server.py main() backup prune import chains ImportErrors (#751)."""

from pathlib import Path

import pytest

SERVER_PY = Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "server.py"


def test_server_py_main_chains_prune_backup_store_import():
    text = SERVER_PY.read_text(encoding="utf-8")
    marker = "Issue #218: prune the backup store once at startup"
    start = text.index(marker)
    block = text[start : start + 700]
    assert "raise _prune_second_exc from _prune_first_exc" in block
    assert "if __package__:" not in block.split("prune_backup_store()")[0]


def test_dual_import_fallback_chains_when_both_fail():
    def _chain(primary, fallback):
        try:
            return primary()
        except ImportError as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)