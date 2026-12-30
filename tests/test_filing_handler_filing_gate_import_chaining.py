#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing handler lazy filing.gate import must chain failures (#996)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import filing as filing_handler


def test_evaluate_filing_gate_source_has_dual_mode_gate_import():
    text = Path(filing_handler.__file__).read_text(encoding="utf-8")
    start = text.index("async def _evaluate_filing_gate(")
    block = text[start : start + 1200]
    assert "from ...filing import gate as filing_gate" in block
    assert "except (ImportError, ValueError) as _fg_first_exc:" in block
    assert "from server.filing import gate as filing_gate" in block
    assert "raise _fg_second_exc from _fg_first_exc" in block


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