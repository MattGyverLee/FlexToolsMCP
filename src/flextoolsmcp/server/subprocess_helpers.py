#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Async subprocess execution helpers.

Provides non-blocking subprocess execution using asyncio instead of subprocess.run()
which blocks the event loop.
"""

import asyncio
import contextlib
import contextvars
import dataclasses
import logging
import os
import subprocess
import sys
from typing import Optional, Dict, Any

_log = logging.getLogger(__name__)

#: Stream buffer ceiling for `spawn_module_async`'s child, in bytes. See
#: the docstring on `spawn_module_async` for why this exists and why it is
#: a ceiling raise rather than a solution: it must comfortably clear a
#: parse worker's `trace_xml` line, which `contracts/tools.md` documents
#: as running to "tens or hundreds of kilobytes" in the normal case, and
#: which broke the worker channel outright at asyncio's 64 KiB default
#: (cycle 5 verification, live on Claude-Swahili's `mtu`).
_STREAM_LIMIT_BYTES = 64 * 1024 * 1024


#: Environment variable naming the "opened" marker file a read runner writes
#: once its project is open (project-access-queue D3). Its content is one word:
#: ``detached`` (the runner no longer holds the project; the server may give
#: up the turn) or anything else (keep the turn until the runner exits).
ENV_OPENED_MARKER = "FLEXTOOLSMCP_OPENED_MARKER"

#: How often the marker file is read while a read runner is running (seconds).
MARKER_POLL_SECONDS = 0.1


@dataclasses.dataclass
class LaunchOptions:
    """Per-launch queue options for :func:`run_script_async` (T010).

    Passed in a ContextVar, never as an argument: about 30 test fakes copy
    ``run_script_async``'s signature. ``turn`` is an object with
    ``inherit_for_spawn()``, ``note_runner_pid(pid)`` and ``release()`` (a
    :class:`flextoolsmcp.server.project_turn.ProjectTurn`).

    * ``inherit_turn`` True (a write run): the child inherits the turn handle,
      so the turn outlives a dead server for as long as the child runs. The
      server's copy is released when the run returns.
    * ``inherit_turn`` False (a read run): not inherited. ``marker_path`` is
      watched; ``detached`` releases the turn early, otherwise it is released
      when the child exits.
    """

    turn: Any = None
    inherit_turn: bool = False
    marker_path: Optional[str] = None
    poll_seconds: float = MARKER_POLL_SECONDS


_LAUNCH_OPTIONS: "contextvars.ContextVar[Optional[LaunchOptions]]" = contextvars.ContextVar(
    "flextoolsmcp_launch_options", default=None
)


def set_launch_options(options: Optional[LaunchOptions]) -> "contextvars.Token":
    """Install ``options`` for the next :func:`run_script_async`; returns the token."""
    return _LAUNCH_OPTIONS.set(options)


def reset_launch_options(token: "contextvars.Token") -> None:
    """Undo the matching :func:`set_launch_options` (call it in a ``finally``)."""
    _LAUNCH_OPTIONS.reset(token)


def _read_marker(path: str) -> str:
    """The marker's content, or '' while it is missing, empty or unreadable."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except (OSError, ValueError):
        return ""


async def _watch_opened_marker(path: str, turn: Any, poll_seconds: float) -> None:
    """Release ``turn`` once the marker says ``detached``. Never raises."""
    try:
        while True:
            await asyncio.sleep(poll_seconds)
            if _read_marker(path) == "detached":
                turn.release()
                return
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - the turn is released on exit anyway
        _log.warning("opened-marker watcher stopped: %s", exc)


def utf8_child_env(base: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Child-process environment with UTF-8 forced on.

    Issue #320: the ``run_module`` runner executes user scripts in a child
    process with ``env=None`` (plain inheritance). On a Windows console the
    inherited locale is cp1252, so a script that writes non-ASCII text with a
    plain ``open(path, "w")`` -- e.g. U+02BC MODIFIER LETTER APOSTROPHE,
    common in minority-language orthographies -- dies with
    ``UnicodeEncodeError: 'charmap' codec can't encode character``.

    ``PYTHONUTF8=1`` puts the child in UTF-8 mode (``open()`` defaults to
    UTF-8, stdio is UTF-8); ``PYTHONIOENCODING=utf-8`` covers stdio that is
    configured before UTF-8 mode takes effect. This mirrors the
    ``PYTHONIOENCODING`` the server already sets for its other child
    processes (refresh.py, project_discovery.py, server.py, the parse
    worker), and adds the UTF-8-mode flag those do not set.

    Built on top of ``os.environ`` (or ``base``) so nothing else is dropped.
    """
    env = dict(base if base is not None else os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def child_process_env(base: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Default child environment for MCP-spawned Python subprocesses.

    Combines :func:`utf8_child_env` (issue #320) with propagation of this
    process's ``sys.path`` directories onto ``PYTHONPATH``. The server often
    adds ``src/`` to ``sys.path`` when run from a checkout
    (``server.py`` does this for script mode) without mirroring that into
    ``os.environ``, so a plain ``sys.executable child.py`` spawn would not
    otherwise see ``flextoolsmcp`` unless the package is installed. Parse
    workers already needed this; ``run_script_async`` and grammar-scan
    children did not get it until this helper (see
    ``parse/worker_client._child_env``).    """
    env = utf8_child_env(base)
    entries = [p for p in sys.path if p and os.path.isdir(p)]
    existing = env.get("PYTHONPATH", "")
    if existing:
        entries = existing.split(os.pathsep) + entries
    seen: set = set()
    ordered = [e for e in entries if not (e in seen or seen.add(e))]
    env["PYTHONPATH"] = os.pathsep.join(ordered)
    return env


def _kill_process_tree(pid: int) -> None:
    """Kill a process and all of its descendants.

    Issue #57 (B): process.kill() on Windows terminates only the immediate
    child process.  When the script spawns grandchildren (e.g. pythonnet /
    FLExInit holding the .fwdata lock), those grandchildren become orphans and
    keep the project locked indefinitely.

    Strategy chosen: ``taskkill /T /F /PID`` on Windows (no extra deps);
    ``os.killpg`` on POSIX (process group).  psutil is NOT added as a runtime
    dep because neither requirements.txt nor pyproject.toml lists it.

    The function is best-effort: errors are logged at WARNING level but never
    re-raised so that callers always get a clean timeout response.
    """
    if sys.platform == "win32":
        try:
            # /T = terminate whole tree, /F = force, /PID = by process ID.
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(pid)],
                capture_output=True,
                timeout=10,
            )
        except Exception as exc:  # noqa: BLE001
            _log.warning("taskkill failed for PID %d: %s", pid, exc)
    else:
        # POSIX: create_subprocess_exec gives us an OS-level child; try to
        # kill the entire process group so grandchildren also receive SIGKILL.
        try:
            os.killpg(os.getpgid(pid), 9)  # 9 = SIGKILL
        except ProcessLookupError:
            pass  # already gone -- fine
        except Exception as exc:  # noqa: BLE001
            _log.warning("killpg failed for PID %d: %s", pid, exc)


async def run_script_async(
    script_path: str,
    timeout_seconds: int = 120,
    env: Optional[Dict[str, str]] = None
) -> Dict[str, Any]:
    """
    Run a Python script asynchronously without blocking the event loop.

    Queue options (project-access-queue T010) arrive in a ContextVar, see
    :class:`LaunchOptions`: hand the turn to the child (write), report the
    child's pid into the holder record, watch the "opened" marker (read). The
    server's copy of the turn is always released when this returns, however it
    returns; callers still release in their own ``finally`` (idempotent).
    ``timeout_seconds`` starts at launch.

    Args:
        script_path: Full path to the Python script to run
        timeout_seconds: Maximum execution time before terminating
        env: Optional environment variables dict. When None, the child
            inherits ``os.environ`` with UTF-8 forced on via
            :func:`utf8_child_env` (issue #320) so non-ASCII writes cannot
            fail with a cp1252 ``UnicodeEncodeError`` on Windows. An
            explicitly passed env is used verbatim.

    Returns:
        Dict with keys:
        - returncode: Process exit code
        - stdout: Standard output
        - stderr: Standard error
        - timeout: Whether execution was terminated by timeout

    Raises:
        OSError: If script cannot be executed
    """
    opts = _LAUNCH_OPTIONS.get()
    try:
        return await _run_script_impl(script_path, timeout_seconds, env, opts)
    finally:
        if opts is not None and opts.turn is not None:
            try:
                opts.turn.release()
            except Exception:  # noqa: BLE001 - never mask the run's outcome
                pass


async def _run_script_impl(
    script_path: str,
    timeout_seconds: int,
    env: Optional[Dict[str, str]],
    opts: Optional[LaunchOptions],
) -> Dict[str, Any]:
    # On POSIX we set start_new_session so the child gets its own process
    # group; that lets _kill_process_tree(pid) reach all grandchildren via
    # os.killpg.  On Windows the kwarg is not accepted, so we omit it.
    extra_kwargs: Dict[str, Any] = {}
    if sys.platform != "win32":
        extra_kwargs["start_new_session"] = True

    if env is None:
        # Issues #320 + source-checkout import path: UTF-8 mode plus the
        # parent's effective import path (see child_process_env).
        env = child_process_env()

    if opts is not None and opts.marker_path:
        env = dict(env)  # never mutate the caller's dict
        env[ENV_OPENED_MARKER] = opts.marker_path

    try:
        spawn_scope: Any = contextlib.nullcontext({})
        if opts is not None and opts.turn is not None and opts.inherit_turn:
            # Inheritable only for the spawn itself; close_fds stays True.
            spawn_scope = opts.turn.inherit_for_spawn()
        with spawn_scope as spawn_kwargs:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                script_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
                env=env,
                **(spawn_kwargs or {}),
                **extra_kwargs,
            )

        watcher: Optional["asyncio.Task[None]"] = None
        if opts is not None and opts.turn is not None:
            try:
                opts.turn.note_runner_pid(process.pid)
            except Exception:  # noqa: BLE001 - advisory
                pass
            if opts.marker_path and not opts.inherit_turn:
                watcher = asyncio.ensure_future(
                    _watch_opened_marker(opts.marker_path, opts.turn, opts.poll_seconds)
                )

        try:
            stdout_data, stderr_data = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout_seconds
            )
            return {
                "returncode": process.returncode,
                "stdout": stdout_data.decode("utf-8", errors="replace"),
                "stderr": stderr_data.decode("utf-8", errors="replace"),
                "timeout": False,
            }
        except asyncio.TimeoutError:
            # Kill the entire process tree (not just the direct child) so that
            # grandchildren spawned by pythonnet / FLExInit cannot hold the
            # .fwdata lock open after we return.  See issue #57 (B).
            pid = process.pid
            _kill_process_tree(pid)
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except Exception:
                pass
            return {
                "returncode": -1,
                "stdout": "",
                "stderr": f"Process terminated after {timeout_seconds} seconds",
                "timeout": True,
            }
        except asyncio.CancelledError:
            # Issue #315: CancelledError is a BaseException, so neither
            # handler above sees it. When the MCP client cancels the tool
            # call, the child would otherwise keep running with the LCM
            # project open -- untracked, and on a non-shared project still
            # holding the .fwdata.lock -- so later writes are refused as a
            # foreign `held_by_other`. Kill the tree and re-raise so the
            # cancellation is never masked -- guarded, because an exception
            # from the kill would replace the CancelledError and be turned
            # into a result dict by the `except Exception` below. Mirrors
            # sandbox/cache.py's one-shot helper.
            try:
                _kill_process_tree(process.pid)
            except Exception as exc:  # noqa: BLE001
                _log.warning("tree kill on cancel failed for PID %s: %s", process.pid, exc)
            raise
        finally:
            if watcher is not None:
                watcher.cancel()

    except Exception as e:
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": str(e),
            "timeout": False,
        }


async def spawn_module_async(
    module_import_path: str,
    args: Optional[list] = None,
    env: Optional[Dict[str, str]] = None,
) -> asyncio.subprocess.Process:
    """Launch a **long-lived** child module with pipes held open.

    The long-lived sibling of ``run_script_async``, and deliberately in this
    module rather than in the caller's: it is the same execution mechanism
    (plain CPython via ``sys.executable``, same POSIX ``start_new_session``
    so ``_kill_process_tree`` can reach grandchildren), differing only in
    that the caller keeps talking to the child instead of awaiting one
    result.  Putting it here is what keeps ``_kill_process_tree`` the single
    teardown path for every process this server starts (issue #57); a caller
    rolling its own ``create_subprocess_exec`` would be a second execution
    mechanism with its own, weaker, cleanup story.

    The module is addressed by **dotted import path** (``python -m <path>``),
    the same way ``run_scan_module`` addresses its scan modules.

    Unlike ``run_script_async`` this does NOT wait, time out, or read the
    child's output: lifetime and protocol belong to the caller, which for the
    parse worker is ``server/parse/worker_client.py``.  That caller is
    responsible for calling ``_kill_process_tree(proc.pid)`` on teardown --
    a long-lived pythonnet child holding a ``.fwdata`` lock is exactly the
    known failure issue #57 exists for, and a graceful shutdown request is
    not a substitute for it.

    THE ``limit=`` KWARG IS A CEILING RAISE, NOT A FIX. Without it,
    ``create_subprocess_exec`` gives the child's stdout ``StreamReader``
    asyncio's default 64 KiB buffer. ``worker_client._read_message`` reads
    that stream with ``readline()`` (one JSON object per line), and a parse
    worker's response line carries `trace_xml` inline -- a `TraceWordXml`
    trace that `contracts/tools.md` documents as running to "tens or
    hundreds of kilobytes" in the *normal* case. Any such line past 64 KiB
    makes `readline()` raise `asyncio.LimitOverrunError` ("Separator is not
    found, and chunk exceed the limit"), which `_read_loop` cannot recover
    from -- it kills the whole worker channel, failing every request still
    pending on it, not just the one whose trace was too big. Reproduced
    live on `Claude-Swahili`'s `mtu` (3 analyses, `level='explain'`); see
    `specs/_archive/parser-check-cp2b/reviews/cycle5-verification.md`.

    64 MiB gives three orders of magnitude of headroom over the documented
    "hundreds of kilobytes" case -- enough that a legitimately huge trace
    (a highly ambiguous wordform against a large grammar) still gets
    through, while still bounding the memory a single line can claim. It is
    NOT the real fix: the payload still crosses this pipe in full and is
    still held in memory on both ends while it does. The real fix is for
    the worker to write the trace to the run record itself and send only a
    path -- exactly what the server already does on the *other* side of
    this same trace today, in `runner.py:411-418`, just one hop too late.
    An issue is being drafted for that; this raise buys headroom until it
    lands.

    Args:
        module_import_path: dotted path, e.g.
            "flextoolsmcp.server.parse.worker_main".
        args: additional argv passed after the module path.
        env: optional environment for the child. When omitted, uses
            :func:`child_process_env` (UTF-8 mode + ``PYTHONPATH`` from
            ``sys.path``).

    Returns:
        The running ``asyncio.subprocess.Process``, with stdin/stdout/stderr
        all piped.

    Raises:
        OSError: if the child cannot be spawned.
    """
    extra_kwargs: Dict[str, Any] = {}
    if sys.platform != "win32":
        extra_kwargs["start_new_session"] = True

    if env is None:
        env = child_process_env()

    return await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        module_import_path,
        *(args or []),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        limit=_STREAM_LIMIT_BYTES,
        **extra_kwargs,
    )
