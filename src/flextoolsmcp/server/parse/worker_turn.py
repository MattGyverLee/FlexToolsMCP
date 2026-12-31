"""
The parse worker's turn at its project (#499 T021; design D2, D4, D5, D6).

Worker-process only, like the other worker_*.py modules: never imported by the
MCP server process (see `worker_main.py`'s header).

WHAT IT DOES. Several MCP server processes share one FieldWorks project, and
LCM blocks inside an open that meets another open. So before the worker opens
its project it takes the project's TURN (`project_queue`), waits until LCM's
own mutexes are free, opens, detaches, and lets the turn go. Everything that
waits for the turn happens on the worker's MAIN thread, inside
`ParseWorker._ensure_project_open`; nothing under the server's
`WorkerPool._lock` ever waits (the worker says `ready` before it opens).

WHAT STAYS RESPONSIVE WHILE IT WAITS. `project_queue.acquire_turn_sync` and
`wait_for_lcm_mutexes_sync` take a `cancel_event` and only ever call
`is_set()` and `wait(t)` on it. `_Probe` is that object. Its `wait(t)` does
the work the main loop cannot do while it is blocked:

  * a cancelled run's waiting words are answered at once (the reader thread
    has already marked the run cancelled; the probe answers it);
  * a control request (engine check, scope, parameters, ...) that has waited
    `CONTROL_WAIT_LIMIT_SECONDS` for the project gets `project_busy`, while the
    runs behind it go on waiting (one sent with `"wait": "run"` waits like a run);
  * shutdown or stdin-closed ends the wait AT ONCE (it does not drain a queued
    run): everything pending is answered with an error, no ticket is left. (A
    worker whose turn is free never waits, so it opens and drains as before);
  * when nothing pending wants the project any more, the wait ends.

WHICH TURN IS KEPT. After the open the worker asks its backend two facts
(`turn_facts()`): is it detached, and is the project shared? A detached
worker lets the turn go at once. A worker that stayed attached to a SHARED
project also lets go (its close takes no turn, as today); one attached to an
UNSHARED project keeps the turn until the project is closed. Since T023 an
unshared worker detaches too (`detach_parse_worker`), so that keeping happens
only when it could not: an unknown backend, a model version that differs from
the LCM's, unsaved changes, a failed step. A crashed worker keeps nothing: the turn handle dies with
the process.

THE FILING WORKER (#514 T030, design D2/D6.6) uses this same class with
`kind="filing", write=True`. It never detaches: sharing ON it holds the turn
for its open, lets go while it writes (other opens may proceed), and takes
the turn again for its close -- after its last save, waiting at most
`CLOSE_WAIT_LIMIT_SECONDS`, then closing anyway, so a save never depends on
a turn. Sharing OFF (or unknown) it keeps the turn for the whole job, so
everyone else gets `project_busy` naming the filing run. A write also
differs when the queue itself fails after joining: a read goes ahead with a
warning, a write refuses with `project_busy` (`queue_error`) and opens
nothing (design D1).

`FLEXTOOLSMCP_PROJECT_QUEUE=off` and `FLEXTOOLSMCP_LCM_MUTEX_CHECK=off` are
honoured the way `project_turn` honours them. A `QueueError` is a read going
ahead without the turn, with a warning in the log.

MESSAGES TO THE SERVER (additive):

    {"type": "turn", "state": "queued" | "acquired" | "released",
     "run_ids": [str], "ahead": int, "holder": {...}|null, "reason": str,
     "waited_seconds": float, "stalled": bool}

`queued` is sent only when the worker really waits, again about every 5 s.
`stalled` is copied from the queue's wait info (False when absent).
`waited_seconds` on `released` repeats the wait that preceded the turn.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Optional

from .. import project_queue as pq
from .worker_protocol import _emit, _log

#: A control request that has waited this long for the project gets
#: `project_busy` (design D6.4). Runs wait without a limit.
CONTROL_WAIT_LIMIT_SECONDS = 300.0

#: A control request sent with `"wait": "run"` waits like a run, without the
#: limit: the measurement's parameter read IS its open (design D5, D6.4).
RUN_WAIT = "run"

#: Filing's close turn (design D6.6): after the last save, wait at most this
#: long for the turn, then close anyway.
CLOSE_WAIT_LIMIT_SECONDS = 30.0

#: How long `_Probe.wait` sleeps between looks at the worker's state.
_SLICE_SECONDS = 0.05

#: Test hook: the stub worker takes a turn, as this kind of real worker
#: (`detached`, `detached_unshared`, `attached_shared`, `attached_unshared`). Unset = no turn.
ENV_STUB_TURN = "FLEXTOOLSMCP_STUB_TURN"
#: Test hook: seconds the stub's open takes (the turn is held meanwhile).
ENV_STUB_OPEN_SECONDS = "FLEXTOOLSMCP_STUB_OPEN_SECONDS"

STUB_TURN_MODES = ("detached", "detached_unshared", "attached_shared", "attached_unshared")


class TurnWaitEnded(Exception):
    """The wait ended without the turn: nothing pending wants the project now.

    Every request of the call was already answered (cancelled or busy).
    """


class WorkerStopping(Exception):
    """Shutdown or stdin-closed ended the wait; the caller answers everything."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(
            "The parse worker was stopped while it waited for the project's "
            "turn; nothing was parsed. Start the run again."
        )


class _Entry:
    """A request the caller of `open_project` already took off the queues."""

    __slots__ = ("request_id", "run_id", "kind", "unlimited", "first_seen", "answered")

    def __init__(self, request_id: Any, run_id: Any, kind: str, unlimited: bool = False) -> None:
        self.request_id = request_id
        self.run_id = run_id
        self.kind = kind  # "word" | "control"
        self.unlimited = unlimited  # waits like a run: no 300 s limit
        self.first_seen: Optional[float] = None
        self.answered = False


class _Probe:
    """The `cancel_event` handed to `project_queue`; see the module docstring."""

    def __init__(self, turn: "WorkerTurn", worker: Any, in_hand: tuple, words: bool) -> None:
        self.turn = turn
        self.worker = worker
        self.entries = [
            _Entry(rid, run, "word" if words else "control", unlimited)
            for rid, run, unlimited in in_hand
        ]
        #: request ids this probe already answered (cancelled / busy).
        self.answered: set = set()
        self.stop_reason: Optional[str] = None
        #: Set by the first `wait`: only a worker that really waits is stopped
        #: by shutdown. One whose turn is free opens and drains, as it always did.
        self._waited = False
        #: parked messages' first look: id(message) -> clock
        self._seen: dict[int, float] = {}

    # -- the two methods project_queue calls ------------------------------

    def is_set(self) -> bool:
        if not self._waited:
            return False
        if self.stop_reason is None:
            w = self.worker
            if w._draining.is_set():
                self.stop_reason = "shutdown"
            elif w._stdin_closed.is_set():
                self.stop_reason = "stdin_closed"
        return self.stop_reason is not None

    def wait(self, timeout: Optional[float] = None) -> bool:
        self._waited = True
        end = self.turn._clock() + (timeout or 0.0)
        while True:
            self._tick()
            if self.is_set():
                return True
            left = end - self.turn._clock()
            if left <= 0:
                return False
            time.sleep(min(left, _SLICE_SECONDS))

    # -- the work of the main loop, done while it cannot run --------------

    def run_ids(self) -> list:
        w = self.worker
        ids = {e.run_id for e in self.entries
               if not e.answered and e.run_id}
        try:
            ids.update(key[0] for key in list(w._pending_meta))
        except RuntimeError:  # the reader thread added one mid-copy: next tick
            pass
        return sorted(r for r in ids if r and not w._queue.is_cancelled(r))

    def first_run_id(self) -> Optional[str]:
        ids = self.run_ids()
        return ids[0] if ids else None

    def _tick(self) -> None:
        w = self.worker
        now = self.turn._clock()
        limit = self.turn.control_wait_limit
        for e in self.entries:
            if e.answered:
                continue
            if e.kind == "word":
                if w._queue.is_cancelled(e.run_id):
                    e.answered = True
                    self.answered.add(e.request_id)
                    w._answer_word_cancelled({"request_id": e.request_id}, e.run_id)
                    w._report_cancelled(e.run_id)
            elif not e.unlimited:
                if e.first_seen is None:
                    e.first_seen = now
                elif now - e.first_seen >= limit:
                    e.answered = True
                    self.answered.add(e.request_id)
                    self.turn._answer_busy(e.request_id, e.run_id, limit)
                    if self.turn.write:
                        # A filing setup that was told project_busy must not
                        # then open and file anyway when the turn frees.
                        self.stop_reason = "control_busy"
        # A resolve that only asks "is the index ready?" is never made to wait.
        w._answer_unindexed_resolves()
        # A cancelled run's other words (the reader thread marked them).
        w._drain_cancellations()
        # Controls and resolves parked for the main loop.
        expired: list = []
        with w._resolve_lock:
            for name in ("_resolve_pending", "_control_pending"):
                keep = []
                for message in getattr(w, name):
                    if name == "_control_pending" and message.get("type") not in w._OPENING_CONTROLS:
                        keep.append(message)
                        continue
                    first = self._seen.setdefault(id(message), now)
                    if message.get("wait") != RUN_WAIT and now - first >= limit:
                        expired.append(message)
                    else:
                        keep.append(message)
                setattr(w, name, keep)
        for message in expired:
            self._seen.pop(id(message), None)
            self.turn._answer_busy(message.get("request_id"), message.get("run_id"), limit)
        if self.stop_reason is None and not self._anyone_wants():
            self.stop_reason = "nobody_wants"

    def _anyone_wants(self) -> bool:
        if any(not e.answered for e in self.entries):
            return True
        return self.worker._anything_wants_open()


class WorkerTurn:
    """Takes the project's turn around the worker's open (see the module docstring)."""

    def __init__(
        self,
        project_name: str,
        *,
        emit: Callable[[dict], None] = _emit,
        clock: Callable[[], float] = time.monotonic,
        control_wait_limit: float = CONTROL_WAIT_LIMIT_SECONDS,
        kind: str = "parse",
        write: bool = False,
    ) -> None:
        self.project_name = project_name
        #: Holder kind (`parse` / `filing`) and whether this open writes.
        #: A write refuses on a queue failure instead of going ahead, keeps
        #: the turn unless the project is known shared, and retakes it to
        #: close (see the module docstring).
        self.kind = kind
        self.write = write
        #: LCM builds its mutex names from the string it is opened with. The
        #: handlers give the worker the on-disk spelling, so it is used as is.
        self.open_name = project_name
        self._emit = emit
        self._clock = clock
        self.control_wait_limit = control_wait_limit
        #: The turn kept after an attached, unshared open; released at close.
        self._kept: Optional[pq.TurnHandle] = None
        self._last: dict[str, Any] = {}
        self._waited = 0.0
        self._probe: Optional[_Probe] = None
        self._lock = threading.Lock()
        #: T026: this OPEN's entry in the project's registry of detached
        #: readers (sharing ON). Made after a successful detach, closed when the
        #: project is closed: a later attached open must not count as registered.
        self._reader: Optional[pq.ReaderRegistration] = None

    # -- the open ----------------------------------------------------------

    def open_project(self, worker: Any, in_hand: tuple = (), words: bool = False) -> set:
        """Open `worker`'s backend under the turn. Returns request ids already answered.

        Raises :class:`WorkerStopping` (shutdown / stdin closed),
        :class:`TurnWaitEnded` (nothing wants the project any more), or what
        the backend's open raised.
        """
        backend = worker._backend
        if not pq.queue_enabled():
            backend.open()
            return set()
        probe = _Probe(self, worker, in_hand, words)
        self._probe = probe
        self._last = {}
        try:
            handle = self._take(probe)
            try:
                backend.open()
                facts = backend.turn_facts()
            except BaseException:
                self._give_back(handle, probe, "open_failed")
                raise
            self._after_open(handle, probe, facts)
            self._register_reader(facts)
            return probe.answered
        except BaseException as exc:
            # The caller must not answer these again (exactly one answer each).
            try:
                exc.answered_request_ids = set(probe.answered)  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 -- an exception that takes no attributes
                pass
            raise
        finally:
            self._probe = None

    def _take(self, probe: _Probe) -> Optional[pq.TurnHandle]:
        """Take the turn. If "queued" was announced, "acquired" or "released" follows.

        However the wait ends (a cancel, a queue error, a failed holder write),
        the client that heard `queued` hears `released` too. Without it the
        client's `turn_queued` stays True for ever and its timeouts stay off.
        """
        start = self._clock()
        announced = [False]
        acquired = [False]

        def _on_wait(info: dict) -> None:
            self._last = dict(info)
            announced[0] = True
            self._send("queued", probe, info=info)

        reason = "turn_failed"
        try:
            handle = self._take_inner(probe, start, _on_wait, acquired)
        except (TurnWaitEnded, WorkerStopping):
            reason = probe.stop_reason or "cancelled"
            raise
        finally:
            if announced[0] and not acquired[0]:
                self._waited = round(self._clock() - start, 3)
                self._send("released", probe, reason=reason)
        return handle

    def _take_inner(self, probe: _Probe, start: float, on_wait: Callable[[dict], None],
                    acquired: list) -> Optional[pq.TurnHandle]:
        try:
            handle = pq.acquire_turn_sync(
                self.project_name, max_wait=None, on_wait=on_wait, cancel_event=probe)
        except pq.QueueCancelled:
            self._stopped(probe, start)
        except pq.QueueError as exc:
            if self.write:
                # Design D1: the queue failed AFTER joining, so somebody else
                # may hold the turn. A write stops; nothing is opened.
                try:
                    from ..project_turn import ProjectBusy
                except (ImportError, ValueError) as _dual_first_exc:
                    try:
                        from server.project_turn import ProjectBusy
                    except (ImportError, ValueError) as _dual_second_exc:
                        _dual_first_exc.__cause__ = exc  # preserve outer tier in chain
                        raise _dual_second_exc from _dual_first_exc

                raise ProjectBusy(
                    reason="queue_error", waited_seconds=self._clock() - start,
                    max_wait_seconds=self.control_wait_limit,
                    project=self.project_name, error=str(exc),
                ) from exc
            # A read cannot damage anything: go ahead without the turn.
            _log(f"project queue failed ({exc}); this open goes ahead without its turn")
            return None
        if handle.warning:
            _log(handle.warning)
        if handle.degraded:  # queue off or unavailable: no turn, no mutex wait (D1)
            return None
        try:
            handle.write_holder(self.kind, probe.first_run_id(), runner_pid=os.getpid())
            self._wait_for_mutexes(probe, on_wait)
        except pq.QueueCancelled:
            handle.release()
            self._stopped(probe, start)
        except BaseException:
            handle.release()
            raise
        self._waited = round(self._clock() - start, 3)
        self._send("acquired", probe, handle=handle)
        acquired[0] = True
        return handle

    def _wait_for_mutexes(self, probe: _Probe, on_wait: Callable[[dict], None]) -> None:
        try:
            from ..project_turn import _default_mutex_checker

            result = pq.wait_for_lcm_mutexes_sync(
                self.project_name, max_wait=None, on_wait=on_wait, cancel_event=probe,
                open_name=self.open_name, mutex_checker=_default_mutex_checker())
        except pq.QueueCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 -- advisory for a read only
            if self.write:
                try:
                    from ..project_turn import ProjectBusy
                except (ImportError, ValueError) as _dual_first_exc:
                    try:
                        from server.project_turn import ProjectBusy
                    except (ImportError, ValueError) as _dual_second_exc:
                        _dual_first_exc.__cause__ = exc  # preserve outer tier in chain
                        raise _dual_second_exc from _dual_first_exc

                raise ProjectBusy(
                    reason=pq.REASON_LCM_MUTEX, waited_seconds=self._waited,
                    max_wait_seconds=self.control_wait_limit,
                    project=self.project_name,
                ) from exc
            _log(f"LCM mutex wait failed ({type(exc).__name__}: {exc}); opening anyway")
            return
        for warning in result.get("warnings") or []:
            _log(f"LCM mutex check: {warning}")

    def _stopped(self, probe: _Probe, start: float) -> None:
        """The wait was cancelled: raise why (`_take` balances a `queued` already sent)."""
        self._waited = round(self._clock() - start, 3)
        if probe.stop_reason in ("shutdown", "stdin_closed"):
            raise WorkerStopping(probe.stop_reason)
        raise TurnWaitEnded(probe.stop_reason or "cancelled")

    # -- after the open ----------------------------------------------------

    def _after_open(self, handle: Optional[pq.TurnHandle], probe: _Probe, facts: dict) -> None:
        if handle is None:
            return
        if self.write and not self._backend_open(probe):
            # The open produced no project (the filing surface probe refused
            # before opening): there is no job to keep a turn for.
            self._give_back(handle, probe, "not_opened")
            return
        if self.write:
            # Filing never detaches. Sharing ON: turn for the open only, and
            # again for the close. OFF or unknown: the whole job (D2).
            keep = facts.get("shared") is not True
        else:
            keep = (not facts.get("detached")) and facts.get("shared") is not True
        if keep:
            with self._lock:
                self._kept = handle
            return
        self._give_back(handle, probe, "opened")

    @staticmethod
    def _backend_open(probe: _Probe) -> bool:
        try:
            return bool(probe.worker._backend.is_open())
        except Exception:  # noqa: BLE001 -- unknown counts as open: keep the turn
            return True

    @property
    def kept(self) -> bool:
        """Is a turn being kept until the project closes?"""
        with self._lock:
            return self._kept is not None and self._kept.held

    def close_after_save(self, close: Callable[[], None],
                         max_wait: float = CLOSE_WAIT_LIMIT_SECONDS) -> None:
        """Close a filing project under its turn (design D2, D6.6).

        The caller has ALREADY saved: the last save never depends on a turn.
        A kept turn (sharing OFF) is released after the close. Otherwise the
        turn is retaken for the close, waiting at most `max_wait`; on a
        timeout or a queue failure the close goes ahead anyway. `close`
        raising propagates, with any turn taken here released first.
        """
        if self.kept or not pq.queue_enabled():
            try:
                close()
            finally:
                self.project_closed()
            return
        handle: Optional[pq.TurnHandle] = None
        start = self._clock()
        announced = False

        def _on_wait(info: dict) -> None:
            nonlocal announced
            announced = True
            self._last = dict(info)
            self._send("queued", None, info=info)

        try:
            handle = pq.acquire_turn_sync(
                self.project_name, max_wait=max_wait, on_wait=_on_wait)
            if handle.warning:
                _log(handle.warning)
            if handle.degraded:
                handle = None
            else:
                handle.write_holder(self.kind, None, runner_pid=os.getpid())
                self._waited = round(self._clock() - start, 3)
                if announced:
                    self._send("acquired", None, handle=handle)
        except Exception as exc:  # noqa: BLE001 -- D6.6: close anyway
            _log(f"filing close turn not taken ({type(exc).__name__}: {exc}); "
                 "closing anyway")
            handle = None
            if announced:
                self._waited = round(self._clock() - start, 3)
                self._send("released", None, reason="close_turn_unavailable")
        try:
            close()
        finally:
            if handle is not None:
                handle.release()
                self._send("released", None, reason="closed")
            self.project_closed()

    def _register_reader(self, facts: dict) -> None:
        """Say "attached, holds no lock" in the registry, once per open (T026, D4).

        Only for the outcome "detached" on a SHARED project: sharing OFF has no
        commit-log section to be clear about. Same project key as the turn
        (no `fwdata_path`, as `acquire_turn_sync` is called). Never raises.
        """
        self._close_reader()
        if not (facts.get("detached") and facts.get("shared") is True):
            return
        registration = pq.register_detached_reader(self.project_name)
        if registration.warning:
            _log(registration.warning)
        with self._lock:
            self._reader = registration

    def _close_reader(self) -> None:
        with self._lock:
            registration, self._reader = self._reader, None
        if registration is not None:
            registration.close()

    def project_closed(self) -> None:
        """The backend released its project: close the reader entry, give back a kept turn."""
        self._close_reader()
        with self._lock:
            handle, self._kept = self._kept, None
        if handle is not None:
            handle.release()
            self._send("released", None, reason="closed")

    def _give_back(self, handle: Optional[pq.TurnHandle], probe: Optional[_Probe],
                   reason: str) -> None:
        if handle is None:
            return
        handle.release()
        self._send("released", probe, reason=reason)

    # -- messages ----------------------------------------------------------

    def _send(self, state: str, probe: Optional[_Probe], *, info: Optional[dict] = None,
              handle: Optional[pq.TurnHandle] = None, reason: Optional[str] = None) -> None:
        info = info or {}
        last = self._last
        message = {
            "type": "turn",
            "state": state,
            "run_ids": probe.run_ids() if probe is not None else [],
            "ahead": int(info.get("ahead") or (handle.ahead_at_start if handle else 0) or 0),
            "holder": info.get("holder"),
            "reason": info.get("reason") or reason or last.get("reason") or pq.REASON_PROJECT_TURN,
            "waited_seconds": round(float(info.get("waited_seconds", self._waited) or 0.0), 3),
            "stalled": bool(info.get("stalled", False)),
        }
        try:
            self._emit(message)
        except Exception as exc:  # noqa: BLE001 -- a report, never a gate
            _log(f"turn message failed: {type(exc).__name__}: {exc}")

    def _answer_busy(self, request_id: Any, run_id: Any, limit: float) -> None:
        """A control request waited `limit` seconds: `project_busy`, detail as `ProjectBusy`."""
        if request_id is None:
            return
        try:
            from ..project_turn import ProjectBusy
        except (ImportError, ValueError) as _dual_first_exc:
            try:
                from server.project_turn import ProjectBusy
            except (ImportError, ValueError) as _dual_second_exc:
                raise _dual_second_exc from _dual_first_exc

        last = self._last
        busy = ProjectBusy(
            reason=last.get("reason") or pq.REASON_PROJECT_TURN, waited_seconds=limit,
            ahead=int(last.get("ahead") or 0), holder=last.get("holder"),
            max_wait_seconds=limit, mutex=last.get("mutex"), mutex_state=last.get("state"),
            blockers=last.get("blockers"), project=self.project_name,
            show_queue_timeout_hint=False,
        )
        try:
            self._emit({
                "type": "error", "request_id": request_id, "run_id": run_id,
                "error_code": "project_busy", "detail": busy.detail,
                "message": busy.message,
            })
        except Exception as exc:  # noqa: BLE001
            _log(f"project_busy message failed: {type(exc).__name__}: {exc}")
