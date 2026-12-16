"""Taking a project's turn for one run: the turn, the LCM mutex wait, one limit.

Issue #499, design: specs/project-access-queue/design.md (D3, D4, D5).

``execution.py`` calls :func:`acquire_project_turn` before it probes or backs
up a project, hands ``turn.launch_scope()`` to ``run_script_async`` (options
travel in a ContextVar, so that function's signature never changes), and
releases the turn in its outer ``finally``.

Usage::

    turn = await acquire_project_turn(
        project, open_name=open_name, kind="run_module", op_id=op_id,
        write=write_enabled, max_wait=resolve_queue_timeout(arg, write_enabled))
    # raises ProjectBusy at the limit: return busy_response(e) (error_response with the
    # detail minus its duplicate error_code key)
    try:
        warnings.extend(turn.warnings)
        with turn.launch_scope():
            result = await run_script_async(path, timeout_seconds)
        block = turn.queue_block()      # None when nothing waited
    finally:
        turn.release()                  # safe to call twice

Rules kept here:

* One clock covers the turn and the mutex wait: the mutex wait gets what is
  left of ``max_wait``.
* A failure after the turn is taken, cancellation included, releases it.
* ``QueueError`` after joining: a write raises ``ProjectBusy`` (reason
  ``queue_error``); a read goes ahead without the turn, with a warning.
* ``FLEXTOOLSMCP_PROJECT_QUEUE=off`` skips the turn and the mutex wait.
* ``FLEXTOOLSMCP_LCM_MUTEX_CHECK=off`` makes the mutex checker report every
  name free (set by tests/conftest.py so no test touches the machine-wide
  mutex; a test opts in with the ``real_lcm_mutexes`` fixture).
"""

from __future__ import annotations

import contextlib
import os
import tempfile
import time
from typing import Any, Callable, Dict, Iterator, List, Optional

from . import project_queue as pq
from .progress import get_progress_reporter
from .subprocess_helpers import (
    ENV_OPENED_MARKER,
    LaunchOptions,
    reset_launch_options,
    set_launch_options,
)

ENV_MUTEX_CHECK = "FLEXTOOLSMCP_LCM_MUTEX_CHECK"

#: Default ``queue_timeout_seconds`` by kind (design D5).
DEFAULT_READ_QUEUE_TIMEOUT_SECONDS = 300
DEFAULT_WRITE_QUEUE_TIMEOUT_SECONDS = 60


def resolve_queue_timeout(value: Optional[float], write: bool) -> float:
    """``queue_timeout_seconds`` as given, or the default for the kind. 0 = do not wait."""
    if value is None:
        return float(
            DEFAULT_WRITE_QUEUE_TIMEOUT_SECONDS if write
            else DEFAULT_READ_QUEUE_TIMEOUT_SECONDS
        )
    return max(0.0, float(value))


def write_opened_marker(state: str, path: Optional[str] = None) -> bool:
    """Runner side of the "opened" marker; stdlib only (embeddable via inspect.getsource).

    Writes ``state`` (``detached`` or ``attached``) atomically to ``path``, or
    to the file named by ``FLEXTOOLSMCP_OPENED_MARKER``. Never raises; False
    when there is nothing to write to or the write failed.
    """
    import os as _os
    target = path or _os.environ.get("FLEXTOOLSMCP_OPENED_MARKER")
    if not target:
        return False
    try:
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(state)
        _os.replace(tmp, target)
        return True
    except Exception:  # noqa: BLE001 - the server then waits for the child to exit
        return False


def _free_checker(names: List[str], allow_clear: bool = False) -> List[Dict[str, Any]]:
    return [
        {"name": n, "state": pq.STATE_FREE, "cleared": False,
         "left_abandoned": None, "detail": None}
        for n in names
    ]


def _default_mutex_checker() -> Optional[Callable[..., List[Dict[str, Any]]]]:
    if os.environ.get(ENV_MUTEX_CHECK, "").strip().lower() == "off":
        return _free_checker
    return None  # project_queue.check_mutexes


# ---------------------------------------------------------------------------
# The error at the limit
# ---------------------------------------------------------------------------

#: How a holder's ``kind`` reads to a linguist (the raw kind stays in ``detail["holder"]``).
_KIND_WORDS = {
    "run_module": "a script",
    "grammar_scan": "a grammar check",
    "parse": "a parse run",
    "filing": "a run that files parse results",
}

_WAIT_LONGER = "To wait longer, raise queue_timeout_seconds (at most 3600)."
_PARSE_HINT = (
    "If a parse run is using the project, flextools_parse_status shows it and "
    "flextools_parse_cancel stops it."
)

#: What did not happen, by who asked. Never "your script" to a parse or a grammar check.
_DID_NOT = {
    "run_module": "Your script did not run and nothing in the project was changed.",
    "grammar_scan": "Your grammar check did not run and nothing in the project was changed.",
    "parse": "Your parse did not start and nothing in the project was changed.",
    "filing": "Filing the parse results did not run and nothing in the project was changed.",
}
_DID_NOT_DEFAULT = "Nothing was run and nothing in the project was changed."

#: Callers that can usefully be told "try again in a minute" (a parse run can hold for hours).
_RETRY_SOON = ("run_module", "grammar_scan", "filing")

#: Callers that choose the wait themselves (only run_module has queue_timeout_seconds).
_CAN_RAISE_WAIT = ("run_module",)


def _did_not(caller: str) -> str:
    return _DID_NOT.get(caller, _DID_NOT_DEFAULT)


def _retry_soon(caller: str, holder: Optional[Dict[str, Any]]) -> bool:
    return caller in _RETRY_SOON and (holder or {}).get("kind") != "parse"


def _kind_words(holder: Optional[Dict[str, Any]]) -> str:
    kind = (holder or {}).get("kind")
    return _KIND_WORDS.get(kind) or ""


def _live_lock_holder(project: str) -> Optional[Dict[str, Any]]:
    """``{"name", "pid"}`` of a LIVE process named in the project's lock file, else None.

    Never raises: an unreadable or stale lock file is "cannot be named".
    """
    try:
        from . import project_access

        holder = project_access.read_lock_holder(project)
        if holder is None or not holder.pid or not holder.process_name:
            return None
        if not project_access._pid_is_alive(holder.pid):
            return None
        return {"name": holder.process_name, "pid": holder.pid,
                "fieldworks": project_access._is_fieldworks_process_name(holder.process_name)}
    except Exception:  # noqa: BLE001 - naming is a courtesy
        return None


def _mutex_story(project: str, mutex: Optional[str]) -> Dict[str, Any]:
    """What to tell the user about a busy mutex: ``{"kind", "who"}`` (who for a named process)."""
    if mutex == pq.MACHINE_WS_MUTEX:
        return {"kind": "machine", "who": None}
    who = _live_lock_holder(project)
    if who is None:
        return {"kind": "unnamed", "who": None}
    return {"kind": "fieldworks" if who["fieldworks"] else "named", "who": who}


def _mutex_sentence(project: str, story: Dict[str, Any]) -> str:
    kind, who = story["kind"], story["who"]
    if kind == "machine":
        return ("A program on this computer holds FieldWorks' shared writing-system lock, "
                "which it takes while opening or closing a FieldWorks project.")
    # The project's own lock is busy. The lock FILE names who has the project
    # open, which need not be who holds the lock: it can be a script or a
    # parse run of ours.
    if kind == "fieldworks":
        return ("Project '{}' is open in FieldWorks and is busy right now; it may be "
                "FieldWorks, or a script or parse run working on it.".format(project))
    if kind == "named":
        return "Project '{}' is in use by {} (process {}).".format(
            project, who["name"], who["pid"])
    return ("Project '{}' is in use by another program, such as FieldWorks or FLExTools, "
            "or by another AI session.".format(project))


def _next_steps(reason: str, holder: Optional[Dict[str, Any]],
                story: Optional[Dict[str, Any]] = None, caller: str = "run_module",
                ) -> List[str]:
    did_not = _did_not(caller)
    again = "try again" if caller in _RETRY_SOON else "start it again"
    longer = ["3. " + _WAIT_LONGER] if caller in _CAN_RAISE_WAIT else []
    if reason == pq.REASON_LCM_MUTEX:
        kind = (story or {}).get("kind", "unnamed")
        if kind == "machine":
            first = ("1. A program on this computer is holding FieldWorks' writing-system lock. "
                     "{} If it stays busy, close any FieldWorks project that is starting or "
                     "stuck, then {}.".format(did_not, again))
        elif kind == "fieldworks":
            first = ("1. If nothing else of yours is running on it, close the project in "
                     "FieldWorks or work on a copy of it, then {}. {}".format(again, did_not))
        elif kind == "named":
            first = ("1. Wait for {} to finish with the project, or close it, then {}. "
                     "{}".format(story["who"]["name"], again, did_not))
        else:
            first = ("1. Close the project in FieldWorks or FLExTools, or wait for the other "
                     "program or AI session to finish, then {}. {}".format(again, did_not))
        return [first, "2. " + _PARSE_HINT] + longer
    if reason == "queue_error":
        return [
            "1. {} {}.".format(did_not, "Try again" if caller in _RETRY_SOON else "Start it again"),
            "2. If it keeps failing, check that the queue folder is writable "
            "(FLEXTOOLSMCP_QUEUE_DIR) and restart this MCP server.",
        ]
    if (holder or {}).get("kind") == "parse":
        first = ("1. A parse run is using this project. flextools_parse_status shows it; "
                 "flextools_parse_cancel stops it. {}".format(did_not))
        return [first] + longer
    what = _kind_words(holder) or "another script or parse run"
    retry = " Try again in a minute." if _retry_soon(caller, holder) else ""
    return [
        "1. {} is using this project. {}{}".format(what[0].upper() + what[1:], did_not, retry),
        "2. " + _PARSE_HINT,
    ] + longer


class TurnReleasedError(RuntimeError):
    """A write tried to launch after its turn was released (P2-1, cycle 5)."""


class ProjectBusy(Exception):
    """The turn or an LCM mutex was not free within the limit (``project_busy``).

    ``message`` and ``detail`` are ready for
    :func:`busy_response`; ``detail``
    validates against ``ProjectBusyDetail`` (it never carries
    ``writes_committed``).
    """

    def __init__(self, *, reason: str, waited_seconds: float, ahead: int = 0,
                 holder: Optional[Dict[str, Any]] = None,
                 max_wait_seconds: Optional[float] = None,
                 mutex: Optional[str] = None, mutex_state: Optional[str] = None,
                 blockers: Optional[List[str]] = None,
                 warnings: Optional[List[str]] = None, project: str = "",
                 error: Optional[str] = None, caller: str = "run_module"):
        self.reason = reason
        story = _mutex_story(project, mutex) if reason == pq.REASON_LCM_MUTEX else None
        tail = " I waited {:.0f} seconds. {}".format(waited_seconds, _did_not(caller))
        retry = " Try again in a minute." if _retry_soon(caller, holder) else ""
        if reason == pq.REASON_LCM_MUTEX:
            self.message = _mutex_sentence(project, story) + tail + (
                retry if story["kind"] in ("machine", "named", "unnamed") else "")
        elif reason == "queue_error":
            self.message = (
                "Project '{}': the access queue failed ({}), so it is unknown whether "
                "something else is using the project. {}"
            ).format(project, error or "unknown error", _did_not(caller))
        else:
            if (holder or {}).get("kind") == "parse":
                what = "a parse run, which can take a long time"
            else:
                what = _kind_words(holder) or "another script or parse run"
            self.message = "Project '{}' is being used by {}.{}{}".format(
                project, what, tail, retry)
        steps = _next_steps(reason, holder, story, caller)
        self.detail: Dict[str, Any] = {
            "error_code": "project_busy",
            "reason": reason,
            "holder": holder,
            "waited_seconds": round(float(waited_seconds), 3),
            "ahead": int(ahead),
            "max_wait_seconds": max_wait_seconds,
            "mutex": mutex,
            "mutex_state": mutex_state,
            "blockers": list(blockers or []),
            "warnings": list(warnings or []),
            "retryable": True,
            "guidance": steps[0],
            "next_steps": steps,
        }
        super().__init__(self.message)


def busy_response(exc: "ProjectBusy", *, op_id: Optional[str] = None,
                  warnings: Optional[List[str]] = None, **extra: Any) -> Any:
    """The ``project_busy`` error response for ``exc``.

    ``exc.detail`` repeats ``error_code``, which ``error_response`` rejects as a
    duplicate, so it is dropped here. Never carries ``writes_committed``.
    ``warnings`` are put in front of the detail's own. ``extra`` keys are added
    (``queue`` among them).
    """
    from ..response_utils import error_response

    detail = {k: v for k, v in exc.detail.items() if k != "error_code"}
    detail["warnings"] = list(warnings or []) + list(detail.get("warnings") or [])
    detail.update(extra)
    if op_id is not None:
        detail["op_id"] = op_id
    return error_response("project_busy", exc.message, **detail)


def busy_queue_block(exc: "ProjectBusy") -> Dict[str, Any]:
    """The ``queue`` block for a refusal: the time it waited before giving up."""
    d = exc.detail
    return {"waited_seconds": d["waited_seconds"], "ahead_at_start": d["ahead"],
            "reason": d["reason"]}


# ---------------------------------------------------------------------------
# The turn for one run
# ---------------------------------------------------------------------------

class ProjectTurn:
    """What :func:`acquire_project_turn` returns. Also the object ``run_script_async`` drives."""

    def __init__(self, project: str, kind: str, write: bool,
                 handle: Optional[pq.TurnHandle], warnings: List[str],
                 mutex_reason: Optional[str], total_waited: float):
        self.project = project
        self.kind = kind
        self.write = write
        self.handle = handle
        self.warnings: List[str] = warnings
        self._mutex_reason = mutex_reason
        self._total_waited = total_waited
        self._marker_path: Optional[str] = None
        #: True once a real turn was held: a write launching after it was released
        #: (a second run_script_async in one scope) must fail, not run without it.
        self._had_turn = handle is not None and handle.held
        if handle is not None and handle.held and not write:
            self._marker_path = os.path.join(
                tempfile.gettempdir(), "flextoolsmcp-opened-{}.marker".format(handle.token))
            try:
                os.remove(self._marker_path)
            except OSError:
                pass

    @property
    def held(self) -> bool:
        return self.handle is not None and self.handle.held

    def release(self) -> None:
        """Give the turn up. Safe to call twice; never raises."""
        if self.handle is not None:
            self.handle.release()
        if self._marker_path:
            try:
                os.remove(self._marker_path)
            except OSError:
                pass

    def queue_block(self) -> Optional[Dict[str, Any]]:
        """``{waited_seconds, ahead_at_start, reason}``, or None if the run did not wait."""
        turn_waited = self.handle is not None and self.handle.waited
        if not turn_waited and not self._mutex_reason:
            return None
        return {
            "waited_seconds": round(self._total_waited, 3),
            "ahead_at_start": self.handle.ahead_at_start if self.handle is not None else 0,
            "reason": self._mutex_reason or pq.REASON_PROJECT_TURN,
        }

    # -- what run_script_async drives (see subprocess_helpers.LaunchOptions) --

    def inherit_for_spawn(self):
        if self.handle is None:
            return contextlib.nullcontext({})
        return self.handle.inherit_for_spawn()

    def note_runner_pid(self, pid: int) -> None:
        if self.handle is not None:
            self.handle.update_holder(runner_pid=pid)

    def launch_options(self) -> LaunchOptions:
        """Options for ``run_script_async``: a write inherits the turn; a read gets a marker.

        Raises :class:`TurnReleasedError` for a write whose turn was already
        released (``run_script_async`` releases after every call, so a second
        launch in the same scope would otherwise run a write with no turn).
        """
        if self.write and self._had_turn and not self.held:
            raise TurnReleasedError(
                "this write's turn was already released; refusing to launch it "
                "again without the turn (one launch per turn)")
        if not self.held:
            return LaunchOptions()  # nothing to hand over or watch
        return LaunchOptions(
            turn=self, inherit_turn=self.write,
            marker_path=None if self.write else self._marker_path,
        )

    @contextlib.contextmanager
    def launch_scope(self) -> Iterator[LaunchOptions]:
        """``with turn.launch_scope(): await run_script_async(...)``; reset by token in a finally."""
        opts = self.launch_options()
        token = set_launch_options(opts)
        try:
            yield opts
        finally:
            reset_launch_options(token)

    @property
    def opened_marker_env(self) -> Dict[str, str]:
        """The environment entry the child sees (already added by ``run_script_async``)."""
        return {ENV_OPENED_MARKER: self._marker_path} if self._marker_path else {}


# ---------------------------------------------------------------------------
# Acquire
# ---------------------------------------------------------------------------

def _queued_message(info: Dict[str, Any], project: str = "") -> str:
    if info.get("reason") == pq.REASON_LCM_MUTEX:
        if info.get("mutex") == pq.MACHINE_WS_MUTEX:
            return ("Waiting for a program on this computer that is opening or closing a "
                    "FieldWorks project")
        return "Waiting for another program to finish with project {}".format(project)
    return "Waiting for another script or parse run to finish with project {} ({} ahead of you)".format(
        project, info.get("ahead") or 0)


async def acquire_project_turn(
    project: str,
    *,
    open_name: str,
    kind: str,
    op_id: Optional[str],
    write: bool,
    max_wait: Optional[float],
    fwdata_path: Optional[Any] = None,
) -> ProjectTurn:
    """Take the project's turn, then wait on the LCM mutexes with what is left of ``max_wait``.

    ``open_name`` is the exact string the runner passes to OpenProject. Any
    warning about how it was chosen (``on_disk_project_stem_checked``) is the
    caller's to report. ``max_wait`` None = no limit, 0 = do not wait. Raises
    :class:`ProjectBusy` at the limit (and for a write when the queue itself
    fails); any other failure, cancellation included, releases the turn first.
    """
    start = time.monotonic()
    if max_wait is not None:
        max_wait = max(0.0, float(max_wait))
    warnings: List[str] = []
    if not pq.queue_enabled():
        return ProjectTurn(project, kind, write, None, warnings, None, 0.0)

    reporter = get_progress_reporter()

    async def _on_wait(info: Dict[str, Any]) -> None:
        # One clock for both phases, so the value never falls (T014).
        value = round(time.monotonic() - start, 1)
        await reporter.report(value, None, _queued_message(info, project))
        reporter.raise_floor(value)

    on_wait = _on_wait if reporter.enabled else None

    try:
        handle = await pq.acquire_turn(
            project, fwdata_path=fwdata_path, max_wait=max_wait, on_wait=on_wait)
    except pq.QueueTimeout as exc:
        d = exc.detail
        raise ProjectBusy(
            reason=pq.REASON_PROJECT_TURN, waited_seconds=time.monotonic() - start,
            ahead=int(d.get("ahead") or 0), holder=d.get("holder"),
            max_wait_seconds=max_wait, project=project, caller=kind,
        ) from exc
    except pq.QueueError as exc:
        if write:
            raise ProjectBusy(
                reason="queue_error", waited_seconds=time.monotonic() - start,
                max_wait_seconds=max_wait, project=project, error=str(exc),
                caller=kind,
            ) from exc
        warnings.append(
            "project queue failed ({}); this read goes ahead without waiting for its "
            "turn".format(exc))
        return ProjectTurn(project, kind, write, None, warnings, None,
                           time.monotonic() - start)

    if handle.warning:
        warnings.append(handle.warning)
    turn = ProjectTurn(project, kind, write, handle, warnings, None, 0.0)
    try:
        if handle.degraded:  # queue unavailable: no turn, no mutex wait (D1)
            return turn
        handle.write_holder(kind, op_id)
        remaining = None if max_wait is None else max(0.0, max_wait - (time.monotonic() - start))
        try:
            res = await pq.wait_for_lcm_mutexes(
                project, fwdata_path=fwdata_path, max_wait=remaining, on_wait=on_wait,
                open_name=open_name, mutex_checker=_default_mutex_checker())
        except pq.QueueTimeout as exc:
            d = exc.detail
            raise ProjectBusy(
                reason=pq.REASON_LCM_MUTEX, waited_seconds=time.monotonic() - start,
                ahead=0, holder=d.get("holder"), max_wait_seconds=max_wait,
                mutex=d.get("mutex"), mutex_state=d.get("state"),
                blockers=d.get("blockers"), warnings=warnings + list(d.get("warnings") or []),
                project=project, caller=kind,
            ) from exc
        warnings.extend(res.get("warnings") or [])
        for cleared_name in res.get("cleared") or []:
            if cleared_name.endswith("_Mutex"):
                warnings.append(
                    "Cleared an abandoned project mutex ({}) left by an earlier "
                    "process before this run (issue #499).".format(cleared_name)
                )
            elif cleared_name == pq.MACHINE_WS_MUTEX:
                warnings.append(
                    "Cleared an abandoned global writing-system mutex before this "
                    "run (issue #302)."
                )
        turn._mutex_reason = res.get("reason")
        turn._total_waited = time.monotonic() - start
        if not turn._mutex_reason and not handle.waited:
            turn._total_waited = 0.0
        return turn
    except BaseException:
        turn.release()
        raise
