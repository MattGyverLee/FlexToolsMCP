#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: diagnostic_report kernel/op_telemetry/diagnostic imports need ValueError fallthrough (#885).

Package-mode relative imports can raise ``ValueError`` when ``__package__`` is set but
the layout is wrong. Dual-mode ladders must catch that on the first tier and still
reach the ``server.*`` script tier.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import diagnostic_report as diagnostic_report_mod


def test_diagnostic_report_module_still_imports():
    assert diagnostic_report_mod.REPORT_REPO_DEFAULT
    assert callable(diagnostic_report_mod.handle_prepare_report)


def test_kernel_op_telemetry_diagnostic_imports_chain_in_source():
    path = Path(diagnostic_report_mod.__file__)
    text = path.read_text(encoding="utf-8")

    def _block(anchor: str, *, span: int = 800) -> str:
        start = text.index(anchor) - 4
        return text[start : start + span]

    kernel = _block("from ..kernel import get_operations_logger")
    assert "except (ImportError, ValueError) as first_exc:" in kernel
    assert "raise second_exc from first_exc" in kernel

    telemetry = _block("from .op_telemetry import _load_jsonl_records")
    assert "except (ImportError, ValueError) as first_exc:" in telemetry
    assert "raise second_exc from first_exc" in telemetry

    diagnostic = _block("from ..diagnostic import reconstruct")
    assert "except (ImportError, ValueError) as first_exc:" in diagnostic
    assert "raise second_exc from first_exc" in diagnostic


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
            lambda: (_ for _ in ()).throw(ValueError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)