#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: sandbox.client lazy dual-mode imports chain + ValueError fallthrough (#879)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.sandbox import client as sandbox_client_mod


def test_sandbox_client_module_still_imports():
    assert sandbox_client_mod.SANDBOX_ROLE
    assert callable(sandbox_client_mod.SandboxClient)


_LAZY_SITES = (
    ("if launch.check_engine:", "from server import parser_probe"),
    ("def _file_versions(self)", "from server import parser_probe"),
    ("def _update_sandbox(self", "from server.parse.record import MetaUnreadable"),
)


@pytest.mark.parametrize("anchor,script_tier", _LAZY_SITES)
def test_lazy_import_sites_chain_in_source(anchor: str, script_tier: str):
    text = Path(sandbox_client_mod.__file__).read_text(encoding="utf-8")
    start = text.index(anchor)
    block = text[start : start + 900]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert script_tier in block
    assert "raise second_exc from first_exc" in block


def test_valueerror_on_package_tier_falls_through_to_script():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    result = _chain_harness(
        lambda: (_ for _ in ()).throw(ValueError("relative import with no known parent package")),
        lambda: "script-mode-ok",
    )
    assert result == "script-mode-ok"


def test_valueerror_chains_when_script_tier_also_fails():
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
            lambda: (_ for _ in ()).throw(ValueError("package tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("script tier failed")),
        )
    assert excinfo.value.__cause__ is not None
    assert "package tier failed" in str(excinfo.value.__cause__)