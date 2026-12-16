"""
"Has the project changed since this worker opened it?" (project-access-queue, #500)

A read worker holds a SNAPSHOT: once it has detached (sharing ON) it never sees
another process's edits, and with sharing OFF it never reloads on its own. A
result then describes the project as it was at the open. That is only a
problem when nobody says so, for example a single word checked right after an
edit that was meant to fix it.

Three-valued by design: True (changed), False (unchanged) and None (unknown).
Any failed, torn or implausible read is None. None is never turned into
"unchanged" by any caller, and no read here can fail a parse.

  * Sharing ON: the commit log's `CurrentGeneration` is above our own peer's
    `Generation` (lcm_storer.read_commit_state). `.fwdata` is the wrong signal
    here: an edit can reach it 10 s late or more.
  * Sharing OFF: `.fwdata` size or modification time differs from the values
    noted just before the open. NOTE: this sees only what has been written to
    `.fwdata`. An edit FieldWorks has made but not yet saved reads as
    "unchanged" (False). Documented in docs/TOOL-CONTRACT.md.
"""

from __future__ import annotations

import os
from typing import Any, Optional

from .lcm_storer import SHARED_STORER_NAME, read_commit_state

#: The caller-facing sentence. One text for every surface that reports it.
PROJECT_CHANGED_WARNING = (
    "The project was edited after the parser loaded it, and those edits are "
    "not included in this result. If you have just fixed a rule or an entry, "
    "this result still reflects the old version. To check your fix, wait until "
    "no parse is running on this project (or cancel it with "
    "flextools_parse_cancel), then check again."
)

#: What `.fwdata` looked like: (size in bytes, mtime in ns).
FwdataStamp = tuple


def stat_fwdata(project_name: str) -> Optional[FwdataStamp]:
    """Size and mtime of the project's `.fwdata`, or None if unreadable."""
    try:
        from ..project_discovery import get_project_fwdata_path

        path = get_project_fwdata_path(project_name)
        if path is None:
            return None
        info = os.stat(path)
        return (int(info.st_size), int(info.st_mtime_ns))
    except Exception:  # noqa: BLE001 -- unknown, never "unchanged"
        return None


def project_changed_since_open(
    cache: Any,
    backend_kind: Optional[str],
    project_name: str,
    fwdata_before_open: Optional[FwdataStamp],
) -> Optional[bool]:
    """True / False / None (unknown). Never raises."""
    try:
        if backend_kind is None:
            return None
        if backend_kind == SHARED_STORER_NAME:
            state = read_commit_state(cache)
            if state is None:
                return None
            return state.current_generation > state.own_generation
        # Any other readable backend: the plain, locked .fwdata backend.
        now = stat_fwdata(project_name)
        if now is None or fwdata_before_open is None:
            return None
        return now != fwdata_before_open
    except Exception:  # noqa: BLE001
        return None
