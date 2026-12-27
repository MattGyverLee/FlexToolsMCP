#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: response_models response_keys import matches handler ValueError parity (#819).

``response_models`` is pulled in at MCP startup via ``tool_definitions``. The
``response_keys`` ladder must catch ``(ImportError, ValueError)`` on the
package-mode tier so relative-import layout failures still fall through to
``server.response_keys`` (same pattern as #797/#805/#817).
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import response_models as rm_mod


def _dual_import_fallback(primary, fallback):
    try:
        return primary()
    except (ImportError, ValueError) as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_response_models_module_still_imports():
    assert rm_mod.BaseEnvelope is not None


def test_response_keys_block_catches_valueerror_on_package_tier():
    text = Path(rm_mod.__file__).read_text(encoding="utf-8")
    marker = "from .response_keys import ("
    start = text.index(marker)
    end = text.index("\ntry:\n    from ..response_utils import CONTRACT_VERSION", start)
    block = text[start:end]
    assert "except (ImportError, ValueError) as _dual_first_exc:" in block
    assert "from server.response_keys import (" in block
    assert "raise _dual_second_exc from _dual_first_exc" in block


def test_valueerror_on_package_tier_falls_through():
    result = _dual_import_fallback(
        lambda: (_ for _ in ()).throw(
            ValueError("relative import with no known parent package")
        ),
        lambda: "script-tier-ok",
    )
    assert result == "script-tier-ok"


def test_valueerror_chains_when_fallback_also_fails():
    def _package():
        raise ValueError("package tier failed")

    def _script():
        raise ImportError("script tier failed")

    with pytest.raises(ImportError) as excinfo:
        _dual_import_fallback(_package, _script)
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)