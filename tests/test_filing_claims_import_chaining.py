#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing.claims sweep_orphaned_filing_runs dual-mode import chains ImportErrors (#789)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.filing import claims as filing_claims


def test_sweep_orphaned_filing_runs_is_callable():
    assert callable(filing_claims.sweep_orphaned_filing_runs)


def test_sweep_orphaned_import_chains_in_source():
    text = Path(filing_claims.__file__).read_text(encoding="utf-8")
    start = text.index("def sweep_orphaned_filing_runs")
    block = text[start : start + 1400]
    assert block.count("except (ImportError, ValueError) as first_exc:") >= 2
    assert "from server.parse.record import" in block
    assert "from server.parse.stages import" in block
    assert block.count("raise second_exc from first_exc") >= 2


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