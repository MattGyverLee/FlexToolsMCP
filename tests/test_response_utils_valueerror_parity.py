#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: response_utils package-tier dual-mode imports catch ValueError (#900)."""

from pathlib import Path

import pytest

from flextoolsmcp import response_utils


def test_response_utils_module_still_imports():
    assert callable(response_utils.build_response_with_context)
    assert callable(response_utils.error_response)


def test_response_utils_dual_mode_blocks_catch_valueerror_on_package_tier():
    path = Path(response_utils.__file__)
    text = path.read_text(encoding="utf-8")
    assert "except (ImportError, ValueError) as _notice_first:" in text
    assert "except (ImportError, ValueError) as _update_first:" in text
    assert "except (ImportError, ValueError) as _workspace_first:" in text
    assert "except (ImportError, ValueError) as _kernel_first:" in text


def test_valueerror_on_package_tier_falls_through_to_script_tier():
    def _ladder(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    ok = object()
    assert (
        _ladder(
            lambda: (_ for _ in ()).throw(ValueError("relative import with no known parent package")),
            lambda: ok,
        )
        is ok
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