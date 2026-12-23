#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: build_embeddings must import without the optional ML stack (issue #727)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from flextoolsmcp import build_embeddings as be


def test_module_imports_when_ml_deps_available():
    assert be._EMBEDDINGS_DEPS_AVAILABLE in (True, False)


def test_build_embeddings_raises_without_deps(monkeypatch):
    monkeypatch.setattr(be, "_EMBEDDINGS_DEPS_AVAILABLE", False)
    with pytest.raises(ImportError, match="sentence-transformers"):
        be._require_embedding_deps()


def test_fresh_import_survives_blocked_ml_deps():
    repo_root = Path(__file__).resolve().parents[1]
    script = """
import builtins
_orig = builtins.__import__
def _imp(name, *args, **kwargs):
    if name in ("sentence_transformers", "faiss"):
        raise ImportError("simulated missing ML stack")
    return _orig(name, *args, **kwargs)
builtins.__import__ = _imp
import importlib
import flextoolsmcp.build_embeddings as mod
importlib.reload(mod)
assert mod._EMBEDDINGS_DEPS_AVAILABLE is False
print("ok")
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=repo_root,
        env={**dict(**__import__("os").environ), "PYTHONPATH": str(repo_root / "src")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "ok" in proc.stdout