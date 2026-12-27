#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: validators constants import matches handler ValueError parity (#821).

``validators`` is imported early on several MCP paths. The module-level
``constants`` ladder must catch ``(ImportError, ValueError)`` on the
package-mode tier so relative-import layout failures still fall through to
``server.constants`` (same pattern as #797/#819).
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import validators as validators_mod


def _dual_import_fallback(primary, fallback):
    try:
        return primary()
    except (ImportError, ValueError) as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_validators_module_still_imports():
    assert validators_mod.KNOWN_OPERATIONS is not None


def test_constants_block_catches_valueerror_on_package_tier():
    text = Path(validators_mod.__file__).read_text(encoding="utf-8")
    marker = "from .constants import ("
    start = text.index(marker)
    end = text.index("\n\n_logger = logging.getLogger", start)
    block = text[start:end]
    assert "except (ImportError, ValueError) as _dual_first_exc:" in block
    assert "from server.constants import (" in block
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