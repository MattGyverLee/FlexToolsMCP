#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: server.diagnostic submodule imports match handler ValueError fallthrough (#647)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.diagnostic import (
    reconstruct,
    render,
    sensitivity,
    transports,
)


def _module_text(mod) -> str:
    return Path(mod.__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "mod",
    [reconstruct, render, sensitivity, transports],
    ids=lambda m: m.__name__.rsplit(".", 1)[-1],
)
def test_dual_mode_block_catches_valueerror_on_package_tier(mod):
    text = _module_text(mod)
    assert "except (ImportError, ValueError) as _dual_first_exc:" in text
    assert "raise _dual_second_exc from _dual_first_exc" in text


def test_reconstruct_module_loads():
    assert callable(reconstruct.reconstruct_slice)


def test_transports_module_loads():
    assert callable(transports.build_transports)