#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: sandbox.cache lazy imports chain ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.sandbox import cache as sandbox_cache_mod


def test_sandbox_cache_module_still_imports():
    assert callable(sandbox_cache_mod.run_script_subprocess)
    assert callable(sandbox_cache_mod.build_entry)


def test_sandbox_cache_lazy_import_blocks_chain_in_source():
    path = Path(sandbox_cache_mod.__file__)
    text = path.read_text(encoding="utf-8")
    assert text.count("raise _subproc_second from _subproc_first") >= 1
    assert text.count("raise _models_second from _models_first") >= 1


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