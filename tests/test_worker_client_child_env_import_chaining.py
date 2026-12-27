#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: worker_client._child_env dual-mode import chains ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.parse import worker_client as worker_client_mod


def test_worker_client_module_still_imports():
    assert worker_client_mod.SHARED_ROLE
    assert callable(worker_client_mod.ParseWorkerClient)


def test_child_env_import_chains_in_source():
    path = Path(worker_client_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "def _child_env() -> dict:"
    start = text.index(marker)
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