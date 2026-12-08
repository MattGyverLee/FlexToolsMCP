"""Mock-suite guard for the #92 live write-path test's prerequisite gate (#469).

A missing scratch project must FAIL under FLEXLIBS_REQUIRE_LIVE=1 (so the
live gate cannot go green with zero tests run) and SKIP without the flag.
Not marked requires_flex: it runs in the default mock suite.
"""

import pytest

from conftest import SCRATCH_PROJECT_ENV, require_scratch_project


def test_missing_scratch_project_fails_under_the_live_gate_and_skips_without(monkeypatch):
    monkeypatch.delenv(SCRATCH_PROJECT_ENV, raising=False)

    monkeypatch.setenv("FLEXLIBS_REQUIRE_LIVE", "1")
    with pytest.raises(pytest.fail.Exception):
        require_scratch_project()

    monkeypatch.delenv("FLEXLIBS_REQUIRE_LIVE")
    with pytest.raises(pytest.skip.Exception):
        require_scratch_project()


def test_scratch_project_name_returned_when_set(monkeypatch):
    monkeypatch.setenv(SCRATCH_PROJECT_ENV, "Scratch")
    assert require_scratch_project() == "Scratch"
