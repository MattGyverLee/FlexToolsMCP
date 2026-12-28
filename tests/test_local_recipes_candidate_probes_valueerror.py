#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: candidate path probes must not crash on ValueError import layout (#913)."""

import builtins
from pathlib import Path

from flextoolsmcp.server import local_recipes as local_recipes_mod


def test_legacy_candidates_outer_handler_catches_valueerror_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "# skeleton_storage default location (best-effort, read-only)."
    start = text.index(marker)
    end = text.index("\n    # Dedupe, preserve order.", start)
    block = text[start:end]
    assert "except (ImportError, ValueError):" in block


def test_ops_log_candidates_outer_handler_catches_valueerror_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "# Also try kernel log dir if importable."
    start = text.index(marker)
    end = text.index("\n    seen = set()", start)
    block = text[start:end]
    assert "except (ImportError, ValueError):" in block


def test_legacy_candidates_returns_list_when_skeleton_import_raises_valueerror(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "flextoolsmcp.server.skeleton_storage" or (
            fromlist and "skeleton_storage" in fromlist
        ):
            raise ValueError("relative import with no known parent package")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert isinstance(local_recipes_mod._legacy_candidates(), list)


def test_ops_log_candidates_returns_list_when_kernel_import_raises_valueerror(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "flextoolsmcp.server.kernel" or (fromlist and "kernel" in fromlist):
            raise ValueError("relative import with no known parent package")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert isinstance(local_recipes_mod._ops_log_candidates(), list)