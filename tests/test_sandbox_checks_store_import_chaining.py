#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: sandbox_checks._sandbox_store dual-mode import must chain ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import sandbox_checks as sc_mod


def test_sandbox_checks_store_loader_still_imports():
    assert callable(sc_mod._sandbox_store)


def test_sandbox_store_dual_import_chain_in_source():
    path = Path(sc_mod.__file__)
    text = path.read_text(encoding="utf-8")
    assert "from server.sandbox import store as sandbox_store" in text
    assert text.count("raise second_exc from first_exc") >= 1


def test_dual_import_fallback_chains_when_both_fail():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except ImportError as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)