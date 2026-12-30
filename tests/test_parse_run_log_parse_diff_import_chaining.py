#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse/run_log parse_diff entry imports must chain failures (#1014)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import run_log as run_log_handler


def test_parse_diff_handler_source_has_dual_mode_diff_imports():
    text = Path(run_log_handler.__file__).read_text(encoding="utf-8")
    start = text.index("async def handle_flextools_parse_diff(")
    block = text[start : start + 1800]
    assert "from ...parse.diff import RunNotComparable, compare_runs" in block
    assert "except (ImportError, ValueError) as _pd_first_exc:" in block
    assert "from server.parse.diff import RunNotComparable, compare_runs" in block
    assert "raise _pd_second_exc from _pd_first_exc" in block
    assert "from ...parse.fingerprint import ScopeMismatch" in block
    assert "except (ImportError, ValueError) as _sm_first_exc:" in block
    assert "from server.parse.fingerprint import ScopeMismatch" in block
    assert "raise _sm_second_exc from _sm_first_exc" in block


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