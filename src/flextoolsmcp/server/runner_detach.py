# flake8: noqa: F821
"""Detach code for the read runners (run_module with write_enabled False, the grammar scan).

Issue #499 (T015), design D2/D3/D4. The runner is a plain script in its own
process; importing the parse worker's modules there would cost about 1.1 s per
read and load the server's packages into the user's script. So the TEXT of the
existing functions is embedded in the runner, like the teardown and output
helpers: one copy, taken from ``parse/worker_real_backend.py`` and
``parse/lcm_storer.py`` (``detach_from_shared_project`` and what it calls).
``parse/worker_real_backend.py`` is never imported here (it is worker-process
code); its text is cut out with ``ast`` instead.

:func:`build_detach_source` returns the whole block, built once and cached.
The two ``_rd_*`` functions below are part of it, so they may only use the
standard library and names the block defines (hence the F821 marker above).

Runner flow (sharing ON only detaches; sharing OFF reports ``not_shared``):

0. (T097) ``_rd_note_project_change`` just before the close: a detached read that sees
   the project change since it opened says so on its result.
1. ``_rd_detach_after_open`` right after ``OpenProject``: detach, and if the
   outcome is ``unlock_failed`` close and reopen once WITHOUT detaching. Then
   write the "opened" marker: ``detached`` or ``attached``.
2. ``_rd_close_with_watchdog`` replaces the plain ``CloseProject()`` once
   detached: if the close hangs for 60 s the result is emitted first and then
   the process exits (the machine-wide writing-system mutex is freed by exit).
   A runner that never detached gets a plain close and no watchdog.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
from pathlib import Path
from typing import Dict, List, Optional

#: Seconds a detached read runner may spend in CloseProject (as the parse worker).
CLOSE_TIMEOUT_SECONDS = 60.0

_WORKER_FUNCTIONS = (
    "_undo_stack_manager",
    "_unlock_current_project",
    "detach_from_shared_project",
)

#: T097: names taken from parse/lcm_storer.py (text embedded, never a second copy).
_STORER_COMMIT_STATE_NAMES = (
    "CommitState",
    "_int_member",
    "_read_commit_state_once",
    "read_commit_state",
)


def _commit_state_objects(lcm_storer):
    return [getattr(lcm_storer, n) for n in _STORER_COMMIT_STATE_NAMES]


_cached: Optional[str] = None


def _rd_detach_after_open(fp, reopen):
    """Runner side. ``(project, detached, outcome, error)``; never raises.

    ``fp`` is the freshly opened read-only ``FLExProject`` (its ``.project``
    is the LcmCache). On ``unlock_failed`` it is closed and ``reopen()`` is
    called once, without detaching. ``error`` is None, or the reopen failure
    text (then the project returned is None: nothing is left open). The opened marker is
    written last, whatever happened.
    """
    outcome = None
    try:
        outcome = detach_from_shared_project(fp.project, _log)
    except BaseException as exc:  # noqa: BLE001 - detach must never fail the run
        _log("detach raised {}: {}".format(type(exc).__name__, exc))
        outcome = "error"
    error = None
    if outcome == DETACH_UNLOCK_FAILED:
        # The save timer is stopped and the lock still held: a stopped timer
        # saves nothing, so close and open again WITHOUT detaching.
        try:
            fp.CloseProject()
        except BaseException as exc:  # noqa: BLE001
            _log("close before reopen failed: {}: {}".format(type(exc).__name__, exc))
        try:
            fp = reopen()
        except BaseException as exc:  # noqa: BLE001
            fp = None
            error = "{}: {}".format(type(exc).__name__, exc)
        outcome = "reopened_attached"
    detached = outcome == DETACH_DETACHED
    if detached:
        import time as _time

        _RD_OPENED_AT[:] = [_time.time()]
    write_opened_marker("detached" if detached else "attached")
    return fp, detached, outcome, error


def _rd_note_project_change(result, project):
    """T097: say on ``result`` if the project changed since this detached read opened it.

    Call it just before the close, also when the script failed. A detached read
    works on a snapshot; the commit log's CurrentGeneration moves on when anyone
    saves, while this peer's own Generation stays where the open left it. Only a
    proven change adds anything: ``project_changed_since_open`` (true) and
    ``project_changed_warning`` (the text the server turns into a warning).
    Unchanged, unknown (unreadable log) and a read that never detached add
    nothing. Never raises, never touches ``success``. Returns True if it noted.
    """
    try:
        if not _RD_OPENED_AT or not isinstance(result, dict):
            return False
        cache = getattr(project, "project", None)
        if cache is None:
            return False
        state = read_commit_state(cache)
        if state is None or not state.current_generation > state.own_generation:
            return False
        import time as _time

        opened = _time.strftime("%H:%M:%S", _time.localtime(_RD_OPENED_AT[0]))
        result["project_changed_since_open"] = True
        result["project_changed_warning"] = (
            "This result comes from a copy of the project read at {}. The project has "
            "changed since then and those changes are not included. "
            "Run it again to see them."
        ).format(opened)
        return True
    except BaseException:  # noqa: BLE001 - the check must never fail the run
        return False


def _rd_close_with_watchdog(fp, result, emit, timeout=None):
    """``fp.CloseProject()`` for a DETACHED read runner, with a 60 s limit.

    If the close has not returned by then, the run's result is emitted (with a
    ``teardown_warning`` saying so) through ``emit(result)``, the streams are
    flushed and the process exits with code 3. Nothing is lost: the runner is
    read-only and detached. A close that returns (or raises) in time cancels
    the timer; an exception propagates to the caller's teardown handling.
    """
    import os as _os
    import sys as _sys
    import threading as _threading

    limit = CLOSE_TIMEOUT_SECONDS_RUNNER if timeout is None else timeout
    lock = _threading.Lock()
    state = {"done": False}

    def _fire():
        with lock:
            if state["done"]:
                return
            state["done"] = True
            try:
                if isinstance(result, dict):
                    result["teardown_warning"] = {
                        "type": "CloseTimeout",
                        "message": (
                            "CloseProject did not return within {:g}s after the project was "
                            "detached; the runner exited so the machine-wide writing-system "
                            "mutex is freed. Nothing is lost: this run was read-only."
                        ).format(limit),
                        "phase": "close",
                        "writes_committed": False,
                    }
                emit(result)
            except BaseException:  # noqa: BLE001
                pass
            for stream in (_sys.stdout, _sys.stderr):
                try:
                    stream.flush()
                except BaseException:  # noqa: BLE001
                    pass
            _os._exit(3)

    watchdog = _threading.Timer(limit, _fire)
    watchdog.daemon = True
    watchdog.start()
    try:
        fp.CloseProject()
    finally:
        # Taking the lock waits out a firing watchdog (which then exits the
        # process); otherwise it marks the close as finished.
        with lock:
            state["done"] = True
        watchdog.cancel()


def _worker_source_segments() -> List[str]:
    """Source text of the constants and functions in ``parse/worker_real_backend.py``."""
    spec = importlib.util.find_spec("flextoolsmcp.server.parse.worker_real_backend")
    if spec is None or not spec.origin:
        raise RuntimeError("worker_real_backend.py not found")
    text = Path(spec.origin).read_text(encoding="utf-8")
    tree = ast.parse(text)
    consts: List[str] = []
    funcs: Dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if any(n.startswith("DETACH_") for n in names):
                consts.append(ast.get_source_segment(text, node) or "")
        elif isinstance(node, ast.FunctionDef) and node.name in _WORKER_FUNCTIONS:
            funcs[node.name] = ast.get_source_segment(text, node) or ""
    missing = [n for n in _WORKER_FUNCTIONS if not funcs.get(n)]
    if missing or not consts:
        raise RuntimeError("detach code not found in worker_real_backend.py: {}".format(missing))
    return consts + [funcs[n] for n in _WORKER_FUNCTIONS]


def build_detach_source() -> str:
    """The embedded block (built once). Raises RuntimeError if the sources moved."""
    global _cached
    if _cached is not None:
        return _cached
    try:
        from . import project_turn
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from server import project_turn
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc
    try:
        from .parse import lcm_storer
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from server.parse import lcm_storer
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc

    parts = [
        "from typing import Any, Optional",
        "",
        "_RD_LOG = []",
        "_RD_OPENED_AT = []",
        "",
        "",
        "def _log(message):",
        "    _RD_LOG.append(str(message))",
        "",
        "",
        "SHARED_STORER_NAME = {!r}".format(lcm_storer.SHARED_STORER_NAME),
        "CLOSE_TIMEOUT_SECONDS_RUNNER = {!r}".format(CLOSE_TIMEOUT_SECONDS),
    ]
    blocks = [
        inspect.getsource(lcm_storer._get_storer),
        inspect.getsource(lcm_storer.storer_type_name),
    ]
    # T097: the commit-log reader, one copy (the parse code's own text).
    blocks.extend(inspect.getsource(obj) for obj in _commit_state_objects(lcm_storer))
    consts_and_funcs = _worker_source_segments()
    blocks.extend(consts_and_funcs)
    blocks.append(inspect.getsource(project_turn.write_opened_marker))
    blocks.append(inspect.getsource(_rd_detach_after_open))
    blocks.append(inspect.getsource(_rd_note_project_change))
    blocks.append(inspect.getsource(_rd_close_with_watchdog))
    _cached = "\n".join(parts) + "\n\n\n" + "\n\n\n".join(b.rstrip("\n") for b in blocks) + "\n"
    return _cached
