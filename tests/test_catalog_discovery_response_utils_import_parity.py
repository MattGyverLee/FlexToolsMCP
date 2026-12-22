#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: catalog/discovery response_utils imports match handler parity (issue #647).

Other handlers catch ``(ImportError, ValueError)`` on the package-mode tier of
the three-tier ``response_utils`` ladder so relative-import failures still fall
through to script-mode paths.
"""

from pathlib import Path

from flextoolsmcp.server.handlers import catalog as catalog_mod
from flextoolsmcp.server.handlers import discovery as discovery_mod


def _response_utils_block(mod, marker: str) -> str:
    path = Path(mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index(marker)
    return text[start : start + 750]


def test_catalog_module_still_imports():
    assert callable(catalog_mod.handle_list_categories)


def test_discovery_module_still_imports():
    assert callable(discovery_mod.handle_get_navigation_path)


def test_catalog_response_utils_catches_valueerror_and_chains():
    block = _response_utils_block(
        catalog_mod,
        "from ...response_utils import build_response_with_context, error_response, json_response",
    )
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "from server.response_utils import build_response_with_context, error_response, json_response" in block
    assert "raise third_exc from second_exc" in block


def test_discovery_response_utils_catches_valueerror_and_chains():
    block = _response_utils_block(
        discovery_mod,
        "from ...response_utils import build_response_with_context, error_response",
    )
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "from server.response_utils import build_response_with_context, error_response" in block
    assert "raise third_exc from second_exc" in block