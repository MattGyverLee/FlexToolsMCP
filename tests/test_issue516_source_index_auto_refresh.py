#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#516: loading the index in a source checkout must not rewrite tracked files."""

import json

import pytest


@pytest.fixture
def server_mod():
    import server as server_pkg

    _ = server_pkg.APIIndex
    mod = server_pkg._server_module_cache
    mod._REFRESH_ATTEMPTED.clear()
    mod.clear_file_discovery_cache()
    yield mod
    mod._REFRESH_ATTEMPTED.clear()
    mod.clear_file_discovery_cache()


def _write_api(lib_dir, version, tag):
    lib_dir.mkdir(parents=True, exist_ok=True)
    path = lib_dir / f"flexicon_api_v{version}.json"
    path.write_text(json.dumps({"entities": {tag: {}}}), encoding="utf-8")
    return path


def _tree_fingerprint(root):
    if not root.exists():
        return ()
    return tuple(
        sorted(
            (str(p.relative_to(root)), p.stat().st_mtime_ns, p.stat().st_size)
            for p in root.rglob("*")
            if p.is_file()
        )
    )


def test_source_checkout_mismatch_skips_refresh_and_leaves_index_unchanged(
    server_mod, tmp_path, monkeypatch
):
    index_root = tmp_path / "index"
    lib_dir = index_root / "python"
    shipped = _write_api(lib_dir, "4.13.0", "shipped")

    refresh_calls = []

    def refresh(*args, **kwargs):
        refresh_calls.append(args)
        _write_api(lib_dir, "4.13.1", "refreshed")
        return True

    monkeypatch.setattr(server_mod, "auto_refresh_missing_api_file", refresh)
    monkeypatch.setattr(
        "flextoolsmcp.file_utils._running_from_source",
        lambda: True,
    )
    monkeypatch.delenv("FLEXTOOLSMCP_INDEX_DIR", raising=False)

    before = _tree_fingerprint(index_root)
    warnings = []
    monkeypatch.setattr(server_mod, "_log_warning", lambda m: warnings.append(m))

    idx = server_mod.APIIndex()
    server_mod._load_library_api_index(
        idx,
        index_root,
        "Flexicon",
        "flexicon_api",
        lambda: "4.13.1",
        "flexicon",
        "flexicon_version",
    )
    after = _tree_fingerprint(index_root)

    assert refresh_calls == []
    assert before == after
    assert idx.flexicon_version == "4.13.0"
    assert shipped.read_text(encoding="utf-8") == (
        index_root / "python" / "flexicon_api_v4.13.0.json"
    ).read_text(encoding="utf-8")
    assert len(warnings) == 1
    assert "4.13.1" in warnings[0]


def test_wheel_install_still_attempts_refresh_on_mismatch(
    server_mod, tmp_path, monkeypatch
):
    index_root = tmp_path / "index"
    lib_dir = index_root / "python"
    _write_api(lib_dir, "4.13.0", "shipped")

    refresh_calls = []

    def refresh(*args, **kwargs):
        refresh_calls.append(args)
        _write_api(lib_dir, "4.13.1", "refreshed")
        return True

    monkeypatch.setattr(server_mod, "auto_refresh_missing_api_file", refresh)
    monkeypatch.setattr(
        "flextoolsmcp.file_utils._running_from_source",
        lambda: False,
    )
    monkeypatch.delenv("FLEXTOOLSMCP_INDEX_DIR", raising=False)

    idx = server_mod.APIIndex()
    server_mod._load_library_api_index(
        idx,
        index_root,
        "Flexicon",
        "flexicon_api",
        lambda: "4.13.1",
        "flexicon",
        "flexicon_version",
    )

    assert len(refresh_calls) == 1
    assert idx.flexicon_version == "4.13.1"


def test_flextoolsmcp_index_dir_override_enables_refresh(server_mod, tmp_path, monkeypatch):
    index_root = tmp_path / "index"
    lib_dir = index_root / "python"
    _write_api(lib_dir, "4.13.0", "shipped")

    refresh_calls = []

    def refresh(*args, **kwargs):
        refresh_calls.append(args)
        return False

    monkeypatch.setattr(server_mod, "auto_refresh_missing_api_file", refresh)
    monkeypatch.setattr(
        "flextoolsmcp.file_utils._running_from_source",
        lambda: True,
    )
    monkeypatch.setenv("FLEXTOOLSMCP_INDEX_DIR", str(index_root))
    monkeypatch.setattr(server_mod, "_log_warning", lambda m: None)

    server_mod.APIIndex()
    server_mod._load_library_api_index(
        server_mod.APIIndex(),
        index_root,
        "Flexicon",
        "flexicon_api",
        lambda: "4.13.1",
        "flexicon",
        "flexicon_version",
    )

    assert len(refresh_calls) == 1


def test_auto_refresh_on_load_enabled_helper(monkeypatch, tmp_path):
    from flextoolsmcp import file_utils

    monkeypatch.delenv("FLEXTOOLSMCP_INDEX_DIR", raising=False)
    monkeypatch.setattr(file_utils, "_running_from_source", lambda: True)
    assert file_utils.auto_refresh_on_load_enabled() is False

    monkeypatch.setattr(file_utils, "_running_from_source", lambda: False)
    assert file_utils.auto_refresh_on_load_enabled() is True

    monkeypatch.setenv("FLEXTOOLSMCP_INDEX_DIR", str(tmp_path))
    monkeypatch.setattr(file_utils, "_running_from_source", lambda: True)
    assert file_utils.auto_refresh_on_load_enabled() is True