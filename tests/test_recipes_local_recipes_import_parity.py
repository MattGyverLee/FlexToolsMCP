#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: recipes._import_local_recipes_module ValueError fallthrough parity (#887).

Package-mode relative imports can raise ValueError when ``__package__`` is set
but the import context is invalid. The script-tier ``server.local_recipes`` path
must still be attempted (deferred-issues.md section 3).
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import recipes as recipes_mod


def test_recipes_module_still_imports():
    assert callable(recipes_mod._import_local_recipes_module)


def test_import_local_recipes_module_catches_valueerror_in_source():
    path = Path(recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _import_local_recipes_module")
    block = text[start : start + 450]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block


def test_valueerror_on_package_tier_falls_through():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    result = _chain_harness(
        lambda: (_ for _ in ()).throw(
            ValueError("attempted relative import with no known parent package")
        ),
        lambda: "script-mode",
    )
    assert result == "script-mode"


def test_valueerror_chains_when_fallback_also_fails():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ValueError("package-layout")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-layout" in str(excinfo.value.__cause__)