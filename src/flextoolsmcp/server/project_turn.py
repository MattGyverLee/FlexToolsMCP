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

def _next_steps(reason: str, holder: Optional[Dict[str, Any]]) -> List[str]:
    if reason == pq.REASON_LCM_MUTEX:
        return [
            "1. Another program has the project open, or left one of its locks behind. A running "
            "parse may be what is attached: check flextools_parse_status, and cancel it with "
            "flextools_parse_cancel if you do not need it.",
            "2. Otherwise close FieldWorks or FLExTools for this project (or wait for them), "
            "then re-submit the same call. Nothing was executed and nothing was written.",
            "3. Raise queue_timeout_seconds (up to 3600) to wait longer.",
        ]
    if reason == "queue_error":
        return [
            "1. Nothing was executed and nothing was written. Re-submit the same call.",
            "2. If it keeps failing, check that the queue directory is writable "
            "(FLEXTOOLSMCP_QUEUE_DIR) and restart this MCP server.",
        ]
    kind = (holder or {}).get("kind")
    who = " ({})".format(kind) if kind else ""
    return [
        "1. Another request{} holds this project's turn. Nothing was executed and nothing "
        "was written. Re-submit the same call in a moment.".format(who),
        "2. If it is a parse run, flextools_parse_status shows it and flextools_parse_cancel "
        "stops it.",
        "3. Raise queue_timeout_seconds (up to 3600) to wait longer.",
    ]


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
                 error: Optional[str] = None):
        self.reason = reason
        who = ""
        if holder and holder.get("kind"):
            who = " (held by {})".format(holder["kind"])
        if reason == pq.REASON_LCM_MUTEX:
            self.message = (
                "Project '{}' is in use by another program (LCM mutex {} is {}) after {:.0f}s. "
                "Nothing was executed and nothing was written."
            ).format(project, mutex or "?", mutex_state or "busy", waited_seconds)
        elif reason == "queue_error":
            self.message = (
                "Project '{}': the access queue failed ({}), so it is unknown whether another "
                "request holds the project. Nothing was executed and nothing was written."
            ).format(project, error or "unknown error")
        else:
            self.message = (
                "Project '{}' is in use by another request{} after {:.0f}s "
                "({} ahead in line). Nothing was executed and nothing was written."
            ).format(project, who, waited_seconds, ahead)
        steps = _next_steps(reason, holder)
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

def _queued_message(info: Dict[str, Any]) -> str:
    if info.get("reason") == pq.REASON_LCM_MUTEX:
        return "Waiting for another program to release the project ({})".format(
            info.get("mutex") or "LCM lock")
    ahead = info.get("ahead") or 0
    holder = (info.get("holder") or {}).get("kind")
    return "Queued for the project: {} ahead{}".format(
        ahead, " (held by {})".format(holder) if holder else "")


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
        await reporter.report(value, None, _queued_message(info))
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
            max_wait_seconds=max_wait, project=project,
        ) from exc
    except pq.QueueError as exc:
        if write:
            raise ProjectBusy(
                reason="queue_error", waited_seconds=time.monotonic() - start,
                max_wait_seconds=max_wait, project=project, error=str(exc),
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
                project=project,
            ) from exc
        warnings.extend(res.get("warnings") or [])
        turn._mutex_reason = res.get("reason")
        turn._total_waited = time.monotonic() - start
        if not turn._mutex_reason and not handle.waited:
            turn._total_waited = 0.0
        return turn
    except BaseException:
        turn.release()
        raise
