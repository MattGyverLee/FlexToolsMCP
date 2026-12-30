#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing handler lazy fingerprint_key import must chain failures (#1000)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import filing as filing_handler


def test_handle_filing_request_source_has_dual_mode_fingerprint_key_import():
    text = Path(filing_handler.__file__).read_text(encoding="utf-8")
    start = text.index("async def _handle_filing_request(")
    rest = text[start:]
    end = rest.index("\n    # (8) FR-030")
    block = rest[:end]
    assert "from ...parse.fingerprint import fingerprint_key" in block
    assert "except (ImportError, ValueError) as _fp_key_first_exc:" in block
    assert "from server.parse.fingerprint import fingerprint_key" in block
    assert "raise _fp_key_second_exc from _fp_key_first_exc" in block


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