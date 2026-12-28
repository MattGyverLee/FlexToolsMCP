#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: liblcm_scannable must not crash when import layout raises ValueError (#909)."""

import builtins

import pytest

from flextoolsmcp import refresh as refresh_mod


def test_liblcm_scannable_returns_false_when_import_raises_valueerror(monkeypatch):
    """ValueError leaking past the inner ladder must be best-effort, not abort refresh."""
    monkeypatch.setitem(__import__("sys").modules, "clr", object())

    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.endswith("liblcm_extractor") or (
            fromlist and any("liblcm_extractor" in f for f in fromlist)
        ):
            raise ValueError("relative import with no known parent package")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert refresh_mod.liblcm_scannable() is False


def test_liblcm_scannable_still_returns_false_on_import_error(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "clr", object())

    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.endswith("liblcm_extractor") or (
            fromlist and any("liblcm_extractor" in f for f in fromlist)
        ):
            raise ImportError("package and script tiers both failed")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert refresh_mod.liblcm_scannable() is False


def test_liblcm_scannable_outer_handler_catches_valueerror_in_source():
    from pathlib import Path

    path = Path(refresh_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def liblcm_scannable")
    block = text[start : start + 1200]
    assert "except (ImportError, ValueError):" in block