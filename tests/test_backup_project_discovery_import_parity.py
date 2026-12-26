#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: backup.py project_discovery import matches ValueError fallthrough parity (#825).

Package-mode relative imports can raise ValueError when ``__package__`` is set
but the import context is invalid. The script-tier ``project_discovery`` path
must still be attempted (deferred-issues.md section 3).
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import backup as backup_mod


def test_backup_module_still_imports():
    assert callable(backup_mod.perform_pre_write_backup)


def test_project_discovery_import_catches_valueerror_in_source():
    path = Path(backup_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from .project_discovery import get_project_fwdata_path"
    start = text.index(marker)
    block = text[start : start + 350]
    assert "except (ImportError, ValueError) as _dual_first_exc:" in block
    assert "raise _dual_second_exc from _dual_first_exc" in block


def test_valueerror_on_package_tier_falls_through():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    result = _chain_harness(
        lambda: (_ for _ in ()).throw(
            ValueError("relative import with no known parent package")
        ),
        lambda: "script-mode",
    )
    assert result == "script-mode"


def test_valueerror_chains_when_fallback_also_fails():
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
            lambda: (_ for _ in ()).throw(ValueError("package tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("script tier failed")),
        )
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)