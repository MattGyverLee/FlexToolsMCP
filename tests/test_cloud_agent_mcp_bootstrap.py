#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cloud-agent MCP bootstrap artifacts (issue #1022)."""

import json
import stat
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_cloud_agent_install_script_exists_and_executable():
    script = REPO_ROOT / "scripts" / "cloud_agent_install.sh"
    assert script.is_file()
    mode = script.stat().st_mode
    assert mode & stat.S_IXUSR, f"{script} must be executable for environment builds"


def test_mcp_json_uses_installed_server_not_uvx():
    raw = (REPO_ROOT / ".mcp.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    servers = data.get("mcpServers") or {}
    assert "flextools-mcp" in servers, "project MCP config must register flextools-mcp"
    cfg = servers["flextools-mcp"]
    assert cfg.get("command") != "uvx", "cloud agents lack uvx; use the editable install"
    assert cfg.get("args") == ["-m", "flextoolsmcp"]
    env = cfg.get("env") or {}
    assert env.get("FLEXTOOLSMCP_NO_WORKSPACE_CHECK") == "1"


def test_cursor_environment_json_runs_cloud_install():
    env_path = REPO_ROOT / ".cursor" / "environment.json"
    data = json.loads(env_path.read_text(encoding="utf-8"))
    install = data.get("install", "")
    assert "cloud_agent_install.sh" in install