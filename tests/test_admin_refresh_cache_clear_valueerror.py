#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: admin refresh_indexes cache clear must re-raise script-tier ValueError (#923)."""

from pathlib import Path

ADMIN_PY = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "flextoolsmcp"
    / "server"
    / "handlers"
    / "admin.py"
)


def test_handle_refresh_indexes_cache_clear_reraises_valueerror_in_source():
    text = ADMIN_PY.read_text(encoding="utf-8")
    marker = "stores negative results, so files the refresh just wrote would"
    start = text.index(marker)
    block = text[start : start + 700]
    assert "clear_file_discovery_cache" in block
    assert "raise second_exc from first_exc" in block
    assert "except (ImportError, ValueError):\n            raise" in block
    assert "except Exception:\n            pass" in block