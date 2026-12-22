#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: diagnostic_health dual-mode imports must chain ImportErrors (deferred-issues section 3).

``response_utils`` and ``op_telemetry`` already chain; six module-level
``file_utils`` / ``workspace_check`` / ``project_*`` / ``parser_probe`` /
``backup`` fallbacks were still bare ``except (ImportError, ValueError)``
blocks that discard the package-relative traceback when the server-tier import
also fails.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import diagnostic_health as dh_mod


def test_diagnostic_health_module_still_imports():
    assert callable(getattr(dh_mod, "handle_flextools_health", None))


def test_diagnostic_health_dual_imports_chain_in_source():
    path = Path(dh_mod.__file__)
    text = path.read_text(encoding="utf-8")
    assert "raise _file_utils_second from _file_utils_first" in text
    assert "raise _workspace_second from _workspace_first" in text
    assert "raise _project_access_second from _project_access_first" in text
    assert "raise _project_queue_second from _project_queue_first" in text
    assert "raise _parser_second from _parser_first" in text
    assert "raise _backup_second from _backup_first" in text
    # Module-level dual-mode blocks are chained; a late handler-local __version__
    # fallback may still use a bare except.
    module_top = text.split("def handle_flextools_health")[0]
    assert module_top.count("except (ImportError, ValueError):\n") == 0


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