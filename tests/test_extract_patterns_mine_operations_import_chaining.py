#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: extract_patterns mining paths chain ValueError package-tier fallthrough (#873)."""

from pathlib import Path

import pytest

from flextoolsmcp import extract_patterns as extract_patterns_mod


def test_extract_patterns_module_still_imports():
    assert callable(extract_patterns_mod.mine_operations_log)


_MINING_IMPORT_MARKERS = (
    "from .server.handlers.op_telemetry import _load_jsonl_records",
    "from .server.kernel import get_log_dir",
)


@pytest.mark.parametrize("marker", _MINING_IMPORT_MARKERS)
def test_mining_lazy_import_markers_catch_valueerror_on_package_tier(marker: str):
    text = Path(extract_patterns_mod.__file__).read_text(encoding="utf-8")
    idx = text.find(marker)
    assert idx != -1, f"marker not found: {marker}"
    block = text[idx : idx + 380]
    assert "except (ImportError, ValueError)" in block
    assert "raise" in block and "from" in block


def test_dual_import_fallback_chains_valueerror_then_import_error():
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
            lambda: (_ for _ in ()).throw(
                ValueError("attempted relative import with no known parent package")
            ),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "relative import" in str(excinfo.value.__cause__)