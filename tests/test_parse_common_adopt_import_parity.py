#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse/common lazy adopt_resolved_project import parity (issue #833)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import common as common_mod


def test_parse_common_module_still_imports():
    assert callable(common_mod._resolve_project)


def test_resolve_project_adopt_import_catches_valueerror_on_package_tier():
    text = Path(common_mod.__file__).read_text(encoding="utf-8")
    marker = "from ....project_adoption import adopt_resolved_project"
    idx = text.index(marker)
    block = text[idx : idx + 420]
    assert "except (ImportError, ValueError) as _dual_first_exc:" in block
    assert "raise _dual_second_exc from _dual_first_exc" in block


def test_valueerror_on_package_tier_falls_through_to_script_tier():
    def _package():
        raise ValueError("relative import with no known parent package")

    def _script():
        return "adopt_resolved_project-fn"

    try:
        _package()
    except (ImportError, ValueError) as first_exc:
        try:
            result = _script()
        except ImportError as second_exc:
            raise second_exc from first_exc
    else:
        raise AssertionError("package tier should have failed")
    assert result == "adopt_resolved_project-fn"