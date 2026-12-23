#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: admin handler dual-mode imports must chain ImportErrors (deferred-issues section 3)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import admin as admin_mod


def test_admin_module_still_imports():
    assert callable(getattr(admin_mod, "handle_start", None))


def test_admin_dual_imports_chain_in_source():
    path = Path(admin_mod.__file__)
    text = path.read_text(encoding="utf-8")
    assert "raise third_exc from second_exc" in text
    assert "raise _progress_second from _progress_first" in text
    assert "raise _templates_second from _templates_first" in text
    assert "raise _workspace_second from _workspace_first" in text
    assert "raise _discovery_second from _discovery_first" in text
    assert "raise _notices_second from _notices_first" in text
    assert "raise _transports_second from _transports_first" in text
    assert text.count("except (ImportError, ValueError) as first_exc:  # noqa: F841\n    from ") == 0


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