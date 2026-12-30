#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing handler run-start imports must chain failures (#998)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import filing as filing_handler


def test_handle_filing_request_source_has_dual_mode_filing_observer_imports():
    text = Path(filing_handler.__file__).read_text(encoding="utf-8")
    start = text.index("async def _handle_filing_request(")
    rest = text[start:]
    end = rest.index("\n\ndef _take_filing_backup")
    block = rest[:end]
    assert "from ...filing.client import FILING_ROLE" in block
    assert "from ...filing.observer import FilingObserver" in block
    assert "except (ImportError, ValueError) as _fo_first_exc:" in block
    assert "from server.filing.client import FILING_ROLE" in block
    assert "from server.filing.observer import FilingObserver" in block
    assert "raise _fo_second_exc from _fo_first_exc" in block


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