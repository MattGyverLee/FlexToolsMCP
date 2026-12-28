#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2 #935: recipes known-recipe helpers must re-raise script-tier import ValueError."""

from pathlib import Path

from flextoolsmcp.server import recipes as recipes_mod


def test_iter_known_recipes_re_raises_valueerror_before_fail_open():
    path = Path(recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _iter_known_recipes()")
    block = text[start : start + 500]
    assert "except (ImportError, ValueError):\n        raise" in block
    assert "except ImportError:\n        raise" not in block


def test_known_recipes_with_origin_re_raises_valueerror_before_fail_open():
    path = Path(recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _known_recipes_with_origin()")
    block = text[start : start + 650]
    assert "except (ImportError, ValueError):\n        raise" in block


def test_default_local_records_re_raises_valueerror_before_fail_open():
    path = Path(recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _default_local_records()")
    block = text[start : start + 550]
    assert "except (ImportError, ValueError):\n        raise" in block