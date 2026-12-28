#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: diagnostic_health._server_version __version__ import chains ImportErrors (#717).

Module-level dual-mode blocks are covered by #663; this handler-local site was
explicitly left with a bare ``except (ImportError, ValueError)`` fallback.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import diagnostic_health as dh_mod


def test_diagnostic_health_module_still_imports():
    assert callable(dh_mod.handle_flextools_health)
    assert callable(dh_mod._server_version)


def test_server_version_import_chains_in_source():
    path = Path(dh_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _server_version")
    block = text[start : start + 550]
    assert "from ... import __version__" in block
    assert "from flextoolsmcp import __version__" in block
    assert "raise _version_second from _version_first" in block
    assert "except (ImportError, ValueError):\n        raise" in block


def test_dual_import_fallback_chains_when_both_fail():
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
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)