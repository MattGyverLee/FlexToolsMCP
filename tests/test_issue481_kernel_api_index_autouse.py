#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#481: autouse kernel api_index hygiene must not clear module-scoped loads."""

import pytest

from flextoolsmcp.server import kernel

_SENTINEL = object()


@pytest.fixture(scope="module", autouse=True)
def _module_level_index():
    kernel.set_api_index(_SENTINEL)
    yield
    kernel.set_api_index(None)


def test_module_scoped_index_visible_first():
    assert kernel.get_api_index() is _SENTINEL


def test_module_scoped_index_visible_second():
    """Regression: setup used to force None and broke issue #85-style modules."""
    assert kernel.get_api_index() is _SENTINEL


def test_per_test_mutation_within_test():
    other = object()
    kernel.set_api_index(other)
    assert kernel.get_api_index() is other


def test_after_mutation_module_index_restored():
    assert kernel.get_api_index() is _SENTINEL