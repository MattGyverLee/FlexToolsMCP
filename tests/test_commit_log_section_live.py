# -*- coding: utf-8 -*-
"""
T084 (project-access-queue, D4): is the shared-memory section that
`project_queue._section_present` / `commit_log_section_name` look for really
visible, from another process, while LCM processes are attached?

Real separate LCM processes (tests/live_support/detach_probe.py) attach to a
disposable copy of Sena 3; this process holds no LCM handle and only calls the
production section check. D4 clears an abandoned `<Name>_Mutex` only when this
section is absent, so a wrong name would read as "nobody attached".

Live: `FLEXLIBS_REQUIRE_LIVE=1 python -m pytest tests/test_commit_log_section_live.py -m requires_flex -q`
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.requires_flex

_SUPPORT = str(Path(__file__).resolve().parent / "live_support")
if _SUPPORT not in sys.path:
    sys.path.insert(0, _SUPPORT)


def _need_live(reason: str):
    if os.environ.get("FLEXLIBS_REQUIRE_LIVE") == "1":
        pytest.fail(f"live prerequisite missing (FLEXLIBS_REQUIRE_LIVE=1): {reason}")
    pytest.skip(reason)


@pytest.fixture()
def probe():
    try:
        import detach_probe as dp
        from make_disposable import projects_dir
        if not (projects_dir() / dp.SOURCE / f"{dp.SOURCE}.fwdata").is_file():
            _need_live(f"project {dp.SOURCE!r} not found")
    except (ImportError, FileNotFoundError) as exc:
        _need_live(f"live support unavailable: {exc}")
    return dp


def _present(dp, s, open_as=None) -> dict:
    return dp.section_readings(open_as or s.name, s.name)


@pytest.mark.live_phase("project_queue", "read")
def test_section_present_while_attached_and_detached_absent_after_sharing_on(probe):
    dp = probe
    with dp.Scenario(True, "T84T") as s:
        assert _present(dp, s)["production_present"] is False
        r1 = s.reader("R1", detach=False)
        try:
            assert _present(dp, s)["production_present"] is True
            r2 = s.reader("R2", detach=True)
            # Detached: not the Master any more, still attached.
            assert r2.lines("DETACH unlock") and not r2.lines("DETACH unlock FAILED")
            assert _present(dp, s)["production_present"] is True
            r1.signal("stop")
            assert r1.wait_exit(120)
            assert _present(dp, s)["production_present"] is True
            r2.signal("stop")
            assert r2.wait_exit(120)
        finally:
            dp.cleanup_all()
        deadline = time.time() + 10
        while time.time() < deadline and _present(dp, s)["production_present"]:
            time.sleep(0.5)
        assert _present(dp, s)["production_present"] is False


@pytest.mark.live_phase("project_queue", "read")
def test_section_absent_throughout_sharing_off(probe):
    dp = probe
    with dp.Scenario(False, "T84F") as s:
        r1 = s.reader("R1", detach=False)
        try:
            assert _present(dp, s)["production_present"] is False
            r1.signal("stop")
            assert r1.wait_exit(120)
        finally:
            dp.cleanup_all()
        assert _present(dp, s)["production_present"] is False
