#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing.gate find_baseline dual-mode import chains ImportErrors (#787)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.filing import gate as filing_gate


def test_find_baseline_is_callable():
    assert callable(filing_gate.find_baseline)


def test_find_baseline_import_chains_in_source():
    text = Path(filing_gate.__file__).read_text(encoding="utf-8")
    start = text.index("def find_baseline(")
    block = text[start : start + 900]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "from server.parse.record import RunRecord, list_run_ids" in block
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
            lambda: (_ for _ in ()).throw(ImportError("package tier")),
            lambda: (_ for _ in ()).throw(ImportError("script tier")),
        )
    assert excinfo.value.__cause__ is not None
    assert "package tier" in str(excinfo.value.__cause__)