#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: __main__ dual-mode import matches handler ValueError fallthrough (#813)."""

from pathlib import Path

import flextoolsmcp
from flextoolsmcp.server.handlers import _import_helper as ih_mod


def _main_text() -> str:
    return (Path(flextoolsmcp.__file__).parent / "__main__.py").read_text(encoding="utf-8")


def test_main_module_still_imports():
    main_path = Path(flextoolsmcp.__file__).parent / "__main__.py"
    spec = __import__("importlib.util", fromlist=["spec_from_file_location"]).spec_from_file_location(
        "flextoolsmcp.__main__", main_path
    )
    assert spec and spec.loader
    mod = __import__("importlib.util", fromlist=["module_from_spec"]).module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert callable(mod.run)


def test_server_ladder_catches_valueerror_on_package_tier():
    text = _main_text()
    block = text.split("if __package__:")[1].split("else:")[0]
    assert "except (ImportError, ValueError) as _first_exc:" in block
    assert "from .server import run" in block
    assert "from server import run" in block
    assert "raise _second_exc from _first_exc" in block


def test_valueerror_on_package_tier_falls_through():
    def _package():
        raise ValueError("relative import with no known parent package")

    result = ih_mod._import_with_fallback(
        _package,
        lambda: "script-mode",
        primary_exceptions=(ImportError, ValueError),
    )
    assert result == "script-mode"