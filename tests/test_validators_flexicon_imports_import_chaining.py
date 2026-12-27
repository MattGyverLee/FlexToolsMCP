#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: validators flexicon_imports lazy dual-mode imports (issue #869)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import validators


def test_detect_unknown_flexicon_imports_still_callable():
    assert callable(validators.detect_unknown_flexicon_imports)
    assert callable(validators.detect_unknown_import_error)


_FLEXICON_IMPORT_BLOCKS = (
    "from .flexicon_imports import check_imports",
    "from .flexicon_imports import diagnose_import_error",
)


@pytest.mark.parametrize("marker", _FLEXICON_IMPORT_BLOCKS)
def test_flexicon_imports_lazy_blocks_chain_in_source(marker: str):
    text = Path(validators.__file__).read_text(encoding="utf-8")
    idx = text.index(marker)
    block = text[idx : idx + 380]
    assert "except (ImportError, ValueError) as _dual_first_exc:" in block
    assert "raise _dual_second_exc from _dual_first_exc" in block


def test_dual_import_fallback_chains_when_both_fail():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ValueError("package-mode layout broken")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode layout broken" in str(excinfo.value.__cause__)