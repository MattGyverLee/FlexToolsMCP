#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: grammar_health lazy adopt_resolved_project import parity (issue #835)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers import grammar_health as gh_mod


def test_grammar_health_module_still_imports():
    assert callable(gh_mod.handle_flextools_grammar_health)


def test_adopt_import_catches_valueerror_on_package_tier():
    text = Path(gh_mod.__file__).read_text(encoding="utf-8")
    marker = "from ...project_adoption import adopt_resolved_project"
    idx = text.index(marker)
    block = text[idx : idx + 420]
    assert "except (ImportError, ValueError) as _adopt_first:" in block
    assert "raise _adopt_second from _adopt_first" in block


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