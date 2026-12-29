#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Class-wide ratchet: per-session process-globals reset on boundaries.

A long-lived MCP server crosses session boundaries via
``SessionState.configure()`` (new session) and ``SessionState.reset()``.
Process-global state whose contract is per-session -- the FR-047
drill-down budget (issue #960) is the audited instance -- must reset at
both, or cap/spend leaks into the next session. Keyed caches
(inherited-members, repair-seen, engine memo, file discovery) and
once-per-process notices are deliberately not session-scoped; their
resetters do not declare session scope.

Rows are enumerated from source by AST: every module-level ``reset_*``
function whose docstring declares session scope (mentions "session"),
excluding the boundary drivers themselves (``kernel.reset_session``).
Each must be registered in ``session._SESSION_SCOPED_RESETTES``, which
both boundary paths call. Registry entries pointing at resetters that
no longer declare session scope are stale and fail, so the registry
cannot rot.
"""

import ast
from pathlib import Path

import pytest

from flextoolsmcp.server.session import _SESSION_SCOPED_RESETTES, SessionState

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "flextoolsmcp"

# Boundary drivers, not per-session state resetters.
_EXCLUDED = {("flextoolsmcp.server.kernel", "reset_session")}


def _module_name(path: Path) -> str:
    rel = path.relative_to(REPO / "src").with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _session_scoped_resetters() -> list[tuple[str, str]]:
    rows = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            if not node.name.startswith("reset_"):
                continue
            doc = ast.get_docstring(node) or ""
            if "session" not in doc.lower():
                continue
            row = (_module_name(path), node.name)
            if row not in _EXCLUDED:
                rows.append(row)
    return rows


_ROWS = _session_scoped_resetters()


@pytest.mark.parametrize("module,attr", _ROWS, ids=[f"{m}.{a}" for m, a in _ROWS])
def test_session_scoped_resetter_is_registered(module, attr):
    assert (module, attr) in _SESSION_SCOPED_RESETTES, (
        f"{module}.{attr} declares session scope but is not in "
        "session._SESSION_SCOPED_RESETTES, so it will leak across "
        "session boundaries. Register it there."
    )


def test_registry_has_no_stale_entries():
    stale = sorted(set(_SESSION_SCOPED_RESETTES) - set(_ROWS))
    assert not stale, (
        f"stale _SESSION_SCOPED_RESETTES entries (resetter gone or no "
        f"longer session-scoped): {stale}; remove them from session.py"
    )


def test_configure_new_session_resets_drill_down_budget():
    from flextoolsmcp.server.handlers.parse import run_log as rl

    rl.reset_drill_down()
    s = SessionState()
    s.configure(session_id="session-a", project_name="ProjA", api_mode="flexicon")
    first = rl._drill_down_budget(10)
    assert first is not None and first.cap == 10
    s.configure(session_id="session-b", project_name="ProjB", api_mode="flexicon")
    second = rl._drill_down_budget(20)
    assert second is not None and second.cap == 20


def test_session_reset_clears_drill_down_budget():
    from flextoolsmcp.server.handlers.parse import run_log as rl

    rl.reset_drill_down()
    rl._drill_down_budget(12)
    SessionState().reset()
    again = rl._drill_down_budget(15)
    assert again is not None and again.cap == 15
