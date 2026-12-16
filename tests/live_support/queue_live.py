# -*- coding: utf-8 -*-
"""Helpers for tests/test_project_queue_live.py (#499, T017). Not a test module."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

from make_disposable import (  # noqa: E402
    delete_disposable, make_disposable, projects_dir)
from shared_mode import make_shared  # noqa: E402

SENA = "Sena 3"
BOUND = 900


def src_dir() -> Path:
    return Path(os.environ.get("DP_SRC") or os.environ.get("PAQ_SRC") or REPO / "src").resolve()


def child_env(queue_dir, src=None, **extra):
    """Environment for a child: REAL mutex check (the variable is removed)."""
    env = dict(os.environ)
    env.pop("FLEXTOOLSMCP_LCM_MUTEX_CHECK", None)
    env["PYTHONPATH"] = str(src or src_dir())
    env["FLEXTOOLSMCP_QUEUE_DIR"] = str(queue_dir)
    env["FLEXTOOLSMCP_NO_UPDATE_CHECK"] = "1"
    env["PYTHONUTF8"] = "1"
    env.setdefault("FLEXTOOLSMCP_LOG_DIR", tempfile.mkdtemp(prefix="paq_live_logs_"))
    env.update({k: str(v) for k, v in extra.items()})
    return env


def new_copy(shared: bool, tag: str) -> str:
    lock = projects_dir() / SENA / (SENA + ".fwdata.lock")
    if lock.exists():
        raise RuntimeError("Sena 3 is held by another process; not copying")
    name = "CP4-Scratch-Q%s-%s" % (tag, uuid.uuid4().hex[:5])
    cp = make_disposable(SENA, name=name)
    if shared:
        make_shared(cp.name)
    return cp.name


def drop_copy(name: str) -> None:
    for _ in range(15):
        try:
            delete_disposable(name)
            return
        except Exception:  # noqa: BLE001
            time.sleep(1)


def fwdata_text(name: str) -> str:
    p = projects_dir() / name / (name + ".fwdata")
    return p.read_text(encoding="utf-8", errors="replace")


def has_marker(name: str, marker: str) -> bool:
    return marker in fwdata_text(name)


def wait_marker(name: str, marker: str, timeout: float = 40.0) -> float | None:
    """Seconds until `marker` is in .fwdata, or None."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if has_marker(name, marker):
            return time.monotonic() - t0
        time.sleep(0.5)
    return None


# ---- script text for run_module -------------------------------------------

PRELUDE = '''
import os, time
_LOG = {log!r}
_NAME = {name!r}
def _st(what, extra=""):
    with open(_LOG, "a") as _f:
        _f.write("%s %s %.6f pid=%d ppid=%d %s\\n" % (_NAME, what, time.time(), os.getpid(), os.getppid(), extra))
_mk = os.environ.get("FLEXTOOLSMCP_OPENED_MARKER")
_state = ""
_mt = 0.0
if _mk and os.path.exists(_mk):
    _state = open(_mk).read()
    _mt = os.path.getmtime(_mk)
_st("script_start", "marker=%s marker_mtime=%.6f" % (_state or "none", _mt))
'''


def script(name, log, body="", sleep=0.0, marker=None, write=False, tail=""):
    s = PRELUDE.format(log=str(log), name=name)
    if sleep:
        s += "time.sleep(%r)\n" % sleep
    if marker and write:
        s += "if modifyAllowed:\n    project.LexEntry.Create(%r)\n    _st('edit_made', %r)\n" % (marker, marker)
        s += "else:\n    report.Error('modifyAllowed is False')\n"
    s += body + "\n" + tail + "\n_st('script_end')\nreport.Info('done ' + _NAME)\n"
    return s


class Server:
    """One child "server process" running handle_run_module / grammar health."""

    def __init__(self, work: Path, name: str, queue_dir, args: dict, tool=None, src=None):
        self.name, self.work = name, Path(work)
        self.log = self.work / "stamps.log"
        self.out = self.work / (name + ".result.json")
        spec = {"name": name, "args": args, "log": str(self.log), "out": str(self.out)}
        if tool:
            spec["tool"] = tool
        sp = self.work / (name + ".spec.json")
        sp.write_text(json.dumps(spec), encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, str(HERE / "queue_server.py"), str(sp)],
            env=child_env(queue_dir, src), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace")
        self.launcher_pid = self.proc.pid

    def finish(self, timeout=BOUND) -> dict:
        out, _ = self.proc.communicate(timeout=timeout)
        self.console = out
        if not self.out.exists():
            raise AssertionError("no result from %s (rc=%s): %s" % (self.name, self.proc.returncode, out[-3000:]))
        return json.loads(self.out.read_text(encoding="utf-8"))

    def kill_quietly(self):
        if self.proc.poll() is None:
            self.proc.kill()


def stamps(work: Path) -> dict:
    """{(name, what): (epoch, rest)} - last occurrence wins."""
    seen = {}
    p = Path(work) / "stamps.log"
    if not p.exists():
        return seen
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"(\S+) (\S+) ([0-9.]+) (.*)$", line)
        if m:
            seen[(m.group(1), m.group(2))] = (float(m.group(3)), m.group(4))
    return seen


def wait_stamp(work: Path, name: str, what: str, timeout=BOUND) -> float:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = stamps(work).get((name, what))
        if v:
            return v[0]
        time.sleep(0.2)
    raise AssertionError("no stamp %s %s" % (name, what))


def timeline(work: Path) -> str:
    p = Path(work) / "stamps.log"
    rows = []
    if p.exists():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"(\S+) (\S+) ([0-9.]+) (.*)$", line)
            if m:
                rows.append((float(m.group(3)), m.group(1), m.group(2), m.group(4)))
    if not rows:
        return ""
    rows.sort()
    t0 = rows[0][0]
    return "\n".join("  +%7.2fs %-3s %-14s %s" % (t - t0, n, w, r[:90]) for t, n, w, r in rows)


def procs() -> list[dict]:
    cmd = ("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,"
           "CommandLine | ConvertTo-Json -Compress")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                         capture_output=True, text=True, timeout=60).stdout
    data = json.loads(out)
    return data if isinstance(data, list) else [data]


def descendants(root_pid: int) -> list[dict]:
    allp = procs()
    kids, frontier, found = {}, [root_pid], []
    for p in allp:
        kids.setdefault(p["ParentProcessId"], []).append(p)
    while frontier:
        for c in kids.get(frontier.pop(), []):
            found.append(c)
            frontier.append(c["ProcessId"])
    return found


def pid_alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out


def kill_pids(pids, mine) -> list[int]:
    """Kill only pids in `mine` (the set of pids this test started)."""
    done = []
    for p in pids:
        assert p in mine, "refusing to kill pid %d that this test did not start" % p
        subprocess.run(["taskkill", "/PID", str(p), "/F"], capture_output=True)
        done.append(p)
    return done


def read_project_headwords(name: str, prefix: str) -> list[str]:
    """Fresh open in its own process (read-only): headwords starting with prefix."""
    from lcm_writer import run_lcm
    r = run_lcm(name, ("out['hw'] = [project.LexEntry.GetHeadword(e) for e in project.LexEntry.GetAll()"
                       " if (project.LexEntry.GetHeadword(e) or '').startswith(%r)]" % prefix))
    assert "error" not in r, r
    return r["hw"]
