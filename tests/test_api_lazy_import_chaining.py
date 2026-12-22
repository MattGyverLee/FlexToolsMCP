#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: api.py lazy dual-mode imports must chain errors (deferred-issues §3).

Open PR #670 chains module-level handler imports; this covers the remaining
lazy ``ImportError`` fallbacks in discovery/search handler paths (#683).
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import api as api_mod


def test_api_module_still_imports():
    assert callable(api_mod.handle_get_object_api)
    assert callable(api_mod.handle_search_by_capability)
    assert callable(api_mod.handle_find_examples)


_LAZY_IMPORT_MARKERS = (
    "from ..validators import _accessor_to_ops_map",
    "from ..constants import OPERATIONS_CLASSES, KNOWN_OPERATIONS",
    "from ..validators import annotate_properties_with_casting, build_casting_notes",
    "from ..worked_examples import (",
    "from ..recipes import find_recipe_for_search",
    "from ..recipes import search_recipes as _search_recipes",
    "from ..recipes import recommend_recipe as _recommend_recipe",
    "from ..tool_search import find_mcp_tools, build_zero_result_fallback",
    "from ..recipes import find_recipes_for_examples",
)


@pytest.mark.parametrize("marker", _LAZY_IMPORT_MARKERS)
def test_lazy_import_markers_chain_in_source(marker: str):
    text = Path(api_mod.__file__).read_text(encoding="utf-8")
    start = 0
    found = 0
    while True:
        idx = text.find(marker, start)
        if idx == -1:
            break
        block = text[idx : idx + 520]
        assert "first_exc" in block
        assert "raise second_exc from first_exc" in block
        found += 1
        start = idx + len(marker)
    assert found >= 1


def test_dual_import_fallback_chains_when_both_fail():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except ImportError as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)