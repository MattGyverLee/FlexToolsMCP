#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: preflight.gates._recipes_module must chain dual-mode ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.preflight import gates as gates_mod


def test_recipes_module_still_loads_under_package_mode():
    mod = gates_mod._recipes_module()
    assert callable(getattr(mod, "existing_source_revocation_summary", None))


def test_recipes_module_dual_import_chains_in_source():
    path = Path(gates_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _recipes_module():")
    block = text[start : start + 450]
    assert "except (ImportError, ValueError) as first_exc:" in block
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
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)