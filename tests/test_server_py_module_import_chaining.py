#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: server.py module-level dual-mode imports chain ImportErrors (#753)."""

from pathlib import Path

import pytest

SERVER_PY = Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "server.py"


def test_server_py_module_level_chains_local_imports():
    text = SERVER_PY.read_text(encoding="utf-8")
    start = text.index("_local_imports_begin = _time_module.time()")
    end = text.index("_local_imports_done = _time_module.time()")
    block = text[start:end]
    assert "raise _local_imports_second_exc from _local_imports_first_exc" in block
    assert "if __package__:" not in block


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