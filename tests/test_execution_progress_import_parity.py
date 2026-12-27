#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: execution module-level progress_heartbeat import must chain errors (deferred-issues §3).

When the package-mode relative import raises ``ValueError`` (no parent package), the
script-tier ``server.progress`` fallback must still run. Same contract as #839
``exclusive_access``.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import execution as execution_mod


def test_execution_module_still_imports():
    assert callable(execution_mod.handle_run_module)
    assert callable(execution_mod.progress_heartbeat)


def test_progress_heartbeat_import_chains_in_source():
    path = Path(execution_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ..progress import progress_heartbeat"
    start = text.index(marker)
    block = text[start - 80 : start + 320]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "from server.progress import progress_heartbeat" in block
    assert "raise second_exc from first_exc" in block


def test_dual_import_fallback_chains_value_error_then_import_error():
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
            lambda: (_ for _ in ()).throw(
                ValueError("attempted relative import with no known parent package")
            ),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "no known parent package" in str(excinfo.value.__cause__)