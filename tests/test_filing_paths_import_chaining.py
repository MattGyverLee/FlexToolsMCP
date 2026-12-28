#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing.paths projects_directory dual-mode import chains ImportErrors (#781)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.filing import paths as filing_paths


def test_projects_directory_loader_imports():
    assert callable(filing_paths.projects_directory)


def test_projects_directory_import_chains_in_source():
    text = Path(filing_paths.__file__).read_text(encoding="utf-8")
    start = text.index("def projects_directory()")
    block = text[start : start + 650]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "from server import project_discovery" in block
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