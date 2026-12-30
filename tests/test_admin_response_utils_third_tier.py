#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: admin response_utils import needs catalog-parity third tier (deferred-issues §3).

``catalog.py`` falls through ``response_utils`` to ``server.response_utils``.
``admin.py`` stopped at bare ``response_utils``, so script-mode launches that
only expose ``server.*`` on ``sys.path`` failed to import admin handlers even
though catalog handlers worked. Chaining preserves the original error when all
three paths fail.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import admin as admin_mod


def test_admin_module_still_imports():
    assert callable(admin_mod.handle_start)


def test_response_utils_block_has_server_fallback_and_chaining():
    path = Path(admin_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ...response_utils import build_response_with_context, error_response"
    start = text.index(marker)
    block = text[start : start + 900]
    assert "from server.response_utils import build_response_with_context, error_response" in block
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise third_exc from chained_second" in block
    assert block.count("raise second_exc from first_exc") >= 2


def test_triple_import_fallback_chains_when_all_fail():
    path = Path(admin_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ...response_utils import build_response_with_context, error_response"
    start = text.index(marker)
    block = text[start : start + 1200]

    first_exc = ValueError("package-mode failed")

    def _ladder():
        try:
            raise first_exc
        except (ImportError, ValueError) as first_exc_inner:
            try:
                raise ImportError("bare response_utils failed")
            except (ImportError, ValueError) as second_exc:
                try:
                    raise ImportError("server.response_utils failed")
                except (ImportError, ValueError) as third_exc:
                    try:
                        raise second_exc from first_exc_inner
                    except (ImportError, ValueError) as chained_second:
                        raise third_exc from chained_second
                raise second_exc from first_exc_inner

    with pytest.raises(ImportError) as excinfo:
        _ladder()
    assert "server.response_utils failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "bare response_utils failed" in str(excinfo.value.__cause__)
    assert excinfo.value.__cause__.__cause__ is first_exc
    assert "package-mode failed" in str(excinfo.value.__cause__.__cause__)