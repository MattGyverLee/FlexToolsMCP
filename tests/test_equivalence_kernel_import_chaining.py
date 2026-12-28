#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: equivalence kernel/response_keys dual-mode imports chain ImportErrors (#667)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import equivalence as eq_mod


def test_equivalence_module_still_imports():
    assert callable(eq_mod.handle_find_wrappers_for_lcm)
    assert callable(eq_mod.handle_get_wrapper_dependencies)


def test_kernel_dual_import_block_chains_in_source():
    path = Path(eq_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ..kernel import get_api_index, session_state"
    start = text.index(marker)
    block = text[start : start + 1200]
    assert "except (ImportError, ValueError) as _kernel_first_exc:" in block
    assert "raise _kernel_second_exc from _kernel_first_exc" in block
    assert "except ImportError:\n    from server.kernel" not in block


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