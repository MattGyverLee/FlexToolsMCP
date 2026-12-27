#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: worker_client._child_env dual-mode import ValueError fallthrough (#877)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.parse import worker_client as worker_client_mod


def test_worker_client_module_still_imports():
    assert worker_client_mod.SHARED_ROLE
    assert callable(worker_client_mod.ParseWorkerClient)


def test_child_env_import_catches_valueerror_in_source():
    path = Path(worker_client_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "def _child_env() -> dict:"
    start = text.index(marker)
    block = text[start : start + 500]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block


def test_valueerror_on_package_tier_falls_through_to_script():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    result = _chain_harness(
        lambda: (_ for _ in ()).throw(ValueError("relative import with no known parent package")),
        lambda: "script-mode-ok",
    )
    assert result == "script-mode-ok"


def test_valueerror_chains_when_script_tier_also_fails():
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
            lambda: (_ for _ in ()).throw(ValueError("package tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("script tier failed")),
        )
    assert "script tier failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package tier failed" in str(excinfo.value.__cause__)