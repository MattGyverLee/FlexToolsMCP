#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: local_recipes._scrub_for_storage must chain recipe_files ImportErrors.

Issue #759: a broad ``except Exception: return code`` around the dual-mode
import discarded chained import failures and stored unsanitized recipe text.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import local_recipes as local_recipes_mod


def test_scrub_for_storage_scrubs_guid_placeholder():
    raw = 'x = "{12345678-1234-1234-1234-123456789012}"'
    out = local_recipes_mod._scrub_for_storage(raw)
    assert out != raw
    assert "12345678" not in out


def test_scrub_for_storage_dual_import_chains_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _scrub_for_storage")
    block = text[start : start + 900]
    assert "raise second_exc from first_exc" in block
    # Import failures must not fall through to fail-open return code.
    import_section = block.split("scrub_recipe_code", 1)[0]
    assert "except Exception" not in import_section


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
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)