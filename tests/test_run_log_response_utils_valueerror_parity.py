#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: run_log response_utils ladder inner tiers catch ValueError (#881)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import run_log as run_log_mod


def test_run_log_module_still_imports():
    assert run_log_mod.IN_PROCESS_SPINE


def test_run_log_response_utils_block_inner_tiers_catch_valueerror():
    text = Path(run_log_mod.__file__).read_text(encoding="utf-8")
    marker = "from ....response_utils import build_response_with_context, error_response"
    start = text.index(marker)
    block = text[start : start + 650]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "except (ImportError, ValueError) as second_exc:" in block
    assert "except (ImportError, ValueError) as third_exc:" in block
    assert "raise third_exc from second_exc" in block


def test_valueerror_on_middle_tier_falls_through_to_server_tier():
    def _triple_ladder(primary, middle, last):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:  # noqa: F841
            try:
                return middle()
            except (ImportError, ValueError) as second_exc:
                try:
                    return last()
                except (ImportError, ValueError) as third_exc:
                    raise third_exc from second_exc

    ok = object()
    assert (
        _triple_ladder(
            lambda: (_ for _ in ()).throw(ValueError("package tier")),
            lambda: (_ for _ in ()).throw(ValueError("bare response_utils tier")),
            lambda: ok,
        )
        is ok
    )


def test_valueerror_on_middle_tier_chains_when_server_tier_fails():
    def _triple_ladder(primary, middle, last):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:  # noqa: F841
            try:
                return middle()
            except (ImportError, ValueError) as second_exc:
                try:
                    return last()
                except (ImportError, ValueError) as third_exc:
                    raise third_exc from second_exc

    with pytest.raises(ImportError) as excinfo:
        _triple_ladder(
            lambda: (_ for _ in ()).throw(ValueError("package tier")),
            lambda: (_ for _ in ()).throw(ValueError("middle tier")),
            lambda: (_ for _ in ()).throw(ImportError("server tier failed")),
        )
    assert "server tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert "middle tier" in str(excinfo.value.__cause__)