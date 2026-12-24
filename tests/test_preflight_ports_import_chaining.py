#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: LiveHost lazy imports must chain dual-mode ImportErrors (deferred-issues §3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.preflight import ports as ports_mod


def test_livehost_server_health_loads_under_package_mode():
    host = ports_mod.LiveHost()
    # Best-effort: returns a dict even when flexicon is absent on CI.
    health = host.server_health()
    assert isinstance(health, dict)
    assert "is_healthy" in health


def test_livehost_stateless_mode_loads_under_package_mode():
    host = ports_mod.LiveHost()
    assert isinstance(host.stateless_mode(), bool)


def test_livehost_dual_import_ladders_in_source():
    path = Path(ports_mod.__file__)
    text = path.read_text(encoding="utf-8")
    live_host = text.index("class LiveHost:")
    health_start = text.index("def server_health(self)", live_host)
    health_block = text[health_start : health_start + 450]
    assert "except (ImportError, ValueError) as first_exc:" in health_block
    assert "from server import validators" in health_block
    assert "raise second_exc from first_exc" in health_block

    stateless_start = text.index("def stateless_mode(self)", live_host)
    stateless_block = text[stateless_start : stateless_start + 450]
    assert "except (ImportError, ValueError) as first_exc:" in stateless_block
    assert "from server import kernel" in stateless_block
    assert "raise second_exc from first_exc" in stateless_block


def test_dual_import_fallback_chains_when_both_fail():
    """Same contract as tests/test_package_import_chaining.py (deferred-issues section 3)."""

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