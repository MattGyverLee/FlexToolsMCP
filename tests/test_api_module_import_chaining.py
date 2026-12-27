#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: api.py module-level dual-mode imports chain ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import api as api_mod


def test_api_handler_module_still_imports():
    assert callable(getattr(api_mod, "handle_get_object_api", None))


def test_api_module_level_dual_imports_chain_in_source():
    path = Path(api_mod.__file__)
    text = path.read_text(encoding="utf-8")
    assert "raise _api_kernel_second from _api_kernel_first" in text
    assert "raise _curated_second from _curated_first" in text
    assert "raise _local_recipes_second from _local_recipes_first" in text
    # Bare dual-mode fallbacks for these blocks should be gone.
    assert "except ImportError:\n    from server.kernel import get_api_index" not in text
    assert "except ImportError:\n    import curated_deprecations" not in text
    assert "except ImportError:\n    from server import local_recipes" not in text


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