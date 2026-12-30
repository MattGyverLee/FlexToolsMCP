#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: FilingObserver.after_terminal dual-mode SHARED_ROLE import (#1002)."""

from pathlib import Path

import pytest


def test_after_terminal_shared_role_import_chains_in_source():
    text = Path(__file__).resolve().parents[1] / "src/flextoolsmcp/server/filing/observer.py"
    text = text.read_text(encoding="utf-8")
    start = text.index("async def after_terminal(")
    block = text[start : start + 1500]
    assert "except (ImportError, ValueError) as _shared_role_first_exc:" in block
    assert "from server.parse.worker_client import SHARED_ROLE" in block
    assert "raise _shared_role_second_exc from _shared_role_first_exc" in block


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
            lambda: (_ for _ in ()).throw(ValueError("package tier")),
            lambda: (_ for _ in ()).throw(ImportError("script tier")),
        )
    assert excinfo.value.__cause__ is not None
    assert "package tier" in str(excinfo.value.__cause__)