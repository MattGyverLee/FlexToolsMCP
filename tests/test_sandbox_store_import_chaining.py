#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: sandbox.store lazy dual-mode imports chain ImportErrors (#791)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.sandbox import store as sandbox_store


def test_sandbox_store_module_still_imports():
    assert callable(sandbox_store.project_current_key)


_LAZY_SITES = (
    ("def project_current_key(", "from server import parser_probe"),
    ("def _check_seedable(", "from server.parse.record import SPINE_SANDBOX"),
)


@pytest.mark.parametrize("anchor,script_tier", _LAZY_SITES)
def test_lazy_import_sites_chain_in_source(anchor: str, script_tier: str):
    text = Path(sandbox_store.__file__).read_text(encoding="utf-8")
    start = text.index(anchor)
    block = text[start : start + 1100]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert script_tier in block
    assert "raise second_exc from first_exc" in block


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
            lambda: (_ for _ in ()).throw(ImportError("package tier")),
            lambda: (_ for _ in ()).throw(ImportError("script tier")),
        )
    assert excinfo.value.__cause__ is not None
    assert "package tier" in str(excinfo.value.__cause__)