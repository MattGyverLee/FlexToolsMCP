#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: critical-module probe helpers chain ValueError from script tier (issue #953)."""

import builtins

import pytest

from flextoolsmcp.server import validators as validators_mod


@pytest.mark.parametrize(
    "probe_fn,script_import",
    [
        ("_probe_casting_helpers_import", "casting_helpers"),
        (
            "_probe_subprocess_helpers_import",
            "server.subprocess_helpers",
        ),
    ],
)
def test_critical_probe_chains_valueerror_from_script_tier(
    monkeypatch, probe_fn, script_import
):
    real_import = builtins.__import__

    def _fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level >= 1:
            raise ImportError("package-tier forced for test")
        if name == script_import:
            raise ValueError("relative import with no known parent package")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _fake_import)

    with pytest.raises(ValueError) as excinfo:
        getattr(validators_mod, probe_fn)()

    assert excinfo.value.__cause__ is not None
    assert isinstance(excinfo.value.__cause__, (ImportError, ValueError))