#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: _refresh_library installed-package probe must fall back on ValueError (#970)."""

import builtins

from flextoolsmcp import refresh as refresh_mod


def test_refresh_library_probe_catches_valueerror_in_source():
    from pathlib import Path

    text = Path(refresh_mod.__file__).read_text(encoding="utf-8")
    start = text.index("def _refresh_library")
    block = text[start : text.index("def refresh_flexlibs_stable", start)]
    assert "module = __import__(import_name)" in block
    assert "except (ImportError, ValueError):" in block


def test_refresh_library_falls_back_to_env_when_import_raises_valueerror(
    monkeypatch, tmp_path
):
    """ValueError on the installed probe must not abort before FLEXICON_PATH."""
    env_path = str(tmp_path / "flexicon-checkout")
    monkeypatch.setenv("FLEXICON_PATH", env_path)
    captured = {}

    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "flexicon":
            raise ValueError("relative import with no known parent package")
        return real_import(name, globals, locals, fromlist, level)

    def fake_run_command(cmd, description):
        captured["cmd"] = cmd
        return True

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(refresh_mod, "run_command", fake_run_command)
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