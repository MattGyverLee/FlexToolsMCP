#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: project_adoption kernel lazy import catches ValueError (#897)."""

from pathlib import Path

import pytest

from flextoolsmcp import project_adoption


def test_project_adoption_module_still_imports():
    assert callable(project_adoption.adopt_resolved_project)


def test_kernel_import_block_catches_valueerror():
    path = Path(project_adoption.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index("def _import_get_operations_logger")
    block = text[start : text.index("\n\n\ndef adopt_resolved_project", start)]
    assert "except (ImportError, ValueError) as _kernel_first:" in block
    assert "raise _kernel_second from _kernel_first" in block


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
    assert "package tier failed" in str(excinfo.value.__cause__)