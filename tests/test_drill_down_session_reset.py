#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Issue #960: drill-down budget must reset on MCP session boundaries (FR-047)."""

from flextoolsmcp.server.handlers.parse import run_log as rl
from flextoolsmcp.server.session import SessionState


def test_configure_new_session_allows_fresh_drill_down_cap():
    rl.reset_drill_down()
    s = SessionState()
    s.configure(session_id="session-a", project_name="ProjA", api_mode="flexicon")

    first = rl._drill_down_budget(10)
    assert first is not None and first.cap == 10

    s.configure(session_id="session-b", project_name="ProjB", api_mode="flexicon")

    second = rl._drill_down_budget(20)
    assert second is not None and second.cap == 20


def test_session_reset_clears_drill_down_budget():
    rl.reset_drill_down()
    rl._drill_down_budget(12)
    s = SessionState()
    s.reset()
    again = rl._drill_down_budget(15)
    assert again is not None and again.cap == 15