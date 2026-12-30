#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse/run_log summary project_change import must chain failures (#1018)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import run_log as run_log_handler


def test_summary_section_source_has_dual_mode_project_change_import():
    text = Path(run_log_handler.__file__).read_text(encoding="utf-8")
    start = text.index('if section == "summary":')
    block = text[start : start + 2600]
    assert "from ...parse.project_change import PROJECT_CHANGED_WARNING" in block
    assert "except (ImportError, ValueError) as _pc_first_exc:" in block
    assert "from server.parse.project_change import PROJECT_CHANGED_WARNING" in block
    assert "raise _pc_second_exc from _pc_first_exc" in block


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
    assert isinstance(excinfo.value.__cause__, ValueError)