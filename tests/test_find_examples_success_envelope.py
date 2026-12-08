#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2 contract bug: flextools_find_examples success must carry the tool-response envelope."""

import json

import pytest

from flextoolsmcp.response_utils import CONTRACT_VERSION
from flextoolsmcp.server import APIIndex, get_index_dir
from flextoolsmcp.server import kernel as kernel_mod
from flextoolsmcp.server.handlers import api as api_mod


@pytest.fixture(autouse=True)
def _loaded_api_index():
    """The success path needs a loaded API index. Load it here instead of relying
    on an earlier test in the same process having called set_api_index(), and put
    the previous value back afterwards so this test leaks nothing."""
    previous = kernel_mod.get_api_index()
    kernel_mod.set_api_index(APIIndex.load(get_index_dir()))
    try:
        yield
    finally:
        kernel_mod.api_index = previous


@pytest.mark.asyncio
async def test_find_examples_success_stamps_contract_and_status():
    out = await api_mod.handle_find_examples({"max_results": 1})
    payload = json.loads(out[0].text)

    assert payload["_contract"] == CONTRACT_VERSION
    assert payload["status"] == "ok"
    assert "examples" in payload
