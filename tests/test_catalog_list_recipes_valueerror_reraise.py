#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2 #921: catalog optional recipe blocks must re-raise script-tier import ValueError."""

from pathlib import Path

from flextoolsmcp.server.handlers import catalog as catalog_mod


def test_list_full_row_re_raises_valueerror_before_fail_open():
    path = Path(catalog_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _list_full_row")
    block = text[start : start + 1200]
    assert "except (ImportError, ValueError):\n        raise" in block
    assert "except ImportError:\n        raise" not in block


def test_list_recipes_rank_re_raises_valueerror_before_fail_open():
    path = Path(catalog_mod.__file__)
    text = path.read_text(encoding="utf-8")
    rank_start = text.index("from ..recipes import rank_recipes")
    block = text[rank_start - 200 : rank_start + 500]
    assert "except (ImportError, ValueError):\n            raise" in block