#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: _sandbox_role must not crash when import layout raises ValueError (#911)."""

import builtins

from flextoolsmcp.server.handlers.parse import sandbox_checks as sc_mod


def test_sandbox_role_returns_default_when_import_raises_valueerror(monkeypatch):
    """ValueError leaking past the inner ladder must fail-open, not abort."""
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if "sandbox" in name and "client" in name:
            raise ValueError("relative import with no known parent package")
        if fromlist and any("client" in f for f in fromlist) and "sandbox" in name:
            raise ValueError("relative import with no known parent package")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert sc_mod._sandbox_role() == "sandbox"


def test_sandbox_role_outer_handler_catches_valueerror_in_source():
    from pathlib import Path

    path = Path(sc_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _sandbox_role")
    block = text[start : start + 600]
    assert 'except (ImportError, ValueError):\n        return "sandbox"' in block