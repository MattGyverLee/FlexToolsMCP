#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: diagnostic_report module-level config import must chain errors (deferred-issues §3).

``execution.py`` and ``write_ladder.py`` chain dual-mode ``config`` imports.
``diagnostic_report.py`` used a bare ``except (ImportError, ValueError)`` that
discarded the package-mode error when the script-mode import also failed.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import diagnostic_report as diagnostic_report_mod


def test_diagnostic_report_module_still_imports():
    assert diagnostic_report_mod.REPORT_REPO_DEFAULT
    assert callable(diagnostic_report_mod.handle_prepare_report)


def test_config_import_chains_in_source():
    path = Path(diagnostic_report_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ...config import ("
    start = text.index(marker) - 4
    block = text[start : start + 750]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block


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