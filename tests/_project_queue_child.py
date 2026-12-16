"""Child-process helper for tests/test_project_queue.py (not a test module).

Usage: python _project_queue_child.py <command> <args...>
Every command writes progress into files named on the command line so the
parent never depends on pipes. A child that holds something exits when its
stdin reaches EOF (the parent closes it) or when it is killed.
"""

import asyncio
import ctypes
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

# Load project_queue by file path: importing the flextoolsmcp.server package
# pulls in the whole server (tens of seconds on a slow machine) and the queue
# needs none of it. Made-up project names key by name either way.
import importlib.util

_spec = importlib.util.spec_from_file_location(
    "project_queue_under_test",
    str(Path(__file__).resolve().parent.parent
        / "src" / "flextoolsmcp" / "server" / "project_queue.py"),
)
pq = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = pq
_spec.loader.exec_module(pq)


def _note(path, text):
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text + "\n")


def _wait_stdin_eof():
    try:
        sys.stdin.read()
    except Exception:
        pass


def cmd_hold(project, out):
    """Take the turn, say so, hold until stdin EOF."""
    h = pq.acquire_turn_sync(project, max_wait=None)
    h.write_holder("run_module", op_id="hold-{}".format(os.getpid()))
    _note(out, "acquired {} {:.6f}".format(os.getpid(), time.time()))
    _wait_stdin_eof()
    h.release()


def cmd_wait(project, out, label):
    """Queue, record the acquisition order, hold until stdin EOF."""
    h = pq.acquire_turn_sync(project, max_wait=None)
    _note(out, "acquired {} {:.6f}".format(label, time.time()))
    _wait_stdin_eof()
    h.release()


def cmd_slice(project, out, label, seconds):
    """Take the turn, record start/end, release. For the serialisation test."""
    h = pq.acquire_turn_sync(project, max_wait=None)
    _note(out, "start {} {:.6f}".format(label, time.time()))
    time.sleep(float(seconds))
    _note(out, "end {} {:.6f}".format(label, time.time()))
    h.release()


def cmd_ticket_only(project, out):
    """Create a ticket and never try for the turn (a frozen process)."""
    qdir = pq.project_queue_dir(project)
    qdir.mkdir(parents=True, exist_ok=True)
    name, handle = pq._native_make_ticket(qdir)
    _note(out, "ticket {}".format(name))
    _wait_stdin_eof()
    pq._native_drop_ticket(qdir, name, handle)


def cmd_server(project, out):
    """A 'server': take the turn, spawn an inheriting runner and an unrelated
    process, note their pids, then wait for stdin EOF (the parent kills us)."""
    async def run():
        h = await pq.acquire_turn(project, max_wait=None)
        sleeper = [sys.executable, "-c", "import time; time.sleep(600)"]
        with h.inherit_for_spawn() as kw:
            runner = await asyncio.create_subprocess_exec(*sleeper, **kw)
        unrelated = await asyncio.create_subprocess_exec(*sleeper)
        h.write_holder("run_module", op_id="srv", runner_pid=runner.pid)
        _note(out, "runner {}".format(runner.pid))
        _note(out, "unrelated {}".format(unrelated.pid))
        _note(out, "ready {}".format(os.getpid()))
        await asyncio.get_running_loop().run_in_executor(None, _wait_stdin_eof)

    asyncio.run(run())


def cmd_mutex_owner(name, out, abandon):
    """Create a named mutex; keep a second handle open so it outlives its
    owner thread. With abandon=1 the owner thread exits while owning it."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateMutexW.restype = wintypes.HANDLE
    k.ReleaseMutex.argtypes = [wintypes.HANDLE]
    keep = {}

    def owner():
        keep["h"] = k.CreateMutexW(None, True, name)
        if abandon != "1":
            k.ReleaseMutex(keep["h"])

    if abandon == "busy":
        # Own it on the MAIN thread for the whole life of the process.
        keep["h"] = k.CreateMutexW(None, True, name)
        _note(out, "ready")
        _wait_stdin_eof()
        return
    import threading
    t = threading.Thread(target=owner)
    t.start()
    t.join()
    _note(out, "ready")
    _wait_stdin_eof()


if __name__ == "__main__":
    command, rest = sys.argv[1], sys.argv[2:]
    globals()["cmd_" + command.replace("-", "_")](*rest)
