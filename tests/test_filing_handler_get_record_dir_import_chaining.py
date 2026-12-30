#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing handler lazy get_record_dir imports must chain failures (#994)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import filing as filing_handler


def test_write_plan_detail_source_has_dual_mode_record_import():
    text = Path(filing_handler.__file__).read_text(encoding="utf-8")
    start = text.index("def _write_plan_detail(")
    block = text[start : start + 1400]
    assert "from ...parse.record import get_record_dir" in block
    assert "except (ImportError, ValueError) as _plan_rec_first_exc:" in block
    assert "from server.parse.record import get_record_dir" in block
    assert "raise _plan_rec_second_exc from _plan_rec_first_exc" in block


def test_confirmed_pass_source_has_dual_mode_record_import():
    text = Path(filing_handler.__file__).read_text(encoding="utf-8")
    marker = "# FR-042 -- the run record lives outside every project folder."
    start = text.index(marker)
    block = text[start : start + 900]
    assert "from ...parse.record import get_record_dir" in block
    assert "except (ImportError, ValueError) as _fp_rec_first_exc:" in block
    assert "from server.parse.record import get_record_dir" in block
    assert "raise _fp_rec_second_exc from _fp_rec_first_exc" in block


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