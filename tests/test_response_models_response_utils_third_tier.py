#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: response_models CONTRACT_VERSION import needs catalog-parity third tier.

``response_models`` is imported from ``tool_definitions`` at server startup.
Its ``CONTRACT_VERSION`` import stopped at bare ``response_utils`` in the
script-mode fallback, so launches that only expose ``server.*`` on
``sys.path`` failed before handlers with the third tier could load.
"""

from pathlib import Path

import pytest

from flextoolsmcp.server import response_models as rm_mod


def test_response_models_module_still_imports():
    assert rm_mod.CONTRACT_VERSION.startswith("tool-responses/")


def test_contract_version_block_has_server_fallback_and_chaining():
    path = Path(rm_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ..response_utils import CONTRACT_VERSION"
    start = text.index(marker)
    block = text[start : start + 550]
    assert "from server.response_utils import CONTRACT_VERSION" in block
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise third_exc from second_exc" in block


def test_triple_import_fallback_chains_when_all_fail():
    def _chain_harness(primary, middle, last):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:  # noqa: F841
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