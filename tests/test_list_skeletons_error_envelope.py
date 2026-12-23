#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2 contract: flextools_list_skeletons failure path uses the tool envelope."""

import json
import logging

import pytest

from flextoolsmcp.response_utils import CONTRACT_VERSION
from flextoolsmcp.server import kernel
from flextoolsmcp.server.handlers import catalog as catalog_mod
from flextoolsmcp.server.response_models import RejectionEnvelope


@pytest.mark.asyncio
async def test_list_skeletons_load_failure_uses_tool_contract_envelope(monkeypatch):
    def _boom(limit):
        raise OSError("recipes.jsonl unreadable")

    monkeypatch.setattr(catalog_mod.local_recipes, "list_local_recipes", _boom)

    out = await catalog_mod.handle_list_skeletons({"limit": 5})
    payload = json.loads(out[0].text)

    assert payload["_contract"] == CONTRACT_VERSION
    assert payload["status"] == "error"
    assert payload["error_code"] == "server_state_error"
    assert payload["server_state"] == "local_recipes_unavailable"
    assert payload["component"] == "local_recipes"
    assert payload["tool"] == "flextools_list_skeletons"
    assert payload["error"]["code"] == "server_state_error"
    assert "recipes.jsonl unreadable" in payload["message"]
    RejectionEnvelope.model_validate(payload)


@pytest.mark.asyncio
async def test_list_skeletons_load_failure_log_names_list_local_recipes(
    monkeypatch, caplog,
):
    """Issue #721: error log must name the helper actually invoked."""

    def _boom(limit):
        raise OSError("recipes.jsonl unreadable")

    monkeypatch.setattr(catalog_mod.local_recipes, "list_local_recipes", _boom)
    op_logger = logging.getLogger("flextoolsmcp.test.list_skeletons_log")
    monkeypatch.setattr(kernel, "get_operations_logger", lambda: op_logger)

    with caplog.at_level(logging.ERROR, logger=op_logger.name):
        await catalog_mod.handle_list_skeletons({"limit": 5})

    messages = [r.message for r in caplog.records if r.name == op_logger.name]
    assert messages, "expected an ERROR log when list_local_recipes fails"
    assert any("list_local_recipes(limit=5)" in m for m in messages)
    assert not any("list_all_skeletons" in m for m in messages)
