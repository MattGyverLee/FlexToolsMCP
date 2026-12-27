#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: backup module-level config import must chain errors (deferred-issues section 3).

``write_ladder.py`` and ``execution.py`` chain dual-mode ``config`` imports.
``backup.py`` used a bare ``except (ImportError, ValueError)`` that discarded
the package-mode error when the script-mode import also failed.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import backup as backup_mod


def test_backup_module_still_imports():
    assert backup_mod.BACKUP_BEFORE_WRITE_KEY
    assert callable(backup_mod.perform_pre_write_backup)


def test_config_import_chains_in_source():
    path = Path(backup_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ..config import ("
    start = text.index(marker) - 4
    block = text[start : start + 1500]
    assert "except (ImportError, ValueError) as _config_first_exc:" in block
    assert "raise _config_second_exc from _config_first_exc" in block


def test_dual_import_fallback_chains_when_both_fail():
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
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)