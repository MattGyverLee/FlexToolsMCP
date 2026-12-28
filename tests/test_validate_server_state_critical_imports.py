#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: validate_server_state critical module probes must work in package mode (#725)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import validators as validators_mod


def test_validate_server_state_package_mode_finds_critical_modules():
    """LiveHost.server_health() imports validators as flextoolsmcp.server.validators."""
    result = validators_mod.validate_server_state()
    assert result["missing_modules"] == []


def test_critical_module_probes_chain_import_errors_in_source():
    path = Path(validators_mod.__file__)
    text = path.read_text(encoding="utf-8")
    for fn in ("_probe_casting_helpers_import", "_probe_subprocess_helpers_import"):
        start = text.index(f"def {fn}")
        block = text[start : start + 550]
        assert "except (ImportError, ValueError) as first_exc:" in block
        assert "except (ImportError, ValueError) as second_exc:" in block
        assert "raise second_exc from first_exc" in block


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