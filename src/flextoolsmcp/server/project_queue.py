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
    If the queue itself fails, or ``FLEXTOOLSMCP_PROJECT_QUEUE=off``, the
    returned handle has ``held=False`` and ``degraded=True`` (with
    ``warning``): the caller proceeds without the queue.
``TurnHandle``: ``release()`` (idempotent), ``write_holder()``,
    ``inheritable_handle()``, ``spawn_kwargs()``, ``others_waiting()``.
``queue_status(project)``: read-only ``{held, holder, waiting, ...}``.
``others_waiting(project)``.
``check_mutexes(names, allow_clear=False)``: zero-wait named-mutex check.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import os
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

_TURN_FILE = "turn.lock"
_HOLDER_FILE = "holder.json"
_TICKET_SUFFIX = ".ticket"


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


class _QueueFailure(Exception):
    """Internal: the queue machinery failed; the caller falls through."""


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


def project_key(project: str, fwdata_path: Optional[Any] = None) -> str:
    """Stable key: hash of the normalised .fwdata path, else of the folded name."""
    if fwdata_path is None:
        try:
            from .project_discovery import get_project_fwdata_path
            fwdata_path = get_project_fwdata_path(project)
        except Exception:
            fwdata_path = None
    if fwdata_path:
        basis = "path:" + os.path.normcase(os.path.abspath(str(fwdata_path)))
    else:
        basis = "name:" + str(project).casefold()
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:20]


def project_queue_dir(project: str, fwdata_path: Optional[Any] = None) -> Path:
    return queue_root() / project_key(project, fwdata_path)


def _frozen_head_seconds() -> float:
    raw = os.environ.get(ENV_FROZEN_HEAD)
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return FROZEN_HEAD_SECONDS


# ---------------------------------------------------------------------------
# Native layer
# ---------------------------------------------------------------------------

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
            name = "{:020d}-{}-{}{}".format(
                time.time_ns(), os.getpid(), secrets.token_hex(3), _TICKET_SUFFIX
            )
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
        name = "{:020d}-{}-{}{}".format(
            time.time_ns(), os.getpid(), secrets.token_hex(3), _TICKET_SUFFIX
        )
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


def _write_holder_atomic(qdir: Path, record: Dict[str, Any]) -> bool:
    tmp = qdir / "{}.{}.tmp".format(_HOLDER_FILE, secrets.token_hex(4))
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        for attempt in range(10):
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
        self._lock = threading.Lock()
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
        record.update(extra)
        return _write_holder_atomic(self.queue_dir, record)

    def update_holder(self, **fields: Any) -> bool:
        """Merge fields (e.g. ``runner_pid``) into this handle's record."""
        if self._released or self.queue_dir is None:
            return False
        current = _read_holder(self.queue_dir)
        if not current or current.get("token") != self.token:
            return False
        current.update(fields)
        return _write_holder_atomic(self.queue_dir, current)

    def inheritable_handle(self) -> Optional[int]:
        """Mark the turn handle inheritable and return it (None if not held).

        Windows: pass it to a child via ``spawn_kwargs()``. POSIX: the fd, to be
        passed in ``pass_fds``.
        """
        with self._lock:
            if self._released or self._native is None:
                return None
            if _IS_WIN:
                os.set_handle_inheritable(self._native, True)
            else:
                os.set_inheritable(self._native, True)
            return self._native

    def spawn_kwargs(self) -> Dict[str, Any]:
        """Keyword arguments for ``subprocess.Popen`` / ``asyncio.create_subprocess_exec``.

        Only the listed child inherits the turn. Empty when nothing is held.
        """
        h = self.inheritable_handle()
        if h is None:
            return {}
        if _IS_WIN:
            import subprocess
            si = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [h]})
            return {"startupinfo": si}
        return {"pass_fds": (h,), "close_fds": True}

    def end_inheritance(self) -> None:
        """Make the handle non-inheritable again (call after the spawn returns)."""
        with self._lock:
            if self._released or self._native is None:
                return
            try:
                if _IS_WIN:
                    os.set_handle_inheritable(self._native, False)
                else:
                    os.set_inheritable(self._native, False)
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
    try:
        qdir = project_queue_dir(project, fwdata_path)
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
    free_since: Optional[float] = None
    busy_streak = 0
    announced = False
    had_to_wait = False  # any pass that did not get the turn
    last_progress = 0.0
    frozen = _frozen_head_seconds()
    turn_native = None
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise QueueCancelled()
            now = time.monotonic()
            tickets = _native_list_tickets(qdir)
            ahead = tickets.index(name) if name in tickets else 0
            if ahead0 is None:
                ahead0 = ahead
            is_head = ahead == 0
            busy = False
            # Frozen-head rule: only the NEXT ticket (ahead == 1) may skip a head
            # that has left a free turn untaken for `frozen` seconds.
            if is_head or (
                ahead == 1 and free_since is not None and now - free_since >= frozen
            ):
                turn_native = _native_open_turn(turn_path)
                busy = turn_native is None
            else:
                probe = _native_open_turn(turn_path)
                if probe is None:
                    busy = True
                    # Other waiters probe momentarily too, so one busy reading
                    # may be a collision. Only a sustained busy turn (a real
                    # holder) restarts the frozen-head clock.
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

            had_to_wait = True
            waited = now - start
            holder = _read_holder(qdir) if busy else None
            if max_wait is not None and waited >= max_wait:
                raise QueueTimeout({
                    "reason": REASON_PROJECT_TURN,
                    "holder": holder,
                    "waited_seconds": round(waited, 3),
                    "ahead": ahead,
                    "max_wait_seconds": max_wait,
                })
            if on_wait is not None and (
                not announced or now - last_progress >= PROGRESS_INTERVAL
            ):
                _safe_callback(on_wait, {
                    "event": "queued" if not announced else "waiting",
                    "waited_seconds": round(waited, 3),
                    "ahead": ahead,
                    "holder": holder,
                })
                announced = True
                last_progress = now
            if cancel_event is not None:
                cancel_event.wait(POLL_INTERVAL)
            else:
                time.sleep(POLL_INTERVAL)

        # Turn taken. Clear the previous holder's record before dropping the ticket.
        try:
            os.unlink(qdir / _HOLDER_FILE)
        except OSError:
            pass
        waited_total = time.monotonic() - start
        handle = TurnHandle(
            project, qdir, turn_native,
            waited_seconds=waited_total if (had_to_wait or ahead0) else 0.0,
            ahead_at_start=ahead0 or 0,
        )
        turn_native = None
        return handle
    except (QueueTimeout, QueueCancelled):
        raise
    except Exception as exc:
        return _bypass(
            project, "unavailable",
            "project queue failed ({}: {}); continuing without it".format(
                type(exc).__name__, exc
            ),
        )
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
    loop = asyncio.get_running_loop()
    cancel_event = threading.Event()
    fut: "asyncio.Future[TurnHandle]" = loop.create_future()
    finished = threading.Event()

    def _deliver(callback: Callable[..., None], *args: Any) -> None:
        try:
            loop.call_soon_threadsafe(callback, *args)
        except RuntimeError:  # loop closed
            pass

    def _cb(info: Dict[str, Any]) -> None:
        if on_wait is None:
            return
        if inspect.iscoroutinefunction(on_wait):
            try:
                asyncio.run_coroutine_threadsafe(on_wait(info), loop)
            except RuntimeError:
                pass
        else:
            _deliver(lambda: _safe_callback(on_wait, info))

    def _set_result(handle: TurnHandle) -> None:
        if fut.done():  # cancelled while the thread was finishing
            handle.release()
        else:
            fut.set_result(handle)

    def _set_exception(exc: BaseException) -> None:
        if not fut.done():
            fut.set_exception(exc)

    def _run() -> None:
        try:
            handle = _acquire_blocking(
                project, fwdata_path, max_wait, _cb if on_wait else None, cancel_event
            )
        except QueueCancelled:
            finished.set()
            return
        except BaseException as exc:  # noqa: BLE001 - forwarded to the awaiter
            finished.set()
            _deliver(_set_exception, exc)
            return
        finished.set()
        _deliver(_set_result, handle)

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


# ---------------------------------------------------------------------------
# Status (read-only)
# ---------------------------------------------------------------------------

def queue_status(project: str, *, fwdata_path: Optional[Any] = None) -> Dict[str, Any]:
    """Read-only view: ``{enabled, held, holder, waiting, queue_dir, error}``.

    Creates nothing. "Held" is a momentary open-and-close probe of
    ``turn.lock``; the holder record is returned only while held.
    """
    out: Dict[str, Any] = {
        "enabled": queue_enabled(), "held": False, "holder": None,
        "waiting": 0, "queue_dir": None, "error": None,
    }
    try:
        qdir = project_queue_dir(project, fwdata_path)
        out["queue_dir"] = str(qdir)
        if not qdir.is_dir():
            return out
        probe = _native_open_turn(qdir / _TURN_FILE, create=False)
        if probe is not None:
            _native_close(probe)
        elif (qdir / _TURN_FILE).exists():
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
