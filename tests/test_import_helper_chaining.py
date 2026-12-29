#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: dual-mode import fallbacks must chain ImportErrors (deferred-issues §3)."""

import builtins

import pytest

from flextoolsmcp.server.handlers import _import_helper as ih


def test_safe_import_chains_when_fallback_also_fails(monkeypatch):
    real_import = builtins.__import__
    calls = []

    def _import(name, globals=None, locals=None, fromlist=(), level=0):
        calls.append(name)
        if name in ("pkg.mod", "script.mod"):
            raise ImportError(f"no module named {name!r}")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _import)

    with pytest.raises(ImportError) as excinfo:
        ih.safe_import("pkg.mod", "script.mod")

    assert calls == ["pkg.mod", "script.mod"]
    assert excinfo.value.__cause__ is not None
    assert "pkg.mod" in str(excinfo.value.__cause__)


def test_import_with_fallback_preserves_success_on_primary():
    assert ih._import_with_fallback(lambda: 1, lambda: 2) == 1


def test_import_with_fallback_uses_fallback_after_import_error():
    assert ih._import_with_fallback(
        lambda: (_ for _ in ()).throw(ImportError("primary")),
        lambda: "fallback",
    ) == "fallback"


def test_import_with_fallback_chains_valueerror_on_fallback_failure():
    with pytest.raises(ValueError) as excinfo:
        ih._import_with_fallback(
            lambda: (_ for _ in ()).throw(ImportError("primary")),
            lambda: (_ for _ in ()).throw(ValueError("fallback")),
        )
    assert "fallback" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ImportError)
    assert "primary" in str(excinfo.value.__cause__)


def test_nested_import_with_fallback_preserves_inner_chain():
    def _package():
        raise ValueError("package tier failed")

    def _script():
        raise ImportError("script tier failed")

    def _server():
        raise ValueError("server tier failed")

    with pytest.raises(ValueError) as excinfo:
        ih._import_with_fallback(
            _package,
            lambda: ih._import_with_fallback(
                _script,
                _server,
                primary_exceptions=ih._PACKAGE_IMPORT_EXCEPTIONS,
            ),
            primary_exceptions=ih._PACKAGE_IMPORT_EXCEPTIONS,
        )
    assert "server tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ImportError)
    assert "script tier failed" in str(excinfo.value.__cause__)
