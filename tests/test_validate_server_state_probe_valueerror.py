#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: validate_server_state must not crash when a critical probe raises ValueError (#907)."""

import pytest

from flextoolsmcp.server import validators as validators_mod


def test_validate_server_state_records_missing_module_when_probe_raises_valueerror(
    monkeypatch,
):
    def _raise_valueerror():
        raise ValueError("relative import with no known parent package")

    monkeypatch.setattr(
        validators_mod,
        "_probe_casting_helpers_import",
        _raise_valueerror,
    )

    result = validators_mod.validate_server_state()

    assert "casting_helpers" in result["missing_modules"]
    assert result["is_healthy"] is False
    assert any(
        severity == "error" and "casting_helpers" in message
        for severity, message in result["issues"]
    )


def test_validate_server_state_still_records_import_error_from_probe(monkeypatch):
    def _raise_import_error():
        raise ImportError("package and script tiers both failed")

    monkeypatch.setattr(
        validators_mod,
        "_probe_subprocess_helpers_import",
        _raise_import_error,
    )

    result = validators_mod.validate_server_state()

    assert "subprocess_helpers" in result["missing_modules"]