#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Behavioral tests unioned from slices #971/#973 (#970/#972).

_refresh_library's installed-package probe must fall back to the env
path on ValueError as well as ImportError, and its missing-package
hint must name the pip package for the library actually refreshed.
"""

import builtins

from flextoolsmcp import refresh as refresh_mod


def test_falls_back_to_env_when_probe_raises_valueerror(monkeypatch, tmp_path):
    env_path = str(tmp_path / "flexicon-checkout")
    monkeypatch.setenv("FLEXICON_PATH", env_path)
    captured = {}
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "flexicon":
            raise ValueError("relative import with no known parent package")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(
        refresh_mod, "run_command", lambda cmd, desc: captured.update(cmd=cmd) or True
    )
    monkeypatch.setattr(refresh_mod, "get_index_dir", lambda: tmp_path)
    monkeypatch.setattr(refresh_mod, "extract_version_from_json", lambda _p: "9.9.9")
    index_dir = tmp_path / "python"
    index_dir.mkdir(parents=True)
    (index_dir / "flexicon_api_temp.json").write_text("{}")

    assert refresh_mod._refresh_library(
        library_name="Flexicon",
        import_name="flexicon",
        env_var_name="FLEXICON_PATH",
        library_path=None,
        cmd_flag="--flexicon-path",
        output_prefix="flexicon_api",
    )
    assert env_path in captured["cmd"]


def _missing(monkeypatch, capsys, **kwargs):
    monkeypatch.delenv(kwargs["env_var_name"], raising=False)

    def _fail(name, *args, **kw):
        raise ImportError(f"no module named {name}")

    monkeypatch.setattr(builtins, "__import__", _fail)
    assert refresh_mod._refresh_library(library_path=None, **kwargs) is False
    return capsys.readouterr().out


def test_flexlibs_missing_suggests_flexlibs(monkeypatch, capsys):
    out = _missing(
        monkeypatch,
        capsys,
        library_name="FlexLibs",
        import_name="flexlibs",
        env_var_name="FLEXLIBS_PATH",
        cmd_flag="--flexlibs-path",
        output_prefix="flexlibs_api",
    )
    assert "pip install flexlibs" in out
    assert "pip install pyflexicon" not in out


def test_flexicon_missing_suggests_pyflexicon(monkeypatch, capsys):
    out = _missing(
        monkeypatch,
        capsys,
        library_name="Flexicon",
        import_name="flexicon",
        env_var_name="FLEXICON_PATH",
        cmd_flag="--flexicon-path",
        output_prefix="flexicon_api",
    )
    assert "pip install pyflexicon" in out
    assert "pip install flexlibs" not in out
