#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: catalog/discovery response_utils imports match handler parity (issue #647).

Other handlers catch ``(ImportError, ValueError)`` on the package-mode tier of
the three-tier ``response_utils`` ladder so relative-import failures still fall
through to script-mode paths. Since #645 consolidated catalog/discovery onto
``safe_import_response_utils_handler()``, that ValueError fallthrough lives in
``_import_helper`` (``primary_exceptions=(ImportError, ValueError)`` on the
package tier) instead of an inline ``except`` in each handler.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import _import_helper as ih_mod
from flextoolsmcp.server.handlers import catalog as catalog_mod
from flextoolsmcp.server.handlers import discovery as discovery_mod


def _module_text(mod) -> str:
    return Path(mod.__file__).read_text(encoding="utf-8")


def test_catalog_module_still_imports():
    assert callable(catalog_mod.handle_list_categories)


def test_discovery_module_still_imports():
    assert callable(discovery_mod.handle_get_navigation_path)


def test_catalog_and_discovery_use_response_utils_helper():
    assert "safe_import_response_utils_handler(with_json=True)" in _module_text(
        catalog_mod
    )
    assert "safe_import_response_utils_handler()" in _module_text(discovery_mod)


def test_helper_package_tier_catches_valueerror():
    text = _module_text(ih_mod)
    marker = "def safe_import_response_utils_handler"
    block = text[text.index(marker) :]
    # #795 factored the tuple into _PACKAGE_IMPORT_EXCEPTIONS.
    assert "primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS" in block
    assert "_PACKAGE_IMPORT_EXCEPTIONS = (ImportError, ValueError)" in text
    assert "from server.response_utils import" in block


def test_valueerror_on_package_tier_falls_through():
    def _package():
        raise ValueError("relative import with no known parent package")

    result = ih_mod._import_with_fallback(
        _package,
        lambda: "script-mode",
        primary_exceptions=(ImportError, ValueError),
    )
    assert result == "script-mode"


def test_valueerror_chains_when_fallback_also_fails():
    def _package():
        raise ValueError("package tier failed")

    def _script():
        raise ImportError("script tier failed")

    with pytest.raises(ImportError) as excinfo:
        ih_mod._import_with_fallback(
            _package,
            _script,
            primary_exceptions=(ImportError, ValueError),
        )
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)
