#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: execution._available_projects_payload lazy import must chain errors (deferred-issues §3).

The helper backs self-healing ``available_projects`` blocks on cold ``run_module``
and ``project_not_found`` paths. Package-tier relative imports can raise ValueError
when ``execution`` is loaded outside a normal package layout; the script-tier fallback
must still run.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import execution as execution_mod


def test_execution_module_still_imports():
    assert callable(execution_mod._available_projects_payload)


def test_available_projects_payload_import_chains_in_source():
    text = Path(execution_mod.__file__).read_text(encoding="utf-8")
    marker = "from ..project_discovery import available_projects_payload"
    idx = text.index(marker)
    block = text[idx : idx + 320]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block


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
            lambda: (_ for _ in ()).throw(
                ValueError("attempted relative import beyond top-level package")
            ),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "relative import" in str(excinfo.value.__cause__)