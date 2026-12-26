#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: kernel session-header versioning import matches handler ValueError parity (#823).

``_emit_session_header`` lazy-loads ``versioning`` during MCP startup logging.
The package-mode tier must catch ``(ImportError, ValueError)`` so relative-import
layout failures still fall through to ``server.versioning`` (same pattern as
#797/#821).
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import kernel as kernel_mod


def _dual_import_fallback(primary, fallback):
    try:
        return primary()
    except (ImportError, ValueError) as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_kernel_module_still_imports():
    assert callable(kernel_mod._emit_session_header)


def test_emit_session_header_versioning_block_catches_valueerror_on_package_tier():
    text = Path(kernel_mod.__file__).read_text(encoding="utf-8")
    marker = "def _emit_session_header(session_id: str) -> None:"
    start = text.index(marker)
    end = text.index("\n    def _safe(", start)
    block = text[start:end]
    assert "from .versioning import (" in block
    assert "except (ImportError, ValueError) as _dual_first_exc:" in block
    assert "from server.versioning import (" in block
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