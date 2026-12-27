#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: local_recipes._scrub_for_storage package tier catches ValueError (#893)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import local_recipes as local_recipes_mod


def test_scrub_for_storage_package_tier_catches_valueerror_in_source():
    path = Path(local_recipes_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _scrub_for_storage")
    block = text[start : start + 500]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "raise second_exc from first_exc" in block


def test_valueerror_on_package_tier_falls_through_to_script_import():
    def _scrub_ladder(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    sentinel = object()
    assert (
        _scrub_ladder(
            lambda: (_ for _ in ()).throw(
                ValueError("attempted relative import with no known parent package")
            ),
            lambda: sentinel,
        )
        is sentinel
    )


def test_valueerror_on_package_tier_chains_when_script_tier_fails():
    def _scrub_ladder(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError):
        _scrub_ladder(
            lambda: (_ for _ in ()).throw(ValueError("package tier")),
            lambda: (_ for _ in ()).throw(ImportError("script tier")),
        )