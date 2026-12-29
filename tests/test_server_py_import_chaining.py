#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: server.py dual-mode import chains ImportErrors (deferred-issues section 3).

Guards source-contract parity for import ladders in the top-level server entry
module (liblcm reload, auto-refresh gate, etc.).
"""

import ast
from pathlib import Path

import pytest

SERVER_PY = Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "server.py"


def _dual_import_block_source(marker: str) -> str:
    text = SERVER_PY.read_text(encoding="utf-8")
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        src = ast.get_source_segment(text, node)
        if src and marker in src:
            return src
    raise AssertionError(f"{marker!r} import block not found")


def _server_py_section_after(marker: str, length: int = 900) -> str:
    text = SERVER_PY.read_text(encoding="utf-8")
    start = text.index(marker)
    return text[start : start + length]
def test_server_py_main_chains_env_startup_imports():
    block = _server_py_section_after(
        "Issue #141: load repo-root .env on server startup",
        length=1200,
    )
    assert "raise _env_cfg_second_exc from _env_cfg_first_exc" in block
    assert "raise _proj_root_second_exc from _proj_root_first_exc" in block
    before_load = block.split("load_project_env(get_project_root())")[0]
    assert "if __package__:" not in before_load


def _call_tool_parse_telemetry_block_source() -> str:
    text = SERVER_PY.read_text(encoding="utf-8")
    marker = "from .server.handlers.parse_telemetry import log_parse_op"
    start = text.index(marker)
    return text[start : start + 600]


def test_server_py_main_chains_aclose_runner_import():
    text = SERVER_PY.read_text(encoding="utf-8")
    marker = "Imported here rather than at module scope"
    start = text.index(marker)
    block = text[start : start + 900]
    assert "raise _aclose_second_exc from _aclose_first_exc" in block
    assert "if __package__:" not in block.split("await aclose_runner()")[0]


def test_server_py_chains_clear_inherited_members_cache_import():
    block = _dual_import_block_source("clear_inherited_members_cache")
    assert "except (ImportError, ValueError) as _dual_first_exc" in block
    assert "raise _dual_second_exc from _dual_first_exc" in block


def test_server_py_chains_get_index_dir_import():
    block = _dual_import_block_source("get_index_dir as _impl")
    assert "raise _index_dir_second_exc from _index_dir_first_exc" in block


def test_server_py_chains_call_tool_parse_telemetry_import():
    block = _call_tool_parse_telemetry_block_source()
    assert "from server.handlers.parse_telemetry import log_parse_op" in block
    assert "raise _parse_telemetry_second from _parse_telemetry_first" in block
    assert "if __package__" not in block


def test_server_py_chains_main_set_api_index_import():
    block = _dual_import_block_source("set_api_index, init_operations_logger")
    assert "raise _kernel_wire_second_exc from _kernel_wire_first_exc" in block


def test_server_py_chains_try_refresh_once_auto_refresh_enabled_import():
    block = _dual_import_block_source("auto_refresh_on_load_enabled")
    assert "raise _refresh_enabled_second from _refresh_enabled_first" in block


def test_server_py_main_chains_sweep_stale_locks_import():
    text = SERVER_PY.read_text(encoding="utf-8")
    marker = "Issue #57 (C): detect stale .fwdata.lock files at startup"
    start = text.index(marker)
    block = text[start : start + 600]
    assert "raise _sweep_second_exc from _sweep_first_exc" in block
    assert "if __package__:" not in block.split("sweep_stale_locks()")[0]


def test_dual_import_fallback_chains_when_both_fail():
    def _chain(primary, fallback):
        try:
            return primary()
        except ImportError as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)


def _dual_import_block_source(marker: str) -> str:
    source = SERVER_PY.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        src = ast.get_source_segment(source, node)
        if src and marker in src:
            return src
    raise AssertionError(f"import block with {marker!r} not found")


def test_server_py_chains_cold_start_normalize_project_name_import():
    block = _dual_import_block_source("normalize_project_name")
    assert "raise _normalize_second from _normalize_first" in block


def test_server_py_main_chains_sweep_orphaned_filing_runs_import():
    text = SERVER_PY.read_text(encoding="utf-8")
    marker = "Parser-check CP4 (FR-028, R-11)"
    start = text.index(marker)
    block = text[start : start + 800]
    assert "raise _filing_sweep_second_exc from _filing_sweep_first_exc" in block
    assert "if __package__:" not in block.split("sweep_orphaned_filing_runs()")[0]


