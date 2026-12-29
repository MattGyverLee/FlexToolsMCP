#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: _refresh_library install hint matches the library being refreshed (#972)."""

import builtins

import flextoolsmcp.refresh as refresh_mod


def _patch_import_failure(monkeypatch):
    def _fail_import(name, *args, **kwargs):
        raise ImportError(f"no module named {name}")

    monkeypatch.setattr(builtins, "__import__", _fail_import)


def test_flexlibs_missing_suggests_flexlibs_pip(monkeypatch, capsys):
    monkeypatch.delenv("FLEXLIBS_PATH", raising=False)
    _patch_import_failure(monkeypatch)

    ok = refresh_mod._refresh_library(
        library_name="FlexLibs",
        import_name="flexlibs",
        env_var_name="FLEXLIBS_PATH",
        library_path=None,
        cmd_flag="--flexlibs-path",
        output_prefix="flexlibs_api",
    )

    assert ok is False
    captured = capsys.readouterr().out
    assert "pip install flexlibs" in captured
    assert "pip install pyflexicon" not in captured


def test_flexicon_missing_suggests_pyflexicon_pip(monkeypatch, capsys):
    monkeypatch.delenv("FLEXICON_PATH", raising=False)
    _patch_import_failure(monkeypatch)

    ok = refresh_mod._refresh_library(
        library_name="Flexicon",
        import_name="flexicon",
        env_var_name="FLEXICON_PATH",
        library_path=None,
        cmd_flag="--flexicon-path",
        output_prefix="flexicon_api",
    )

    assert ok is False
    captured = capsys.readouterr().out
    assert "pip install pyflexicon" in captured
    assert "pip install flexlibs" not in captured