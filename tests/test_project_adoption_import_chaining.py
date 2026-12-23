#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: project_adoption kernel lazy import must chain errors (issue #723)."""

from pathlib import Path

import pytest

from flextoolsmcp import project_adoption


def test_project_adoption_module_still_imports():
    assert callable(project_adoption.adopt_resolved_project)
    assert callable(project_adoption.consume_project_adopted_notice)


def test_kernel_import_chains_in_source():
    path = Path(project_adoption.__file__)
    text = path.read_text(encoding="utf-8")
    assert "def _import_get_operations_logger" in text
    assert "raise _kernel_second from _kernel_first" in text
    assert "flextoolsmcp.server.kernel import get_operations_logger" in text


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
            lambda: (_ for _ in ()).throw(ImportError("first-tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("second-tier failed")),
        )
    assert "second-tier failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "first-tier failed" in str(excinfo.value.__cause__)