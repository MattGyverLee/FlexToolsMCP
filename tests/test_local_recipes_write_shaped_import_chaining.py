#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: local_recipes._code_is_write_shaped must not swallow chained imports (#763)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import local_recipes as local_recipes_mod


def test_local_recipes_module_still_imports():
    assert callable(local_recipes_mod._code_is_write_shaped)


def test_code_is_write_shaped_import_not_wrapped_by_broad_except_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _code_is_write_shaped")
    end = text.index("\ndef derive_requires_write", start)
    block = text[start:end]
    # Validators import ladder must not sit inside ``except Exception: return False``.
    val_marker = "import validators as _v"
    val_pos = block.index(val_marker)
    before_cud = block[: block.index("cud: Dict[str, Any]")]
    assert "except Exception" not in before_cud[before_cud.index("def _code_is_write_shaped") :]
    assert val_pos < block.index("cud: Dict[str, Any]")
    # Kernel import ladder must not share a try with get_api_index broad handler.
    kern_end = block.index("raise second_exc from first_exc", block.index("import kernel as _k"))
    after_kern_chain = block[kern_end:]
    assert "idx = _k.get_api_index()" in after_kern_chain
    pre_idx = after_kern_chain.split("idx = _k.get_api_index()")[0]
    assert "except Exception" not in pre_idx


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