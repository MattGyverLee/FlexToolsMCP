#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: validators curated_deprecations lazy dual-mode imports (issue #871)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import validators


def test_curated_deprecations_helpers_still_callable():
    assert callable(validators.detect_deprecated_members)
    assert callable(validators.build_deprecated_member_rejection)


_CURATED_IMPORT_BLOCKS = (
    "from ..curated_deprecations import iter_deprecated_uses, deprecation_record",
    "from ..curated_deprecations import fix_steps",
    "from ..curated_deprecations import misplaced_member",
)


@pytest.mark.parametrize("marker", _CURATED_IMPORT_BLOCKS)
def test_curated_deprecations_lazy_blocks_chain_in_source(marker: str):
    text = Path(validators.__file__).read_text(encoding="utf-8")
    idx = text.index(marker)
    block = text[idx : idx + 380]
    assert "except (ImportError, ValueError) as _dual_first_exc:" in block
    assert "raise _dual_second_exc from _dual_first_exc" in block


def test_dual_import_fallback_chains_when_package_tier_raises_value_error():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ValueError("package-mode layout broken")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode layout broken" in str(excinfo.value.__cause__)