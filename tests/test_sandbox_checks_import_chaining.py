#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: sandbox_checks._sandbox_role dual-mode import must chain ImportErrors (deferred-issues section 3)."""

import builtins
from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import sandbox_checks as sc_mod


def test_sandbox_checks_module_still_imports():
    assert callable(sc_mod._sandbox_role)


def test_sandbox_role_dual_import_chain_in_source():
    path = Path(sc_mod.__file__)
    text = path.read_text(encoding="utf-8")
    assert "from server.sandbox import client as sandbox_client" in text
    assert "raise second_exc from first_exc" in text


def test_sandbox_role_fail_open_returns_default_when_imports_missing(monkeypatch):
    real_import = builtins.__import__

    def _fail_sandbox_client(name, *args, **kwargs):
        if "sandbox" in name and "client" in name:
            raise ImportError(f"cannot import {name}")
        if name in ("server.sandbox", "flextoolsmcp.server.sandbox"):
            raise ImportError(f"cannot import {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fail_sandbox_client)
    assert sc_mod._sandbox_role() == "sandbox"