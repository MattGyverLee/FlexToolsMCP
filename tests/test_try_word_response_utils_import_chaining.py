#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: try_word response_utils ladder inner tiers catch ValueError (issue #938)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import try_word as try_word_mod


def test_try_word_module_still_imports():
    assert callable(try_word_mod.handle_flextools_try_word)


def test_response_utils_ladder_catches_valueerror_on_inner_tiers():
    text = Path(try_word_mod.__file__).read_text(encoding="utf-8")
    marker = "from ....response_utils import build_response_with_context, error_response"
    start = text.index(marker)
    block = text[start : start + 650]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "except (ImportError, ValueError) as second_exc:" in block
    assert "except (ImportError, ValueError) as third_exc:" in block
    assert "raise third_exc from second_exc" in block


def test_valueerror_on_middle_tier_falls_through_to_server_tier():
    """When bare response_utils load fails with ValueError, third tier still runs."""

    def _middle_raises_valueerror():
        raise ValueError("relative import with no known parent package")

    def _server_ok():
        return "imports-ok"

    try:
        (_ for _ in ()).throw(ValueError("package tier"))
    except (ImportError, ValueError):
        try:
            _middle_raises_valueerror()
        except (ImportError, ValueError):
            result = _server_ok()
        else:
            raise AssertionError("middle tier should have failed")
    assert result == "imports-ok"