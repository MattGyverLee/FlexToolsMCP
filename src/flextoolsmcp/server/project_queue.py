"""Cross-process, per-project queue ("turn") for FieldWorks project access.

Issue #499, design: specs/project-access-queue/design.md (D1, D4, D5).

Several server processes can open the same FieldWorks project at once and
block inside LCM. This module gives each project ONE *turn*, machine-wide:

* ``turn.lock``    opened with share mode 0; an open handle IS the turn.
* ``*.ticket``     one per waiter, opened with FILE_FLAG_DELETE_ON_CLOSE so it
                   vanishes when its process dies; sorted names give FIFO.
* ``holder.json``  advisory record of who holds the turn (never script text).
                   Trusted only while ``turn.lock`` is held.

Nothing in the server imports this module yet (CP1 of the plan).

Public API
----------
``acquire_turn_sync(project, ...) -> TurnHandle``
``await acquire_turn(project, ...) -> TurnHandle``
    ``max_wait``: seconds; 0 = do not wait; None = no limit.
    ``on_wait(info)``: progress callback while waiting (dict with
    ``event``, ``waited_seconds``, ``ahead``, ``holder``).
    Raises :class:`QueueTimeout` (``.detail``: holder, waited_seconds, ahead,
    reason, max_wait_seconds). Async cancellation drops the ticket.
    If the queue cannot even be set up (before a ticket exists), or
    ``FLEXTOOLSMCP_PROJECT_QUEUE=off``, the returned handle has ``held=False``
    and ``degraded=True`` (with ``warning``): the caller proceeds without the
    queue. Once queued, a persistent failure raises :class:`QueueError`
    instead (cycle 2 P1.2: never open a project while another process may
    hold the turn).
``TurnHandle``: ``release()`` (idempotent), ``write_holder()``,
    ``inherit_for_spawn()``, ``others_waiting()``.
``queue_status(project)``: read-only ``{held, holder, waiting, ...}``.
``others_waiting(project)``.
``check_mutexes(names, allow_clear=False)``: zero-wait named-mutex check.
``project_mutex_clear_decision(project, ..., open_name=...)``: the D4 rule for clearing an
    abandoned ``<Project>_Mutex``.
``wait_for_lcm_mutexes_sync(project, *, open_name, ...)`` / ``await wait_for_lcm_mutexes(...)``:
    the turn holder's 500 ms poll of the project and machine-wide mutexes.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import os
import random
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_IS_WIN = sys.platform == "win32"

ENV_QUEUE_DIR = "FLEXTOOLSMCP_QUEUE_DIR"
ENV_QUEUE_SWITCH = "FLEXTOOLSMCP_PROJECT_QUEUE"
ENV_FROZEN_HEAD = "FLEXTOOLSMCP_QUEUE_FROZEN_HEAD_SECONDS"

#: A head ticket that has not taken a FREE turn for this long is skipped.
FROZEN_HEAD_SECONDS = 10.0
#: Poll cadence while waiting (seconds).
POLL_INTERVAL = 0.1
#: How often ``on_wait`` is called while waiting (seconds).
PROGRESS_INTERVAL = 5.0

REASON_PROJECT_TURN = "project_turn"
REASON_LCM_MUTEX = "lcm_mutex"

#: Machine-wide SIL writing-system repository mutex (see teardown_recovery.py).
MACHINE_WS_MUTEX = "C:_ProgramData_SIL_WritingSystemRepository_3"
#: Poll cadence of the LCM mutex wait (design D4).
LCM_POLL_INTERVAL = 0.5

#: A sharing violation on turn.lock may be another waiter's momentary probe:
#: retry this many times (10-20 ms apart) before calling the turn busy.
_SHARING_RETRIES = 3
#: Consecutive transient failures tolerated while queued before QueueError.
_MAX_TRANSIENT_FAILURES = 5
#: Busy readings in a row that count as a sustained (real) holder.
_SUSTAINED_BUSY_READS = 2

_TURN_FILE = "turn.lock"
_HOLDER_FILE = "holder.json"
_TICKET_SUFFIX = ".ticket"
_READER_SUFFIX = ".reader"

ENV_STALLED_SECONDS = "FLEXTOOLSMCP_QUEUE_STALLED_SECONDS"
#: A waiter with no limit and two or more tickets ahead is told the queue is
#: "stalled" once the turn has been FREE this long (design D1).
STALLED_SECONDS = 60.0


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class QueueTimeout(Exception):
    """The turn was not obtained within ``max_wait``.

    ``detail``: ``{"reason", "holder", "waited_seconds", "ahead",
    "max_wait_seconds"}``.
    """

    def __init__(self, detail: Dict[str, Any]):
        self.detail = detail
        super().__init__(
            "project turn not obtained after {:.1f}s (ahead: {}, holder: {})".format(
                detail.get("waited_seconds", 0.0),
                detail.get("ahead"),
                (detail.get("holder") or {}).get("kind"),
            )
        )

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.detail)


class QueueCancelled(Exception):
    """A synchronous wait was cancelled through its ``cancel_event``."""


class QueueError(Exception):
    """The queue machinery failed AFTER this process queued.

    The caller must not open the project as if it had the turn (another
    process may hold it). Failures before a ticket exists are different: they
    return a degraded pass-through handle instead.
    """


class _TicketMissing(Exception):
    """Internal: our own ticket is not in the directory listing."""


# ---------------------------------------------------------------------------
# Locations
# ---------------------------------------------------------------------------

def queue_enabled() -> bool:
    return os.environ.get(ENV_QUEUE_SWITCH, "").strip().lower() not in (
        "off", "0", "false", "no", "disabled",
    )


def queue_root() -> Path:
    override = os.environ.get(ENV_QUEUE_DIR)
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return Path(base) / "flextoolsmcp" / "project-queue"


def project_key_checked(
    project: str, fwdata_path: Optional[Any] = None
) -> "tuple[str, Optional[str]]":
    """``(key, warning)``. ``warning`` is set when project discovery RAISED and
    the key was built from the name instead of the path: another process that
    finds the path would get a different queue, so there is no exclusion
    between them (cycle 3 P2-e). Callers must put it in their result.
    """
    warning: Optional[str] = None
    if fwdata_path is None:
        try:
            from .project_discovery import get_project_fwdata_path
            fwdata_path = get_project_fwdata_path(project)
        except Exception as exc:
            fwdata_path = None
            warning = (
                "project discovery failed ({}: {}); the queue for {!r} is keyed "
                "by name, so it may not exclude a process that finds the path"
            ).format(type(exc).__name__, exc, project)
    if fwdata_path:
        basis = "path:" + os.path.normcase(os.path.abspath(str(fwdata_path)))
    else:
        basis = "name:" + str(project).casefold()
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:20], warning


def project_key(project: str, fwdata_path: Optional[Any] = None) -> str:
    """Stable key: hash of the normalised .fwdata path, else of the folded name.

    Discards the warning of :func:`project_key_checked`; the acquire and
    status paths use that one and report it.
    """
    return project_key_checked(project, fwdata_path)[0]


def project_queue_dir(project: str, fwdata_path: Optional[Any] = None) -> Path:
    return queue_root() / project_key(project, fwdata_path)


def _queue_dir_checked(
    project: str, fwdata_path: Optional[Any] = None
) -> "tuple[Path, Optional[str]]":
    key, warning = project_key_checked(project, fwdata_path)
    return queue_root() / key, warning


def _frozen_head_seconds() -> float:
    raw = os.environ.get(ENV_FROZEN_HEAD)
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return FROZEN_HEAD_SECONDS


def _stalled_seconds() -> float:
    raw = os.environ.get(ENV_STALLED_SECONDS)
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return STALLED_SECONDS


# ---------------------------------------------------------------------------
# Native layer
# ---------------------------------------------------------------------------

def _new_ticket_name(qdir: Path) -> str:
    """``<20-digit-prefix>-<pid>-<rand>.ticket``; sorted names give FIFO.

    The prefix is max(time_ns, highest listed prefix + 1) so a clock that goes
    backwards cannot let a newcomer jump the queue (cycle 2 P2.4).
    """
    prefix = time.time_ns()
    try:
        for n in os.listdir(qdir):
            if n.endswith(_TICKET_SUFFIX):
                try:
                    prefix = max(prefix, int(n.split("-", 1)[0]) + 1)
                except ValueError:
                    pass
    except OSError:
        pass
    return "{:020d}-{}-{}{}".format(
        prefix, os.getpid(), secrets.token_hex(3), _TICKET_SUFFIX
    )


if _IS_WIN:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _DELETE = 0x00010000
    _SYNCHRONIZE = 0x00100000
    _MUTEX_MODIFY_STATE = 0x0001
    _FILE_SHARE_READ = 0x1
    _FILE_SHARE_DELETE = 0x4
    _CREATE_NEW = 1
    _OPEN_EXISTING = 3
    _OPEN_ALWAYS = 4
    _FILE_ATTRIBUTE_NORMAL = 0x80
    _FILE_FLAG_DELETE_ON_CLOSE = 0x04000000
    _INVALID_HANDLE = ctypes.c_void_p(-1).value
    _ERR_FILE_NOT_FOUND = 2
    _ERR_PATH_NOT_FOUND = 3
    _ERR_FILE_EXISTS = 80
    _ERR_SHARING = 32
    _ERR_LOCK = 33
    _WAIT_OBJECT_0 = 0
    _WAIT_ABANDONED = 0x80
    _WAIT_TIMEOUT = 0x102

    _k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.OpenMutexW.restype = wintypes.HANDLE
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    _k32.ReleaseMutex.restype = wintypes.BOOL

    def _create_file(path, access, share, disposition, flags):
        h = _k32.CreateFileW(
            str(path), access, share, None, disposition, flags, None
        )
        if h is None or h == _INVALID_HANDLE:
            return None, ctypes.get_last_error()
        return h, 0

    def _native_open_turn(path: Path, create: bool = True):
        """Return a handle, or None when the turn is busy (or absent and not creating)."""
        h, err = _create_file(
            path, _GENERIC_READ | _GENERIC_WRITE, 0,
            _OPEN_ALWAYS if create else _OPEN_EXISTING, _FILE_ATTRIBUTE_NORMAL,
        )
        if h is not None:
            return h
        if err in (_ERR_SHARING, _ERR_LOCK):
            return None
        if not create and err in (_ERR_FILE_NOT_FOUND, _ERR_PATH_NOT_FOUND):
            return None
        raise OSError(err, "CreateFileW(turn.lock) failed: winerror {}".format(err))

    def _native_make_ticket(qdir: Path):
        for _ in range(8):
            name = _new_ticket_name(qdir)
            h, err = _create_file(
                qdir / name,
                _GENERIC_READ | _GENERIC_WRITE | _DELETE,
                _FILE_SHARE_READ | _FILE_SHARE_DELETE,
                _CREATE_NEW,
                _FILE_FLAG_DELETE_ON_CLOSE,
            )
            if h is not None:
                return name, h
            if err != _ERR_FILE_EXISTS:
                raise OSError(err, "CreateFileW(ticket) failed: winerror {}".format(err))
        raise OSError("could not create a unique ticket")

    def _native_close(handle) -> None:
        _k32.CloseHandle(handle)

    def _native_drop_ticket(qdir: Path, name: str, handle) -> None:
        _k32.CloseHandle(handle)  # DELETE_ON_CLOSE removes the file

    def _native_list_tickets(qdir: Path) -> List[str]:
        return sorted(n for n in os.listdir(qdir) if n.endswith(_TICKET_SUFFIX))

else:  # POSIX: smoke tests only
    import fcntl

    def _native_open_turn(path: Path, create: bool = True):
        flags = os.O_RDWR | (os.O_CREAT if create else 0)
        try:
            fd = os.open(str(path), flags, 0o600)
        except FileNotFoundError:
            return None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return None
        return fd

    def _native_make_ticket(qdir: Path):
        name = _new_ticket_name(qdir)
        fd = os.open(str(qdir / name), os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return name, fd

    def _native_close(handle) -> None:
        try:
            os.close(handle)
        except OSError:
            pass

    def _native_drop_ticket(qdir: Path, name: str, handle) -> None:
        try:
            os.unlink(str(qdir / name))
        except OSError:
            pass
        _native_close(handle)

    def _native_list_tickets(qdir: Path) -> List[str]:
        live = []
        for n in sorted(os.listdir(qdir)):
            if not n.endswith(_TICKET_SUFFIX):
                continue
            try:
                fd = os.open(str(qdir / n), os.O_RDWR)
            except OSError:
                continue
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                live.append(n)  # locked by its owner: alive
            else:
                try:
                    os.unlink(str(qdir / n))  # owner died: stale
                except OSError:
                    pass
            finally:
                os.close(fd)
        return live


# ---------------------------------------------------------------------------
# Holder record
# ---------------------------------------------------------------------------

def _read_holder(qdir: Path) -> Optional[Dict[str, Any]]:
    try:
        with open(qdir / _HOLDER_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_holder_atomic(qdir: Path, record: Dict[str, Any], attempts: int = 10) -> bool:
    tmp = qdir / "{}.{}.tmp".format(_HOLDER_FILE, secrets.token_hex(4))
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        for attempt in range(attempts):
            try:
                os.replace(tmp, qdir / _HOLDER_FILE)
                return True
            except PermissionError:
                time.sleep(0.02 * (attempt + 1))  # a reader has it open
        return False
    except OSError:
        return False
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


_RESERVED_HOLDER_KEYS = ("token", "server_pid")


#: How long acquire keeps trying to replace a previous holder's record when a
#: reader has the file open, before it gives the turn back (cycle 3 P2-c).
_HOLDER_CLEAR_SECONDS = 6.0


def _clear_stale_holder(qdir: Path, handle: "TurnHandle") -> None:
    """Make sure the previous holder's record cannot be read as ours.

    Unlink; if a reader has the file open, overwrite it with a placeholder
    carrying this handle's token. Both are retried for up to
    ``_HOLDER_CLEAR_SECONDS``. If neither worked the previous holder's record
    would be shown as the current one, so this raises ``QueueError`` and the
    caller gives the turn back (cycle 2 P1.3, cycle 3 P2-c).
    """
    placeholder = {
        "server_pid": os.getpid(), "runner_pid": None, "kind": "unknown",
        "op_id": None, "started_epoch": time.time(), "token": handle.token,
        "placeholder": True,
    }
    deadline = time.monotonic() + _HOLDER_CLEAR_SECONDS
    attempt = 0
    while True:
        try:
            os.unlink(qdir / _HOLDER_FILE)
            return
        except FileNotFoundError:
            return
        except OSError:
            pass
        if _write_holder_atomic(qdir, placeholder, attempts=3):
            return
        if time.monotonic() >= deadline:
            raise QueueError(
                "could not replace the previous holder record in {}; "
                "giving the turn back rather than show it as current".format(qdir)
            )
        attempt += 1
        time.sleep(min(0.25, 0.02 * attempt))


def _try_open_turn(path: Path, create: bool = True):
    """Open turn.lock; None only for a SUSTAINED sharing violation.

    Other waiters (and queue_status) open turn.lock with share 0 for a
    moment, so a single violation may be a collision, not a holder (cycle 2
    P1.1).
    """
    for i in range(_SHARING_RETRIES + 1):
        h = _native_open_turn(path, create)
        if h is not None:
            return h
        if i < _SHARING_RETRIES:
            time.sleep(random.uniform(0.010, 0.020))
    return None


# ---------------------------------------------------------------------------
# TurnHandle
# ---------------------------------------------------------------------------

class TurnHandle:
    """A held turn (or a pass-through when the queue is bypassed)."""

    def __init__(
        self,
        project: str,
        qdir: Optional[Path],
        native_handle: Any = None,
        *,
        waited_seconds: float = 0.0,
        ahead_at_start: int = 0,
        degraded: bool = False,
        warning: Optional[str] = None,
        bypass_reason: Optional[str] = None,
    ):
        self.project = project
        self.queue_dir = qdir
        self._native = native_handle
        self._lock = threading.RLock()
        self._released = native_handle is None
        self.token = secrets.token_hex(8)
        self.waited_seconds = waited_seconds
        self.ahead_at_start = ahead_at_start
        #: True when the queue was bypassed (off switch or queue failure).
        self.degraded = degraded
        self.warning = warning
        self.bypass_reason = bypass_reason

    @property
    def held(self) -> bool:
        return not self._released

    @property
    def waited(self) -> bool:
        return self.waited_seconds > 0.0 or self.ahead_at_start > 0

    def queue_info(self) -> Dict[str, Any]:
        """The ``queue`` block for a result that waited (design D5)."""
        return {
            "waited_seconds": round(self.waited_seconds, 3),
            "ahead_at_start": self.ahead_at_start,
            "reason": REASON_PROJECT_TURN,
        }

    def write_holder(
        self,
        kind: str,
        op_id: Optional[str] = None,
        runner_pid: Optional[int] = None,
        **extra: Any,
    ) -> bool:
        """Record who holds the turn. Advisory; returns False if it failed."""
        if self._released or self.queue_dir is None:
            return False
        record = {
            "server_pid": os.getpid(),
            "runner_pid": runner_pid,
            "kind": kind,
            "op_id": op_id,
            "started_epoch": time.time(),
            "token": self.token,
        }
        for key, value in extra.items():
            if key not in _RESERVED_HOLDER_KEYS:  # never overwrite identity
                record[key] = value
        return _write_holder_atomic(self.queue_dir, record)

    def update_holder(self, **fields: Any) -> bool:
        """Merge fields (e.g. ``runner_pid``) into this handle's record."""
        if self._released or self.queue_dir is None:
            return False
        current = _read_holder(self.queue_dir)
        if not current or current.get("token") != self.token:
            return False
        for key, value in fields.items():
            if key not in _RESERVED_HOLDER_KEYS:
                current[key] = value
        return _write_holder_atomic(self.queue_dir, current)

    def _set_inheritable_locked(self, value: bool) -> None:
        if _IS_WIN:
            os.set_handle_inheritable(self._native, value)
        else:
            os.set_inheritable(self._native, value)

    def _spawn_kwargs_locked(self) -> Dict[str, Any]:
        h = self._native
        if _IS_WIN:
            import subprocess
            si = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [h]})
            return {"startupinfo": si}
        return {"pass_fds": (h,), "close_fds": True}

    @contextlib.contextmanager
    def inherit_for_spawn(self):
        """Context manager: the turn handle is inheritable ONLY inside it.

        ``with h.inherit_for_spawn() as kwargs: subprocess.Popen(cmd, **kwargs)``
        ``kwargs`` is empty when nothing is held. The handle lock is held for
        the whole block, so ``release()`` from another thread waits until the
        spawn returns (a closed, reused handle number can never be passed),
        and inheritance ends in a ``finally``. Keep the block to the spawn
        itself: a different inherit-all child started inside it would also
        keep the turn (cycle 2 P2.7).
        """
        with self._lock:
            if self._released or self._native is None:
                yield {}
                return
            self._set_inheritable_locked(True)
            try:
                yield self._spawn_kwargs_locked()
            finally:
                if self._native is not None:
                    try:
                        self._set_inheritable_locked(False)
                    except OSError:
                        pass

    def others_waiting(self) -> bool:
        """True if any other ticket is waiting for this project's turn."""
        if self.queue_dir is None:
            return False
        try:
            return len(_native_list_tickets(self.queue_dir)) > 0
        except OSError:
            return False

    def release(self) -> bool:
        """Give up the turn. Idempotent; True only for the call that released."""
        with self._lock:
            if self._released:
                return False
            self._released = True
            native, self._native = self._native, None
        try:
            _native_close(native)
        except Exception:
            pass
        return True

    def __enter__(self) -> "TurnHandle":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.release()

    async def __aenter__(self) -> "TurnHandle":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        self.release()

    def __del__(self) -> None:  # best effort; never raises
        try:
            self.release()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Acquire
# ---------------------------------------------------------------------------

def _bypass(project: str, why: str, warning: Optional[str]) -> TurnHandle:
    return TurnHandle(
        project, None, None, degraded=True, warning=warning, bypass_reason=why
    )


def _safe_callback(on_wait: Optional[Callable[[Dict[str, Any]], None]], info: Dict[str, Any]) -> None:
    if on_wait is None:
        return
    try:
        on_wait(info)
    except Exception:
        pass


def _acquire_blocking(
    project: str,
    fwdata_path: Optional[Any],
    max_wait: Optional[float],
    on_wait: Optional[Callable[[Dict[str, Any]], None]],
    cancel_event: Optional[threading.Event],
) -> TurnHandle:
    if not queue_enabled():
        return _bypass(project, "off", None)

    ticket = None
    qdir: Optional[Path] = None
    key_warning: Optional[str] = None
    try:
        qdir, key_warning = _queue_dir_checked(project, fwdata_path)
        qdir.mkdir(parents=True, exist_ok=True)
        turn_path = qdir / _TURN_FILE
        ticket = _native_make_ticket(qdir)
    except Exception as exc:
        return _bypass(
            project, "unavailable",
            "project queue unavailable ({}: {}); continuing without it".format(
                type(exc).__name__, exc
            ),
        )

    name, ticket_handle = ticket
    start = time.monotonic()
    ahead0: Optional[int] = None
    ahead = 0
    last_ahead: Optional[int] = None
    free_since: Optional[float] = None
    busy_streak = 0  # consecutive busy readings (after sharing retries)
    transient = 0
    announced = False
    had_to_wait = False  # any pass that did not get the turn
    last_progress = 0.0
    frozen = _frozen_head_seconds()
    stalled_after = _stalled_seconds()
    turn_native = None
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise QueueCancelled()
            now = time.monotonic()
            short_sleep = False
            try:
                tickets = _native_list_tickets(qdir)
                if name not in tickets:
                    # Never fall back to "head": that would jump the queue.
                    raise _TicketMissing()
                ahead = tickets.index(name)
                if ahead0 is None:
                    ahead0 = ahead
                if last_ahead is not None and ahead != last_ahead:
                    # Position changed: a free_since measured for the old
                    # neighbour says nothing about the new head (P2.6).
                    free_since = None
                    busy_streak = 0
                last_ahead = ahead
                is_head = ahead == 0
                busy = False
                # Frozen-head rule: only the NEXT ticket (ahead == 1) may skip a
                # head that has left a free turn untaken for `frozen` seconds.
                if is_head or (
                    ahead == 1 and free_since is not None and now - free_since >= frozen
                ):
                    turn_native = _try_open_turn(turn_path)
                    if turn_native is None:
                        # Second separated reading, as in queue_status: one run of
                        # collisions with another waiter's probe is not a holder
                        # (cycle 2 P1.1; Windows CI under constant probing).
                        time.sleep(random.uniform(0.05, 0.10))
                        turn_native = _try_open_turn(turn_path)
                    busy = turn_native is None
                    busy_streak = busy_streak + 1 if busy else 0
                else:
                    probe = _try_open_turn(turn_path)
                    if probe is None:
                        busy = True
                        # Other waiters probe momentarily too (retries absorb
                        # most). Only a sustained busy turn (a real holder)
                        # restarts the frozen-head clock.
                        busy_streak += 1
                        if busy_streak >= 4:
                            free_since = None
                    else:
                        _native_close(probe)  # momentary: we are not the head
                        busy_streak = 0
                        if free_since is None:
                            free_since = now
                if turn_native is not None:
                    break

                if max_wait == 0:
                    raise QueueTimeout({
                        "reason": REASON_PROJECT_TURN,
                        "holder": _read_holder(qdir) if busy else None,
                        "waited_seconds": round(now - start, 3),
                        "ahead": ahead,
                        "max_wait_seconds": max_wait,
                    })

                had_to_wait = True
                waited = now - start
                sustained = busy and busy_streak >= _SUSTAINED_BUSY_READS
                # Confirm a busy reading (one quick re-read) before acting on it.
                continue_poll = busy and not sustained
                short_sleep = continue_poll
                holder = _read_holder(qdir) if sustained else None
                if (
                    max_wait is not None and waited >= max_wait
                    and not continue_poll
                ):
                    raise QueueTimeout({
                        "reason": REASON_PROJECT_TURN,
                        "holder": holder,
                        "waited_seconds": round(waited, 3),
                        "ahead": ahead,
                        "max_wait_seconds": max_wait,
                    })
                if not continue_poll and on_wait is not None and (
                    not announced or now - last_progress >= PROGRESS_INTERVAL
                ):
                    info = {
                        "event": "queued" if not announced else "waiting",
                        "waited_seconds": round(waited, 3),
                        "ahead": ahead,
                        "holder": holder,
                    }
                    # D1: no limit, two or more ahead, the turn free for a long
                    # time: those ahead are not taking it. We still never skip two.
                    if (
                        max_wait is None and ahead >= 2 and free_since is not None
                        and now - free_since >= stalled_after
                    ):
                        info["stalled"] = True
                    _safe_callback(on_wait, info)
                    announced = True
                    last_progress = now
                transient = 0  # a whole pass worked
            except (QueueTimeout, QueueCancelled):
                raise
            except Exception as exc:  # noqa: BLE001 - transient while queued
                if turn_native is not None:
                    _native_close(turn_native)
                    turn_native = None
                transient += 1
                if transient > _MAX_TRANSIENT_FAILURES:
                    raise QueueError(
                        "project queue failed while waiting ({}: {})".format(
                            type(exc).__name__, exc
                        )
                    ) from exc
                if isinstance(exc, _TicketMissing):
                    try:  # recreate (goes to the back: safe, never early)
                        old = (name, ticket_handle)
                        name, ticket_handle = _native_make_ticket(qdir)
                        _native_drop_ticket(qdir, old[0], old[1])
                    except Exception:
                        pass
                    last_ahead = None
                short_sleep = True
            if cancel_event is not None:
                cancel_event.wait(0.02 if short_sleep else POLL_INTERVAL)
            else:
                time.sleep(0.02 if short_sleep else POLL_INTERVAL)

        waited_total = time.monotonic() - start
        handle = TurnHandle(
            project, qdir, turn_native,
            waited_seconds=waited_total if (had_to_wait or ahead0) else 0.0,
            ahead_at_start=ahead0 or 0,
            warning=key_warning,
        )
        turn_native = None
        # Clear the previous holder's record before dropping the ticket. If it
        # cannot be cleared, give the turn back: never show it as ours.
        try:
            _clear_stale_holder(qdir, handle)
        except QueueError:
            handle.release()
            raise
        except Exception:
            pass
        return handle
    finally:
        if turn_native is not None:
            _native_close(turn_native)
        try:
            _native_drop_ticket(qdir, name, ticket_handle)
        except Exception:
            pass


def acquire_turn_sync(
    project: str,
    *,
    fwdata_path: Optional[Any] = None,
    max_wait: Optional[float] = None,
    on_wait: Optional[Callable[[Dict[str, Any]], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> TurnHandle:
    """Block until the project's turn is ours. See the module docstring.

    ``on_wait`` is called on the calling thread. Raises :class:`QueueTimeout`
    at ``max_wait`` and :class:`QueueCancelled` if ``cancel_event`` is set.
    """
    return _acquire_blocking(project, fwdata_path, max_wait, on_wait, cancel_event)


async def _run_blocking_async(
    blocking: Callable[[Optional[Callable[[Dict[str, Any]], None]], threading.Event], Any],
    on_wait: Optional[Callable[[Dict[str, Any]], Any]],
) -> Any:
    """Run ``blocking(cb, cancel_event)`` on a daemon thread, off the loop.

    ``on_wait`` may be a plain function (called on the event loop) or a
    coroutine function (scheduled on it). Cancelling the awaiting task sets
    ``cancel_event`` and waits (without blocking the loop) for the thread. A
    result with a ``release()`` (a turn handle) that cannot be delivered is
    released here, explicitly.
    """
    loop = asyncio.get_running_loop()
    cancel_event = threading.Event()
    fut: "asyncio.Future[Any]" = loop.create_future()

    def _deliver(callback: Callable[..., None], *args: Any) -> bool:
        try:
            loop.call_soon_threadsafe(callback, *args)
            return True
        except RuntimeError:  # loop closed
            return False

    def _cb(info: Dict[str, Any]) -> None:
        if on_wait is None:
            return
        if inspect.iscoroutinefunction(on_wait):
            coro = on_wait(info)
            try:
                asyncio.run_coroutine_threadsafe(coro, loop)
            except RuntimeError:
                coro.close()  # no "never awaited" warning on a closed loop
        else:
            _deliver(lambda: _safe_callback(on_wait, info))

    def _drop(result: Any) -> None:
        release = getattr(result, "release", None)
        if release is not None:
            try:
                release()
            except Exception:
                pass

    def _set_result(result: Any) -> None:
        if fut.done():  # cancelled while the thread was finishing
            _drop(result)
        else:
            fut.set_result(result)

    def _set_exception(exc: BaseException) -> None:
        if not fut.done():
            fut.set_exception(exc)

    def _run() -> None:
        try:
            result = blocking(_cb if on_wait else None, cancel_event)
        except QueueCancelled:
            return
        except BaseException as exc:  # noqa: BLE001 - forwarded to the awaiter
            _deliver(_set_exception, exc)
            return
        if not _deliver(_set_result, result):
            _drop(result)  # loop closed mid-delivery (cycle 2 P2.8)

    thread = threading.Thread(target=_run, name="project-queue-wait", daemon=True)
    thread.start()
    try:
        return await fut
    except asyncio.CancelledError:
        cancel_event.set()
        # Prompt (the wait wakes on the event), but never block the loop.
        try:
            await asyncio.shield(asyncio.to_thread(thread.join, 5.0))
        except BaseException:  # noqa: BLE001 - a second cancel must not mask the first
            pass
        raise


async def acquire_turn(
    project: str,
    *,
    fwdata_path: Optional[Any] = None,
    max_wait: Optional[float] = None,
    on_wait: Optional[Callable[[Dict[str, Any]], Any]] = None,
) -> TurnHandle:
    """Async acquire. Polling runs on a daemon thread, off the event loop.

    ``on_wait`` may be a plain function (called on the event loop) or a
    coroutine function (scheduled on it). Cancelling the awaiting task drops
    the ticket before the CancelledError propagates.
    """
    return await _run_blocking_async(
        lambda cb, ev: _acquire_blocking(project, fwdata_path, max_wait, cb, ev),
        on_wait,
    )


# ---------------------------------------------------------------------------
# Status (read-only)
# ---------------------------------------------------------------------------

def queue_status(project: str, *, fwdata_path: Optional[Any] = None) -> Dict[str, Any]:
    """Read-only view: ``{enabled, held, holder, waiting, queue_dir, error}``.

    Creates nothing. "Held" is a momentary open-and-close probe of
    ``turn.lock``; the holder record is returned only while held. ``warning``
    is set when project discovery failed and the queue is keyed by name.
    """
    out: Dict[str, Any] = {
        "enabled": queue_enabled(), "held": False, "holder": None,
        "waiting": 0, "queue_dir": None, "error": None, "warning": None,
    }
    try:
        qdir, out["warning"] = _queue_dir_checked(project, fwdata_path)
        out["queue_dir"] = str(qdir)
        if not qdir.is_dir():
            return out
        if (qdir / _TURN_FILE).exists():
            probe = _try_open_turn(qdir / _TURN_FILE, create=False)
            if probe is None:
                # Held only after a second, separated reading, as acquire does:
                # one run of collisions with other probes is not a holder.
                time.sleep(random.uniform(0.05, 0.10))
                probe = _try_open_turn(qdir / _TURN_FILE, create=False)
            if probe is None:
                for _ in range(2):
                    # Extra separated probes: sustained failure means a holder;
                    # brief probe-thread collisions often clear on a later try.
                    time.sleep(random.uniform(0.05, 0.10))
                    probe = _try_open_turn(qdir / _TURN_FILE, create=False)
                    if probe is not None:
                        break
            if probe is not None:
                _native_close(probe)
            else:
                out["held"] = True
                out["holder"] = _read_holder(qdir)
        out["waiting"] = len(_native_list_tickets(qdir))
    except Exception as exc:
        out["error"] = "{}: {}".format(type(exc).__name__, exc)
    return out


def others_waiting(project: str, *, fwdata_path: Optional[Any] = None) -> bool:
    """True if any ticket is waiting for the project's turn."""
    return queue_status(project, fwdata_path=fwdata_path)["waiting"] > 0


# ---------------------------------------------------------------------------
# Registry of detached readers (T026, design D4)
# ---------------------------------------------------------------------------

class ReaderRegistration:
    """A detached reader's entry in the project's queue directory.

    ``registered`` is False when the file could not be made (``warning`` says
    why); the caller carries on: an unregistered reader only blocks clearing.
    ``close()`` is idempotent. The file also vanishes with the process.
    """

    def __init__(self, registered: bool, path: Optional[Path] = None,
                 handle: Any = None, warning: Optional[str] = None):
        self.registered = registered
        self.path = path
        self.warning = warning
        self._handle = handle

    def close(self) -> None:
        h, self._handle = self._handle, None
        if h is None:
            return
        try:
            if _IS_WIN:
                _native_close(h)  # DELETE_ON_CLOSE removes the file
            else:
                if self.path is not None:
                    try:
                        os.unlink(str(self.path))
                    except OSError:
                        pass
                _native_close(h)
        except Exception:  # noqa: BLE001
            pass


def _reader_pid(name: str) -> Optional[int]:
    if not name.endswith(_READER_SUFFIX):
        return None
    try:
        pid = int(name.split("-", 1)[0])
    except ValueError:
        return None
    return pid if pid > 0 else None


def register_detached_reader(
    project: str, fwdata_path: Optional[Any] = None
) -> ReaderRegistration:
    """Say "this process is attached to the project but holds no lock" (T026).

    Creates ``<pid>-<rand>.reader`` in the project's queue directory, opened
    with FILE_FLAG_DELETE_ON_CLOSE so it disappears with the process. A parse
    worker calls this AFTER it has detached. Never raises: on failure the
    returned object has ``registered=False`` and a ``warning``.
    """
    try:
        qdir, _warn = _queue_dir_checked(project, fwdata_path)
        qdir.mkdir(parents=True, exist_ok=True)
        for _ in range(8):
            name = "{}-{}{}".format(os.getpid(), secrets.token_hex(3), _READER_SUFFIX)
            path = qdir / name
            if _IS_WIN:
                h, err = _create_file(
                    path, _GENERIC_READ | _GENERIC_WRITE | _DELETE,
                    _FILE_SHARE_READ | _FILE_SHARE_DELETE, _CREATE_NEW,
                    _FILE_FLAG_DELETE_ON_CLOSE,
                )
                if h is not None:
                    return ReaderRegistration(True, path, h)
                if err != _ERR_FILE_EXISTS:
                    raise OSError(err, "CreateFileW(reader) failed: winerror {}".format(err))
            else:
                try:
                    fd = os.open(str(path), os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    continue
                return ReaderRegistration(True, path, fd)
        raise OSError("could not create a unique reader file")
    except Exception as exc:  # noqa: BLE001
        return ReaderRegistration(
            False, warning="could not register as a detached reader ({}: {}); "
            "a mutex left abandoned stays uncleared while this process is attached".format(
                type(exc).__name__, exc))


def registered_reader_pids(
    project: str, *, fwdata_path: Optional[Any] = None,
    pid_alive: Optional[Callable[[int], bool]] = None,
) -> List[int]:
    """Pids of the live registered detached readers of this project; never raises.

    Creates nothing. A file whose pid is no longer alive (POSIX leftovers, a
    reused name) is not counted.
    """
    try:
        qdir, _warn = _queue_dir_checked(project, fwdata_path)
        if not qdir.is_dir():
            return []
        alive = pid_alive or _default_pid_alive
        pids = set()
        for n in os.listdir(qdir):
            pid = _reader_pid(n)
            if pid is not None and alive(pid):
                pids.add(pid)
        return sorted(pids)
    except Exception:  # noqa: BLE001
        return []


def _default_pid_alive(pid: int) -> bool:
    try:
        from .project_access import _pid_is_alive
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from server.project_access import _pid_is_alive
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc
    return _pid_is_alive(pid)


# ---------------------------------------------------------------------------
# Named-mutex check (D4)
# ---------------------------------------------------------------------------

STATE_FREE = "free"
STATE_BUSY = "busy"
STATE_ABANDONED = "abandoned"
STATE_ABANDONED_CLEARED = "abandoned_cleared"
STATE_MISSING = "missing"
STATE_ERROR = "error"


def _check_one_mutex(name: str, allow_clear: bool) -> Dict[str, Any]:
    """Runs on ONE thread: open, zero-wait acquire, release (or not), close."""
    res: Dict[str, Any] = {
        "name": name, "state": STATE_ERROR, "cleared": False,
        "left_abandoned": None, "detail": None,
    }
    if not _IS_WIN:
        res["state"] = STATE_MISSING
        res["detail"] = "named Win32 mutexes exist only on Windows"
        return res
    h = _k32.OpenMutexW(_SYNCHRONIZE | _MUTEX_MODIFY_STATE, False, name)
    if not h:
        err = ctypes.get_last_error()
        if err in (_ERR_FILE_NOT_FOUND, _ERR_PATH_NOT_FOUND):
            res["state"] = STATE_MISSING
        else:
            res["detail"] = "OpenMutexW failed: winerror {}".format(err)
        return res
    try:
        r = _k32.WaitForSingleObject(h, 0)
        if r == _WAIT_OBJECT_0:
            _k32.ReleaseMutex(h)
            res["state"] = STATE_FREE
        elif r == _WAIT_TIMEOUT:
            res["state"] = STATE_BUSY
        elif r == _WAIT_ABANDONED:
            if allow_clear:
                _k32.ReleaseMutex(h)
                res["state"] = STATE_ABANDONED_CLEARED
                res["cleared"] = True
                res["left_abandoned"] = False
            else:
                # The wait consumed the abandoned flag and made this thread the
                # owner. Not releasing, and ending this thread while it still
                # owns the mutex, makes Windows mark it abandoned again.
                res["state"] = STATE_ABANDONED
                res["left_abandoned"] = True
                res["_owned"] = True
        else:
            res["detail"] = "WaitForSingleObject returned {}".format(r)
    finally:
        _k32.CloseHandle(h)  # closing does not release ownership
    return res


def check_mutexes(names: List[str], allow_clear: bool = False) -> List[Dict[str, Any]]:
    """Zero-wait check of named mutexes. Never waits, never raises.

    One result per name: ``{name, state, cleared, left_abandoned, detail}``
    with state in free / busy / abandoned / abandoned_cleared / missing / error.

    ``allow_clear=False``: an abandoned mutex is reported (``abandoned``) and
    left abandoned: the zero-wait acquire is done on a short-lived thread that
    ends while owning it, so Windows marks it abandoned again
    (``left_abandoned`` True). ``allow_clear=True``: acquired and released in
    the same call on the same thread (``abandoned_cleared``).
    """
    results: List[Dict[str, Any]] = []
    for name in names:
        box: Dict[str, Any] = {}

        def _work(n: str = name, b: Dict[str, Any] = box) -> None:
            try:
                b["r"] = _check_one_mutex(n, allow_clear)
            except Exception as exc:  # noqa: BLE001
                b["r"] = {
                    "name": n, "state": STATE_ERROR, "cleared": False,
                    "left_abandoned": None,
                    "detail": "{}: {}".format(type(exc).__name__, exc),
                }

        t = threading.Thread(target=_work, name="mutex-check", daemon=True)
        t.start()
        t.join(timeout=10.0)
        res = box.get("r") or {
            "name": name, "state": STATE_ERROR, "cleared": False,
            "left_abandoned": None, "detail": "mutex check thread did not finish",
        }
        res.pop("_owned", None)
        results.append(res)
    return results


async def check_mutexes_async(
    names: List[str], allow_clear: bool = False
) -> List[Dict[str, Any]]:
    """``check_mutexes`` without blocking the event loop."""
    return await asyncio.get_running_loop().run_in_executor(
        None, lambda: check_mutexes(names, allow_clear)
    )


def lcm_mutex_health_snapshot(
    project: str,
    *,
    fwdata_path: Optional[Any] = None,
    open_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Read-only LCM mutex snapshot for flextools_health (#499).

    Never waits and never clears: ``check_mutexes(..., allow_clear=False)`` only.
    """
    if not project:
        return {
            "open_name": None,
            "mutexes": [],
            "project_mutex_may_clear": None,
            "project_mutex_blockers": None,
            "project_queue_enabled": queue_enabled(),
        }
    resolved = open_name or on_disk_project_stem(project, fwdata_path)
    pname = resolved + "_Mutex"
    mutexes = check_mutexes([MACHINE_WS_MUTEX, pname], allow_clear=False)
    decision = project_mutex_clear_decision(
        project, fwdata_path=fwdata_path, open_name=resolved
    )
    return {
        "open_name": resolved,
        "mutexes": mutexes,
        "project_mutex_may_clear": bool(decision.get("may_clear")),
        "project_mutex_blockers": list(decision.get("blockers") or []),
        "project_mutex_attached_pids": decision.get("attached_pids"),
        "project_queue_enabled": queue_enabled(),
    }


# ---------------------------------------------------------------------------
# D4: when may an abandoned <Project>_Mutex be cleared?
# ---------------------------------------------------------------------------

BLOCKER_SECTION_PRESENT = "commit_log_section_present"
BLOCKER_SECTION_UNKNOWN = "commit_log_section_unknown"
#: The section decoded, and a live process that is not a registered reader is attached.
BLOCKER_ATTACHED = "commit_log_attached_processes"
BLOCKER_LOCK_HOLDER_ALIVE = "lock_holder_alive"
BLOCKER_LOCK_HOLDER_UNKNOWN = "lock_holder_unknown"
BLOCKER_FWDATA_MISSING = "fwdata_missing"
BLOCKER_FWDATA_MISSING_BAK = "fwdata_missing_bak_present"

_FILE_MAP_READ = 0x0004
_ERR_ACCESS_DENIED = 5


def on_disk_project_stem_checked(
    project: str, fwdata_path: Optional[Any] = None
) -> "tuple[str, Optional[str]]":
    """The project's name as spelled by the ``.fwdata`` file on disk.

    LCM builds ``<Name>_Mutex`` and ``<Name>_CommitLogMetadata`` from the
    spelling passed to OpenProject, and Windows object names are
    case-sensitive, so a caller's ``myproj`` would look for objects that LCM
    created as ``MyProj_...``. Windows file lookups ignore case, so neither
    ``exists()`` nor ``resolve()`` repairs the spelling: the real directory
    listing is read instead. An OPENER calls this once to fix its ``open_name``
    and reports the warning; the mutex wait and the clear rule take that string
    as given and never look the spelling up again.

    ``fwdata_path`` (when given) only locates the folder and the name to
    match; its own spelling is never trusted. Falls back to the caller's
    string when nothing matches or the listing fails (the old behaviour), and
    then the second item is a warning: a wrong-case name would make a BUSY
    mutex look missing (cycle 3 P2-b). ``(stem, None)`` when it matched.
    """
    why = "no matching .fwdata on disk"
    try:
        from .project_discovery import _FWDATA_EXT, get_projects_directory

        if fwdata_path:
            given = Path(str(fwdata_path))
            folder, want = given.parent, given.stem
        else:
            got = get_projects_directory()
            if got is None:
                return project, _stem_warning(project, "projects directory unknown")
            base = Path(got[0])
            folders = sorted(
                n for n in os.listdir(base) if n.casefold() == project.casefold()
            )
            if not folders:
                return project, _stem_warning(project, why)
            folder = base / (project if project in folders else folders[0])
            want = project
        stems = sorted(
            n[: -len(_FWDATA_EXT)]
            for n in os.listdir(folder)
            if n.casefold().endswith(_FWDATA_EXT.casefold())
            and n[: -len(_FWDATA_EXT)].casefold() == want.casefold()
        )
        if not stems:
            return project, _stem_warning(project, why)
        return (want if want in stems else stems[0]), None
    except Exception as exc:
        return project, _stem_warning(
            project, "listing failed: {}: {}".format(type(exc).__name__, exc))


def _stem_warning(project: str, why: str) -> str:
    return (
        "could not confirm the on-disk spelling of {!r} ({}); using it as given, "
        "so a mutex that differs only in case would not be seen as busy"
    ).format(project, why)


def on_disk_project_stem(project: str, fwdata_path: Optional[Any] = None) -> str:
    """The on-disk stem; see :func:`on_disk_project_stem_checked` (drops the warning)."""
    return on_disk_project_stem_checked(project, fwdata_path)[0]


def commit_log_section_name(project: str) -> str:
    """OS name of the shared-memory section LCM creates for a project.

    ``SharedXMLBackendProvider.CommitLogMetadataName`` is
    ``ProjectId.Name + "_CommitLogMetadata"``, passed unchanged to
    ``MemoryMappedFile.CreateOrOpen`` (liblcm,
    ``Infrastructure/Impl/SharedXMLBackendProvider.cs:256-282``), which on
    Windows is CreateFileMapping's lpName. Confirmed from the LCM source; not
    observed on a live process.
    """
    return project + "_CommitLogMetadata"


def _section_present(name: str) -> Optional[bool]:
    """True/False if a named section exists, None if that cannot be told.

    Read-only: OpenFileMappingW with FILE_MAP_READ, closed at once. Never maps
    a view and never writes.
    """
    if not _IS_WIN:
        return None
    _k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.OpenFileMappingW.restype = wintypes.HANDLE
    h = _k32.OpenFileMappingW(_FILE_MAP_READ, False, name)
    if h:
        _k32.CloseHandle(h)
        return True
    err = ctypes.get_last_error()
    if err in (_ERR_FILE_NOT_FOUND, _ERR_PATH_NOT_FOUND):
        return False
    if err == _ERR_ACCESS_DENIED:
        return True  # it exists; we just may not open it
    return None


def _default_fwdata_path(project: str) -> Optional[Path]:
    try:
        from .project_discovery import get_projects_directory, _FWDATA_EXT
        got = get_projects_directory()
        if got is None:
            return None
        return Path(got[0]) / project / (project + _FWDATA_EXT)
    except Exception:
        return None


def _default_lock_holder_state(project: str) -> str:
    """'none' / 'dead' / 'alive' / 'unknown' from the .fwdata.lock file."""
    try:
        from .project_access import read_lock_holder, _pid_is_alive
        holder = read_lock_holder(project)
        if holder is None:
            return "none"
        if holder.pid is None:
            return "unknown"  # unparseable lock: do not guess
        return "alive" if _pid_is_alive(holder.pid) else "dead"
    except Exception:
        return "unknown"


def _attached_blockers(
    project: str,
    fwdata_path: Optional[Any],
    section: str,
    metadata_reader: Optional[Callable[[str], Any]],
    reader_pids: Optional[Callable[[], List[int]]],
    pid_alive: Optional[Callable[[int], bool]],
):
    """``(attached_pids, blocking_pids)`` for a present section.

    ``attached_pids`` is None when the metadata could not be read in full, or
    lists no peer at all (then nothing is known and the caller blocks). ``blocking_pids`` are the attached
    pids that are alive (or unknown, or 0) and not registered readers.
    """
    try:
        if metadata_reader is None:
            from .commit_log_reader import read_commit_log_metadata
            metadata_reader = read_commit_log_metadata
        meta = metadata_reader(section)
        if meta is None:
            return None, []
        pids = [int(p.pid) for p in meta.peers]
        if not pids:
            # A section that exists but lists nobody: some process still holds
            # it (mid-open, not yet in Peers, or mid-close). The section goes
            # with its last handle, so LCM leaves nothing behind after a clean
            # exit and this cannot be a permanent block. Nothing is known: block.
            return None, []
        alive_fn = pid_alive or _default_pid_alive
        try:
            registered = set(
                reader_pids() if reader_pids is not None
                else registered_reader_pids(project, fwdata_path=fwdata_path)
            )
        except Exception:  # noqa: BLE001 - unreadable registry: nobody is registered
            registered = set()
        blocking = []
        for pid in pids:
            if pid > 0 and pid in registered:
                continue
            try:
                dead = pid > 0 and not alive_fn(pid)
            except Exception:  # noqa: BLE001 - unknown counts as alive
                dead = False
            if not dead:
                blocking.append(pid)
        return pids, blocking
    except Exception:  # noqa: BLE001
        return None, []


def project_mutex_clear_decision(
    project: str,
    *,
    fwdata_path: Optional[Any] = None,
    section_check: Optional[Callable[[str], Optional[bool]]] = None,
    lock_holder_state: Optional[Callable[[str], str]] = None,
    open_name: str,
    metadata_reader: Optional[Callable[[str], Any]] = None,
    reader_pids: Optional[Callable[[], List[int]]] = None,
    pid_alive: Optional[Callable[[int], bool]] = None,
) -> Dict[str, Any]:
    """May an ABANDONED ``<project>_Mutex`` be cleared? (design D4, rule 2).

    Yes only when ALL hold:

    * the named section ``<project>_CommitLogMetadata`` is absent (no LCM
      process is attached, reader or not). This replaces the earlier "no
      FieldWorks process" test, which missed FLExTools GUIs, script hosts and
      Paratext plugins (cycle 2 lex-domain, f);
    * the ``.fwdata.lock`` holder is dead (or there is no lock file);
    * the ``.fwdata`` file exists.

    A section whose state cannot be read blocks. A PRESENT section no longer
    blocks when its metadata decodes in full (``commit_log_reader``) AND every
    attached pid is dead or a registered detached reader of ours
    (:func:`register_detached_reader`, any session). Otherwise it blocks:
    ``commit_log_attached_processes`` (``blocking_pids`` says who) or, when the
    bytes do not decode, ``commit_log_section_present`` (``attached_pids`` is
    None). A pid that is 0 or whose state is unknown counts as alive.
    ``metadata_reader(section_name)``, ``reader_pids()`` and
    ``pid_alive(pid)`` are injectable for tests.

    ``section_check(name) -> True/False/None`` and
    ``lock_holder_state(project) -> 'none'|'dead'|'alive'|'unknown'`` are
    injectable for tests. Returns ``{may_clear, blockers, fwdata_exists,
    fwdata_missing_with_bak, commit_log_section, commit_log_section_present,
    lock_holder}``. A missing ``.fwdata`` beside a ``.bak`` is reported with
    its own blocker.

    ``open_name`` is REQUIRED: the exact string passed to OpenProject. The
    section name is built from it unchanged (no spelling lookup here), so it is
    the same object family as ``open_name + "_Mutex"`` (design D1).
    """
    blockers: List[str] = []
    section = commit_log_section_name(open_name)
    try:
        present = (section_check or _section_present)(section)
    except Exception:
        present = None
    attached_pids: Optional[List[int]] = None
    blocking_pids: List[int] = []
    if present is True:
        attached_pids, blocking_pids = _attached_blockers(
            project, fwdata_path, section, metadata_reader, reader_pids, pid_alive)
        if attached_pids is None:
            blockers.append(BLOCKER_SECTION_PRESENT)  # could not be read
        elif blocking_pids:
            blockers.append(BLOCKER_ATTACHED)
    elif present is None:
        blockers.append(BLOCKER_SECTION_UNKNOWN)

    try:
        lock_state = (lock_holder_state or _default_lock_holder_state)(project)
    except Exception:
        lock_state = "unknown"
    if lock_state == "alive":
        blockers.append(BLOCKER_LOCK_HOLDER_ALIVE)
    elif lock_state not in ("none", "dead"):
        blockers.append(BLOCKER_LOCK_HOLDER_UNKNOWN)

    fwdata = Path(str(fwdata_path)) if fwdata_path else _default_fwdata_path(project)
    exists = False
    missing_with_bak = False
    if fwdata is None:
        blockers.append(BLOCKER_FWDATA_MISSING)
    else:
        exists = fwdata.is_file()
        if not exists:
            try:
                missing_with_bak = any(
                    n.lower().endswith(".bak") and n.casefold().startswith(project.casefold())
                    for n in os.listdir(fwdata.parent)
                )
            except OSError:
                missing_with_bak = False
            blockers.append(
                BLOCKER_FWDATA_MISSING_BAK if missing_with_bak else BLOCKER_FWDATA_MISSING
            )
    return {
        "may_clear": not blockers,
        "blockers": blockers,
        "fwdata_exists": exists,
        "fwdata_missing_with_bak": missing_with_bak,
        "commit_log_section": section,
        "commit_log_section_present": present,
        "attached_pids": attached_pids,
        "blocking_pids": blocking_pids,
        "lock_holder": lock_state,
    }


# ---------------------------------------------------------------------------
# D4: the turn holder's wait on the LCM mutexes
# ---------------------------------------------------------------------------

def _wait_lcm_mutexes_blocking(
    project: str,
    fwdata_path: Optional[Any],
    max_wait: Optional[float],
    on_wait: Optional[Callable[[Dict[str, Any]], None]],
    cancel_event: Optional[threading.Event],
    poll_interval: float,
    open_name: str,
    machine_mutex: str,
    mutex_checker: Callable[..., List[Dict[str, Any]]],
    decision_kwargs: Dict[str, Any],
) -> Dict[str, Any]:
    start = time.monotonic()
    warnings: List[str] = []
    warned = set()
    cleared: List[str] = []
    announced = False
    last_progress = 0.0

    def _check(names, allow_clear):
        res = mutex_checker(names, allow_clear)
        return {r.get("name"): r for r in res}

    def _warn(key: str, text: str) -> None:
        if key not in warned:
            warned.add(key)
            warnings.append(text)

    pname = open_name + "_Mutex"
    ever_waited = False

    while True:
        if cancel_event is not None and cancel_event.is_set():
            raise QueueCancelled()
        now = time.monotonic()
        waiting_on: Optional[str] = None
        state = None
        blockers: List[str] = []
        try:
            # Machine-wide mutex: cleared when abandoned, as today (#302).
            m = _check([machine_mutex], True).get(machine_mutex, {})
            ms = m.get("state")
            if ms == STATE_ABANDONED_CLEARED:
                if machine_mutex not in cleared:
                    cleared.append(machine_mutex)
            elif ms == STATE_BUSY or ms == STATE_ABANDONED:
                waiting_on, state = machine_mutex, ms
            elif ms == STATE_ERROR:
                _warn(machine_mutex, "could not check {}: {}".format(
                    machine_mutex, m.get("detail")))

            if waiting_on is None:
                p = _check([pname], False).get(pname, {})
                ps = p.get("state")
                if ps == STATE_BUSY:
                    waiting_on, state = pname, ps
                elif ps == STATE_ABANDONED:
                    decision = project_mutex_clear_decision(
                        project, fwdata_path=fwdata_path, open_name=open_name,
                        **decision_kwargs
                    )
                    blockers = decision["blockers"]
                    if decision["may_clear"]:
                        p2 = _check([pname], True).get(pname, {})
                        if p2.get("state") == STATE_ABANDONED_CLEARED:
                            cleared.append(pname)
                        elif p2.get("state") in (STATE_BUSY, STATE_ABANDONED):
                            waiting_on, state = pname, p2.get("state")
                        elif p2.get("state") == STATE_ERROR:
                            _warn(pname + ":clear", "could not clear {}: {}".format(
                                pname, p2.get("detail")))
                    else:
                        waiting_on, state = pname, ps
                elif ps == STATE_ERROR:
                    _warn(pname, "could not check {}: {}".format(pname, p.get("detail")))
        except Exception as exc:  # noqa: BLE001 - checking failed: carry on
            _warn("checker", "LCM mutex check failed ({}: {}); continuing".format(
                type(exc).__name__, exc))
            waiting_on = None

        waited = now - start
        if waiting_on is None:
            return {
                "waited_seconds": round(waited, 3), "cleared": cleared,
                "warnings": warnings,
                "reason": REASON_LCM_MUTEX if ever_waited else None,
            }
        ever_waited = True  # something was busy on this pass: a real wait
        if max_wait is not None and waited >= max_wait:
            raise QueueTimeout({
                "reason": REASON_LCM_MUTEX, "holder": None,
                "waited_seconds": round(waited, 3), "ahead": 0,
                "max_wait_seconds": max_wait,
                "mutex": waiting_on, "state": state, "blockers": blockers,
                "warnings": list(warnings),
            })
        if on_wait is not None and (
            not announced or now - last_progress >= PROGRESS_INTERVAL
        ):
            _safe_callback(on_wait, {
                "event": "queued" if not announced else "waiting",
                "waited_seconds": round(waited, 3), "ahead": 0, "holder": None,
                "reason": REASON_LCM_MUTEX, "mutex": waiting_on, "state": state,
                "blockers": blockers,
            })
            announced = True
            last_progress = now
        if cancel_event is not None:
            cancel_event.wait(poll_interval)
        else:
            time.sleep(poll_interval)


def wait_for_lcm_mutexes_sync(
    project: str,
    *,
    fwdata_path: Optional[Any] = None,
    max_wait: Optional[float] = None,
    on_wait: Optional[Callable[[Dict[str, Any]], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    poll_interval: float = LCM_POLL_INTERVAL,
    open_name: str,
    machine_mutex: str = MACHINE_WS_MUTEX,
    mutex_checker: Optional[Callable[..., List[Dict[str, Any]]]] = None,
    section_check: Optional[Callable[[str], Optional[bool]]] = None,
    lock_holder_state: Optional[Callable[[str], str]] = None,
) -> Dict[str, Any]:
    """Poll ``<open_name>_Mutex`` and the machine-wide mutex until both are free.

    For the turn holder only (so one poller per project). Checks every
    ``poll_interval`` (500 ms) up to ``max_wait`` seconds (0 = check once;
    None = no limit). The machine-wide mutex is cleared when abandoned; the
    project mutex only when :func:`project_mutex_clear_decision` allows it,
    otherwise the wait continues. If a check itself fails, the wait ends with
    a warning in the result. At the limit raises :class:`QueueTimeout` with
    ``reason == "lcm_mutex"`` (extra detail: ``mutex``, ``state``,
    ``blockers``). ``cancel_event`` raises :class:`QueueCancelled`.

    ``open_name`` is REQUIRED: the exact string passed to OpenProject; both LCM
    names (``_Mutex``, ``_CommitLogMetadata``) are built from it, no lookup.
    Returns ``{waited_seconds, cleared, warnings, reason}``; ``reason`` is None
    when the first pass found everything free (not a wait).
    """
    return _wait_lcm_mutexes_blocking(
        project, fwdata_path, max_wait, on_wait, cancel_event, poll_interval,
        open_name, machine_mutex, mutex_checker or check_mutexes,
        {"section_check": section_check, "lock_holder_state": lock_holder_state},
    )


async def wait_for_lcm_mutexes(
    project: str,
    *,
    fwdata_path: Optional[Any] = None,
    max_wait: Optional[float] = None,
    on_wait: Optional[Callable[[Dict[str, Any]], Any]] = None,
    poll_interval: float = LCM_POLL_INTERVAL,
    open_name: str,
    machine_mutex: str = MACHINE_WS_MUTEX,
    mutex_checker: Optional[Callable[..., List[Dict[str, Any]]]] = None,
    section_check: Optional[Callable[[str], Optional[bool]]] = None,
    lock_holder_state: Optional[Callable[[str], str]] = None,
) -> Dict[str, Any]:
    """Async :func:`wait_for_lcm_mutexes_sync`; cancelling the task stops the poll."""
    return await _run_blocking_async(
        lambda cb, ev: _wait_lcm_mutexes_blocking(
            project, fwdata_path, max_wait, cb, ev, poll_interval, open_name,
            machine_mutex, mutex_checker or check_mutexes,
            {"section_check": section_check, "lock_holder_state": lock_holder_state},
        ),
        on_wait,
    )
