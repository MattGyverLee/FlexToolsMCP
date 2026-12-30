#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse/run_log _drill_down_budget DrillDownBudget import must chain failures (#1010)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import run_log as run_log_handler


def test_drill_down_budget_source_has_dual_mode_clustering_import():
    text = Path(run_log_handler.__file__).read_text(encoding="utf-8")
    start = text.index("def _drill_down_budget(")
    block = text[start : start + 1200]
    assert "from ...signals.clustering import DrillDownBudget" in block
    assert "except (ImportError, ValueError) as _ddb_first_exc:" in block
    assert "from server.signals.clustering import DrillDownBudget" in block
    assert "raise _ddb_second_exc from _ddb_first_exc" in block


def test_dual_import_chains_valueerror_like_importerror():
    def _harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _harness(
            lambda: (_ for _ in ()).throw(ValueError("package tier")),
            lambda: (_ for _ in ()).throw(ImportError("script tier")),
        )
    assert excinfo.value.__cause__ is not None
    assert "package tier" in str(excinfo.value.__cause__)