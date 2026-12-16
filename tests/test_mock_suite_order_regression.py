#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#481: guard against cross-module global leaks (minimal repro orders)."""

import subprocess
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]


def _pytest(*args: str) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-m", "pytest", "-q", *args]
    return subprocess.run(
        cmd,
        cwd=_REPO,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            (
                "tool_poisoning then canonical_intents",
                [
                    "tests/test_tool_poisoning_regression.py",
                    "tests/test_canonical_intents.py::TestCanonicalIntents::test_rows_are_flagged_and_ready_to_import",
                ],
            ),
            id="canonical_intents",
        ),
        pytest.param(
            (
                "local_recipes then list_recipes filters",
                [
                    "tests/test_local_recipes.py",
                    "tests/test_list_recipes.py::TestListRecipesFilters::test_source_local_only",
                    "tests/test_list_recipes.py::TestListRecipesFilters::test_source_all",
                    "tests/test_list_recipes.py::TestListSkeletonsAlias::test_alias_shape_and_deprecation",
                ],
            ),
            id="list_recipes",
        ),
    ],
)
def test_mock_suite_minimal_orders_stay_green(case):
    label, paths = case
    proc = _pytest(*paths)
    assert proc.returncode == 0, f"{label} leaked globals:\n{proc.stdout}\n{proc.stderr}"