#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: server.py script-mode error_response import needs catalog-parity third tier.

The script-mode branch of ``server.py`` imported ``error_response`` only from
bare ``response_utils``. Launches that only expose ``server.*`` on ``sys.path``
failed at entry-module import time while handler modules with the third tier
would load.
"""

from pathlib import Path

import pytest

SERVER_PY = Path(__file__).resolve().parents[1] / "src" / "flextoolsmcp" / "server.py"


def test_server_py_still_parses():
    compile(SERVER_PY.read_text(encoding="utf-8"), str(SERVER_PY), "exec")


def test_script_mode_error_response_block_has_server_fallback_and_chaining():
    text = SERVER_PY.read_text(encoding="utf-8")
    # Module-level imports are a try/except ladder (#753): package tier,
    # then script tier, with error_response keeping its bare/server tiers.
    marker = "except (ImportError, ValueError) as _local_imports_first_exc:"
    start = text.index(marker)
    block = text[start : start + 2000]
    assert "try:\n            from response_utils import error_response" in block
    assert "from server.response_utils import error_response" in block
    assert "raise _script_server_exc from _script_bare_exc" in block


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