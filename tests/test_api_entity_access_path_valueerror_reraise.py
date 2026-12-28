#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2 #927: api._entity_access_path must re-raise script-tier import ValueError."""

from pathlib import Path

from flextoolsmcp.server.handlers import api as api_mod


def test_entity_access_path_re_raises_valueerror_before_fail_open():
    path = Path(api_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ..validators import _accessor_to_ops_map"
    start = text.index(marker)
    block = text[start - 80 : start + 450]
    assert "raise second_exc from first_exc" in block
    assert "except (ImportError, ValueError):\n        raise" in block
    assert "except ImportError:\n        raise" not in block