#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: equivalence response_utils import needs api/catalog-parity third tier (#649)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import equivalence as eq_mod


def test_equivalence_module_still_imports():
    assert callable(eq_mod.handle_find_wrappers_for_lcm)
    assert callable(eq_mod.handle_get_wrapper_dependencies)


def test_response_utils_block_has_server_fallback_and_chaining():
    path = Path(eq_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ...response_utils import build_response_with_context, error_response, json_response"
    start = text.index(marker)
    block = text[start : start + 750]
    assert "from server.response_utils import" in block
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise third_exc from second_exc" in block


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
            lambda: (_ for _ in ()).throw(ValueError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("bare response_utils failed")),
            lambda: (_ for _ in ()).throw(ImportError("server.response_utils failed")),
        )
    assert "server.response_utils failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "bare response_utils failed" in str(excinfo.value.__cause__)