#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse/summary _batch_block COUNTER_DIVERGENCES import must chain failures (#1008)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import summary as summary_handler


def test_batch_block_source_has_dual_mode_counter_divergences_import():
    text = Path(summary_handler.__file__).read_text(encoding="utf-8")
    start = text.index("def _batch_block(")
    block = text[start : start + 1600]
    assert "from ...parse.record import COUNTER_DIVERGENCES" in block
    assert "except (ImportError, ValueError) as _cd_first_exc:" in block
    assert "from server.parse.record import COUNTER_DIVERGENCES" in block
    assert "raise _cd_second_exc from _cd_first_exc" in block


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