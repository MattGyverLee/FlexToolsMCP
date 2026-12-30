#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse/run_log summary build_report import must chain failures (#1012)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import run_log as run_log_handler


def test_summary_section_source_has_dual_mode_build_report_import():
    text = Path(run_log_handler.__file__).read_text(encoding="utf-8")
    start = text.index('if section == "summary":')
    block = text[start : start + 2200]
    assert "from ...signals.report import build_report" in block
    assert "except (ImportError, ValueError) as _br_first_exc:" in block
    assert "from server.signals.report import build_report" in block
    assert "raise _br_second_exc from _br_first_exc" in block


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