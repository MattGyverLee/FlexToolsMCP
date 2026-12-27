#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: api response_utils import needs catalog-parity third tier (deferred-issues §3).

``catalog.py`` falls through ``response_utils`` to ``server.response_utils``.
``api.py`` stopped at bare ``response_utils`` inside the script-mode fallback
block, so launches that only expose ``server.*`` on ``sys.path`` failed to
import API discovery handlers even though catalog handlers worked. Chaining
preserves the original error when all three paths fail.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import api as api_mod


def test_api_module_still_imports():
    assert callable(api_mod.handle_get_object_api)


def test_response_utils_block_has_server_fallback_and_chaining():
    path = Path(api_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "except (ImportError, ValueError) as first_exc:"
    start = text.index(marker) - 120
    block = text[start : start + 650]
    assert (
        "from server.response_utils import build_response_with_context, error_response, json_response"
        in block
    )
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise third_exc from second_exc" in block


def test_script_mode_fallback_block_has_no_bare_response_utils_import():
    path = Path(api_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from server.kernel import get_api_index, session_state"
    start = text.index(marker)
    end = text.index("try:\n    from ...response_utils import build_response_with_context, error_response")
    script_fallback = text[start:end]
    assert "from response_utils import" not in script_fallback


def test_triple_import_fallback_chains_when_all_fail():
    def _chain_harness(primary, middle, last):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return middle()
            except ImportError as second_exc:
                try:
                    return last()
                except ImportError as third_exc:
                    raise third_exc from second_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("bare response_utils failed")),
            lambda: (_ for _ in ()).throw(ImportError("server.response_utils failed")),
        )
    assert "server.response_utils failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "bare response_utils failed" in str(excinfo.value.__cause__)
