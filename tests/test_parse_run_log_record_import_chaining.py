#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse/run_log record helpers must chain import failures (#1016)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import run_log as run_log_handler


def test_log_record_helpers_source_has_dual_mode_record_imports():
    text = Path(run_log_handler.__file__).read_text(encoding="utf-8")
    lr_start = text.index("def _log_record(")
    lr_block = text[lr_start : lr_start + 900]
    assert "from ...parse.record import RunRecord, is_valid_run_id" in lr_block
    assert "except (ImportError, ValueError) as _lr_first_exc:" in lr_block
    assert "from server.parse.record import RunRecord, is_valid_run_id" in lr_block
    assert "raise _lr_second_exc from _lr_first_exc" in lr_block

    rnf_start = text.index("def _run_not_found(")
    rnf_block = text[rnf_start : rnf_start + 900]
    assert "from ...parse.record import list_run_ids" in rnf_block
    assert "except (ImportError, ValueError) as _rnf_first_exc:" in rnf_block
    assert "from server.parse.record import list_run_ids" in rnf_block
    assert "raise _rnf_second_exc from _rnf_first_exc" in rnf_block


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