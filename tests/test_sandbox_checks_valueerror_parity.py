#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: sandbox_checks lazy sandbox imports catch ValueError on package tier (#904)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import sandbox_checks as sc_mod


def test_sandbox_checks_lazy_loaders_still_import():
    assert callable(sc_mod._sandbox_store)
    assert callable(sc_mod._sandbox_role)


def test_sandbox_store_package_tier_catches_valueerror():
    path = Path(sc_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "def _sandbox_store("
    start = text.index(marker)
    block = text[start : start + 500]
    assert "except (ImportError, ValueError) as first_exc:" in block


def test_sandbox_role_package_tier_catches_valueerror():
    path = Path(sc_mod.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "def _sandbox_role("
    start = text.index(marker)
    block = text[start : start + 600]
    assert "except (ImportError, ValueError) as first_exc:" in block


def test_valueerror_on_package_tier_falls_through_to_script_tier():
    def _ladder(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    sentinel = object()
    assert (
        _ladder(
            lambda: (_ for _ in ()).throw(
                ValueError("relative import with no known parent package")
            ),
            lambda: sentinel,
        )
        is sentinel
    )


def test_valueerror_chains_when_script_tier_fails():
    def _ladder(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _ladder(
            lambda: (_ for _ in ()).throw(ValueError("package tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("script tier failed")),
        )
    assert "script tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "package tier failed" in str(excinfo.value.__cause__)