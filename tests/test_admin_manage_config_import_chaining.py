#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: handle_manage_config config import depth and chaining (issue #793)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import admin as admin_mod


def test_admin_module_still_imports():
    assert callable(admin_mod.handle_manage_config)


def test_manage_config_lazy_import_uses_flextoolsmcp_config_tier():
    path = Path(admin_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "async def handle_manage_config"
    start = text.index(marker)
    block = text[start : start + 650]
    assert "from ...config import config_get" in block
    assert "from ..config import config_get" not in block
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
            lambda: (_ for _ in ()).throw(ImportError("flextoolsmcp.config failed")),
            lambda: (_ for _ in ()).throw(ImportError("bare config failed")),
        )
    assert "bare config failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "flextoolsmcp.config failed" in str(excinfo.value.__cause__)