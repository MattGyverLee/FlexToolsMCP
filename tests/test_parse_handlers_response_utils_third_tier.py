#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse handler response_utils imports need catalog-parity third tier.

``catalog.py`` falls through ``response_utils`` to ``server.response_utils``.
Parse handler modules stopped at bare ``response_utils`` in the script-mode
fallback block, so launches that only expose ``server.*`` on ``sys.path`` could
fail to import parse tools even though catalog handlers worked. Chaining
preserves the original error when all three paths fail (deferred-issues section 3).
"""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import (
    common,
    filing,
    run_log,
    runs,
    sandbox,
    sandbox_checks,
    summary,
    try_word,
)

PARSE_MODULES = (
    common,
    filing,
    run_log,
    runs,
    sandbox,
    sandbox_checks,
    summary,
    try_word,
)


@pytest.mark.parametrize("mod", PARSE_MODULES, ids=lambda m: m.__name__.split(".")[-1])
def test_parse_handler_module_imports(mod):
    assert mod.__file__


def _response_utils_block(mod) -> str:
    path = Path(mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "from ....response_utils import"
    start = text.index(marker)
    return text[start : start + 850]


@pytest.mark.parametrize("mod", PARSE_MODULES, ids=lambda m: m.__name__.split(".")[-1])
def test_response_utils_block_has_server_fallback_and_chaining(mod):
    block = _response_utils_block(mod)
    assert "from server.response_utils import" in block
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block
    assert "raise third_exc from chained_second" in block


def test_triple_import_fallback_chains_package_tier_when_all_fail():
    """Behavioral: all three tiers failing must preserve package tier in __cause__."""

    def _ladder(primary, middle, last):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return middle()
            except (ImportError, ValueError) as second_exc:
                try:
                    return last()
                except (ImportError, ValueError) as third_exc:
                    try:
                        raise second_exc from first_exc
                    except (ImportError, ValueError) as chained_second:
                        raise third_exc from chained_second

    with pytest.raises(ValueError) as excinfo:
        _ladder(
            lambda: (_ for _ in ()).throw(ValueError("package-tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("bare response_utils failed")),
            lambda: (_ for _ in ()).throw(ValueError("server.response_utils failed")),
        )
    assert "server.response_utils failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "bare response_utils failed" in str(excinfo.value.__cause__)
    assert excinfo.value.__cause__.__cause__ is not None
    assert "package-tier failed" in str(excinfo.value.__cause__.__cause__)
