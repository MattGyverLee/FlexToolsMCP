#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing handler confirmed-pass SHARED_ROLE imports must chain failures (#1004)."""

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
FILING_HANDLER = REPO / "src/flextoolsmcp/server/handlers/parse/filing.py"


def test_handle_filing_request_source_has_dual_mode_shared_role_imports():
    text = FILING_HANDLER.read_text(encoding="utf-8")
    start = text.index("async def _handle_filing_request(")
    block = text[start:]
    assert block.count("from ...parse.worker_client import SHARED_ROLE") == 2
    assert block.count("from server.parse.worker_client import SHARED_ROLE") == 2
    assert block.count("except (ImportError, ValueError) as _l0_sr_first_exc:") == 1
    assert block.count("except (ImportError, ValueError) as _preopen_sr_first_exc:") == 1
    assert "raise _l0_sr_second_exc from _l0_sr_first_exc" in block
    assert "raise _preopen_sr_second_exc from _preopen_sr_first_exc" in block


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