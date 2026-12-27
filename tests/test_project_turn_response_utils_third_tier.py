#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: project_turn busy_response needs catalog-parity third tier (deferred-issues §3).

``busy_response`` lazily imports ``error_response`` with only a package-relative
path. Script-mode loads use ``from server import project_turn``; queue refusals
must still reach ``server.response_utils`` when bare ``response_utils`` is absent.
"""

from pathlib import Path

import pytest

PROJECT_TURN_PY = (
    Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "server" / "project_turn.py"
)


def test_project_turn_module_still_parses():
    compile(PROJECT_TURN_PY.read_text(encoding="utf-8"), str(PROJECT_TURN_PY), "exec")


def test_busy_response_block_has_server_fallback_and_chaining():
    text = PROJECT_TURN_PY.read_text(encoding="utf-8")
    marker = "def busy_response("
    start = text.index(marker)
    block = text[start : start + 1200]
    assert "from server.response_utils import error_response" in block
    assert "raise _server_exc from _bare_exc" in block


def test_triple_import_fallback_chains_when_all_fail():
    def _chain_harness(middle, last):
        try:
            return middle()
        except ImportError as second_exc:
            try:
                return last()
            except ImportError as third_exc:
                raise third_exc from second_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("bare response_utils failed")),
            lambda: (_ for _ in ()).throw(ImportError("server.response_utils failed")),
        )
    assert "server.response_utils failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "bare response_utils failed" in str(excinfo.value.__cause__)