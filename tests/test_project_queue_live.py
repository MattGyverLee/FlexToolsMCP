# -*- coding: utf-8 -*-
"""
T017 (project-access-queue, #499): run_module queueing on REAL FieldWorks data.

Two (or more) "server" processes (tests/live_support/queue_server.py) call the real
handle_run_module against disposable copies of Sena 3, sharing ON and OFF. They share ONE
temporary FLEXTOOLSMCP_QUEUE_DIR, never the real one. The REAL LCM mutex check is on: the
FLEXTOOLSMCP_LCM_MUTEX_CHECK=off that conftest sets is removed in this process and never
passed to a child (every child logs `mutex_check_env=None` on its start line, asserted
after each test).

    set FLEXLIBS_REQUIRE_LIVE=1
    set PAQ_LIVE_REPS=3            (repetitions; default 1)
    python -m pytest tests/test_project_queue_live.py -m requires_flex -q -s

Every test stamps its steps (start, index_loaded, queued, script_start = project open and
detached/attached, script_end, returned) and prints the timeline.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.requires_flex

_SUPPORT = str(Path(__file__).resolve().parent / "live_support")
if _SUPPORT not in sys.path:
    sys.path.insert(0, _SUPPORT)

REPS = range(int(os.environ.get("PAQ_LIVE_REPS", "1")))
MODES = ["on", "off"]
EVIDENCE = Path(os.environ.get("PAQ_LIVE_EVIDENCE", "C:/tmp/paq-live-evidence"))


def _need_live(reason):
    if os.environ.get("FLEXLIBS_REQUIRE_LIVE") == "1":
        pytest.fail("live prerequisite missing (FLEXLIBS_REQUIRE_LIVE=1): " + reason)
    pytest.skip(reason)


try:
    import queue_live as ql
except Exception as exc:  # noqa: BLE001
    ql = None
    _IMPORT_ERR = str(exc)


@pytest.fixture(autouse=True)
def _real_mutex_check(monkeypatch):
    if ql is None:
        _need_live("live support unavailable: " + _IMPORT_ERR)
    monkeypatch.delenv("FLEXTOOLSMCP_LCM_MUTEX_CHECK", raising=False)
    assert "FLEXTOOLSMCP_LCM_MUTEX_CHECK" not in os.environ
    yield


@pytest.fixture(scope="module")
def copies():
    made = {}

    def get(mode, fresh=False):
        if fresh:
            n = ql.new_copy(mode == "on", mode.upper() + "F")
            made.setdefault("_fresh", []).append(n)
            return n
        if mode not in made:
            made[mode] = ql.new_copy(mode == "on", mode.upper())
        return made[mode]

    yield get
    for v in made.values():
        for n in (v if isinstance(v, list) else [v]):
            ql.drop_copy(n)


@pytest.fixture
def env(tmp_path, request):
    work = tmp_path / "work"
    work.mkdir()
    qdir = tmp_path / "queue"
    qdir.mkdir()
    servers = []
    yield work, qdir, servers
    for s in servers:
        s.kill_quietly()
    tl = ql.timeline(work)
    print("\n[TIMELINE %s]\n%s" % (request.node.name, tl))
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    safe = request.node.name.replace("[", "_").replace("]", "")
    (EVIDENCE / (safe + ".txt")).write_text(tl, encoding="utf-8")
    for (n, w), (_, rest) in ql.stamps(work).items():
        if w == "start":
            assert "mutex_check_env=None" in rest, "child %s ran with the mutex check off: %s" % (n, rest)
            print("[CHILD %s] %s" % (n, rest))


def _args(copy, code, write=False, **extra):
    a = {"code": code, "project_name": copy, "skip_api_check": True, "skip_module_check": True,
         "timeout_seconds": 240, "queue_timeout_seconds": 240}
    if write:
        a.update(write_enabled=True, confirmed=True, backup_before_write=False)
    a.update(extra)
    return a


def _srv(env, name, copy, code, write=False, **extra):
    work, qdir, servers = env
    s = ql.Server(work, name, qdir, _args(copy, code, write, **extra))
    servers.append(s)
    return s


def _t(env, name, what):
    return ql.stamps(env[0])[(name, what)][0]


def _tag():
    import uuid
    return "TEST_Q" + uuid.uuid4().hex[:8]


def _find_script(marker):
    return ("_found = any((project.LexEntry.GetHeadword(e) or '') == %r for e in project.LexEntry.GetAll())\n"
            "_st('read_found', str(_found))\n" % marker)


# ---------------------------------------------------------------------------
# 1. two confirmed writes from two processes
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rep", REPS)
@pytest.mark.parametrize("mode", MODES)
def test_t1_two_writes_do_not_overlap(mode, rep, copies, env):
    copy = copies(mode)
    ma, mb = _tag() + "a", _tag() + "b"
    a = _srv(env, "A", copy, ql.script("A", env[0] / "stamps.log", sleep=12, marker=ma, write=True), write=True)
    ql.wait_stamp(env[0], "A", "script_start")
    b = _srv(env, "B", copy, ql.script("B", env[0] / "stamps.log", sleep=1, marker=mb, write=True), write=True)
    ra, rb = a.finish(), b.finish()
    assert ra.get("success") is True, ra
    assert rb.get("success") is True, rb
    assert _t(env, "B", "script_start") >= _t(env, "A", "script_end")
    assert "queue" in rb and rb["queue"]["waited_seconds"] > 1, rb.get("queue")
    assert "queue" not in ra, ra.get("queue")
    for m in (ma, mb):
        assert ql.wait_marker(copy, m) is not None, "%s not in .fwdata" % m
    hw = ql.read_project_headwords(copy, "TEST_Q")
    assert ma in hw and mb in hw, hw
    print("[T1 %s] queue=%s" % (mode, rb["queue"]))


# ---------------------------------------------------------------------------
# 2. a read started during a write waits, then sees the edit
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rep", REPS)
@pytest.mark.parametrize("mode", MODES)
def test_t2_read_waits_for_write_then_sees_edit(mode, rep, copies, env):
    copy = copies(mode)
    m = _tag() + "w"
    w = _srv(env, "W", copy, ql.script("W", env[0] / "stamps.log", sleep=12, marker=m, write=True), write=True)
    ql.wait_stamp(env[0], "W", "script_start")
    r = _srv(env, "R", copy, ql.script("R", env[0] / "stamps.log", body=_find_script(m)))
    rw, rr = w.finish(), r.finish()
    assert rw.get("success") is True, rw
    assert rr.get("success") is True, rr
    assert _t(env, "R", "script_start") >= _t(env, "W", "script_end")
    assert "True" in ql.stamps(env[0])[("R", "read_found")][1]
    assert rr["queue"]["waited_seconds"] > 1


def _marker_of(env, name):
    return ql.stamps(env[0])[(name, "script_start")][1]


def _no_key(obj, key):
    if isinstance(obj, dict):
        return key not in obj and all(_no_key(v, key) for v in obj.values())
    if isinstance(obj, list):
        return all(_no_key(v, key) for v in obj)
    return True


# ---------------------------------------------------------------------------
# 3. two long reads: ON overlap after the first opens, OFF one after the other
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rep", REPS)
@pytest.mark.parametrize("mode", MODES)
def test_t3_two_long_reads(mode, rep, copies, env):
    copy = copies(mode)
    log = env[0] / "stamps.log"
    a = _srv(env, "A", copy, ql.script("A", log, sleep=25))
    ql.wait_stamp(env[0], "A", "script_start")
    b = _srv(env, "B", copy, ql.script("B", log, sleep=2))
    ra, rb = a.finish(), b.finish()
    assert ra.get("success") is True, ra
    assert rb.get("success") is True, rb
    want = "detached" if mode == "on" else "attached"
    assert "marker=" + want in _marker_of(env, "A"), _marker_of(env, "A")
    if mode == "on":
        assert _t(env, "B", "script_start") < _t(env, "A", "script_end"), "reads did not overlap"
        assert "marker=detached" in _marker_of(env, "B")
    else:
        assert _t(env, "B", "script_start") >= _t(env, "A", "script_end"), "OFF reads overlapped"


# ---------------------------------------------------------------------------
# 4. a write during a long detached read (ON) gets in after the read's open
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rep", REPS)
def test_t4_write_during_detached_read(rep, copies, env):
    copy = copies("on")
    log = env[0] / "stamps.log"
    m = _tag() + "d"
    r = _srv(env, "R", copy, ql.script("R", log, sleep=35))
    ql.wait_stamp(env[0], "R", "script_start")
    assert "marker=detached" in _marker_of(env, "R")
    w = _srv(env, "W", copy, ql.script("W", log, sleep=1, marker=m, write=True), write=True)
    rw = w.finish()
    assert rw.get("success") is True, rw
    assert ("R", "script_end") not in ql.stamps(env[0]), "read had already ended: test is not meaningful"
    assert r.proc.poll() is None
    assert ql.wait_marker(copy, m) is not None, "edit not in .fwdata before the read closed"
    rr = r.finish()
    assert rr.get("success") is True, rr
    assert "teardown_warning" not in rr
    assert ql.has_marker(copy, m), "edit lost after the read closed"
    assert m in ql.read_project_headwords(copy, "TEST_Q")
    st = ql.stamps(env[0])
    assert st[("R", "released")][0] <= st[("W", "acquired")][0]


# ---------------------------------------------------------------------------
# 5. queue time is not counted in timeout_seconds
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rep", REPS)
@pytest.mark.parametrize("mode", MODES)
def test_t5_queue_time_excluded_from_timeout(mode, rep, copies, env):
    copy = copies(mode)
    log = env[0] / "stamps.log"
    mb = _tag() + "t"
    a = _srv(env, "A", copy, ql.script("A", log, sleep=32), write=True)
    ql.wait_stamp(env[0], "A", "script_start")
    b = _srv(env, "B", copy, ql.script("B", log, sleep=2, marker=mb, write=True), write=True,
             timeout_seconds=20)
    ra, rb = a.finish(), b.finish()
    assert rb.get("success") is True, rb
    assert rb["queue"]["waited_seconds"] > 20, rb["queue"]
    assert ql.wait_marker(copy, mb) is not None


# ---------------------------------------------------------------------------
# 6. a confirmed write that times out while queued: project_busy, nothing written
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rep", REPS)
@pytest.mark.parametrize("mode", MODES)
def test_t6_queued_write_times_out_as_project_busy(mode, rep, copies, env):
    copy = copies(mode)
    log = env[0] / "stamps.log"
    mb = _tag() + "x"
    a = _srv(env, "A", copy, ql.script("A", log, sleep=25), write=True)
    ql.wait_stamp(env[0], "A", "script_start")
    b = _srv(env, "B", copy, ql.script("B", log, sleep=1, marker=mb, write=True), write=True,
             queue_timeout_seconds=5)
    rb = b.finish()
    a.finish()
    assert rb.get("error_code") == "project_busy" or \
        (isinstance(rb.get("error"), dict) and rb["error"].get("code") == "project_busy"), rb
    assert _no_key(rb, "writes_committed"), "writes_committed present: %s" % json.dumps(rb)[:600]
    assert ("B", "script_start") not in ql.stamps(env[0])
    time.sleep(4)
    assert not ql.has_marker(copy, mb), "queued write's edit reached .fwdata"
    print("[T6 %s] project_busy reason=%s" % (mode, json.dumps({k: rb.get(k) for k in ("reason", "queue")})[:300]))


# ---------------------------------------------------------------------------
# 7. kill a server while its write runner runs (through the venv launcher)
# ---------------------------------------------------------------------------
def _chain(env, name):
    """Process ids of one server: launcher, server python, runner launcher, runner python."""
    import re
    s = next(x for x in env[2] if x.name == name)
    lines = open(s.log, encoding="utf-8").read().splitlines()
    first = [ln for ln in lines if ln.startswith(name + " start ")][0]
    sl = [ln for ln in lines if ln.startswith(name + " script_start")][0]
    return {"popen_launcher": s.launcher_pid,
            "server_python": int(re.search(r"pid=(\d+)", first).group(1)),
            "runner_launcher": int(re.search(r"ppid=(\d+)", sl).group(1)),
            "runner_python": int(re.search(r"pid=(\d+)", sl).group(1))}


def _snapshot(root):
    return [(p["ProcessId"], p["ParentProcessId"], p["Name"]) for p in ql.descendants(root)]


@pytest.mark.parametrize("mode", ["on", "off"])
def test_t7a_server_killed_runner_alive_turn_held_until_runner_exits(mode, copies, env):
    copy = copies(mode, fresh=True)
    log = env[0] / "stamps.log"
    ma, mb = _tag() + "k", _tag() + "n"
    a = _srv(env, "A", copy, ql.script("A", log, sleep=40, marker=ma, write=True), write=True)
    ql.wait_stamp(env[0], "A", "script_start")
    ch = _chain(env, "A")
    snap = _snapshot(a.launcher_pid)
    print("[T7a %s] chain=%s descendants_of_launcher=%s" % (mode, ch, snap))
    mine = set(ch.values()) | {p for p, _, _ in snap}
    assert ch["runner_python"] in mine and ch["server_python"] in mine
    killed = ql.kill_pids([ch["popen_launcher"], ch["server_python"]], mine)
    time.sleep(1.5)
    assert not ql.pid_alive(ch["server_python"])
    assert ql.pid_alive(ch["runner_python"]), "runner died with its server"
    print("[T7a %s] killed %s; runner launcher %d alive=%s runner python %d alive=%s" % (
        mode, killed, ch["runner_launcher"], ql.pid_alive(ch["runner_launcher"]),
        ch["runner_python"], ql.pid_alive(ch["runner_python"])))
    b = _srv(env, "B", copy, ql.script("B", log, sleep=1, marker=mb, write=True), write=True)
    ql.wait_stamp(env[0], "B", "queued")
    exit_t = None
    while True:
        if not ql.pid_alive(ch["runner_python"]):
            exit_t = time.time()
            break
        assert ("B", "acquired") not in ql.stamps(env[0]), "B got the turn while the runner was alive"
        time.sleep(0.25)
    # runner launcher may outlive it by a moment; the turn handle lives in both
    rb = b.finish()
    st = ql.stamps(env[0])
    print("[T7a %s] runner python gone at %.2f; B acquired at %.2f (+%.2fs)" % (
        mode, exit_t, st[("B", "acquired")][0], st[("B", "acquired")][0] - exit_t))
    assert st[("B", "acquired")][0] >= exit_t - 0.6
    assert rb.get("success") is True, rb
    print("[T7a %s] A's edit in .fwdata after the runner ran on without its server: %s" % (
        mode, ql.has_marker(copy, ma)))


@pytest.mark.parametrize("mode", ["on", "off"])
def test_t7b_server_and_runner_killed_turn_frees_at_once(mode, copies, env):
    copy = copies(mode, fresh=True)
    log = env[0] / "stamps.log"
    mb = _tag() + "q"
    a = _srv(env, "A", copy, ql.script("A", log, sleep=120, marker=_tag() + "z", write=True), write=True)
    ql.wait_stamp(env[0], "A", "script_start")
    ch = _chain(env, "A")
    snap = _snapshot(a.launcher_pid)
    print("[T7b %s] chain=%s descendants_of_launcher=%s" % (mode, ch, snap))
    mine = set(ch.values()) | {p for p, _, _ in snap}
    b = _srv(env, "B", copy, ql.script("B", log, sleep=1, marker=mb, write=True), write=True)
    ql.wait_stamp(env[0], "B", "queued")
    time.sleep(3)
    assert ("B", "acquired") not in ql.stamps(env[0])
    kill_t = time.time()
    killed = ql.kill_pids(sorted(mine), mine)
    print("[T7b %s] killed %s" % (mode, killed))
    rb = b.finish()
    acq = ql.stamps(env[0])[("B", "acquired")][0]
    print("[T7b %s] B acquired %.2fs after the kill; result success=%s queue=%s" % (
        mode, acq - kill_t, rb.get("success"), rb.get("queue")))
    assert 0 <= acq - kill_t < 4.0
    assert rb.get("success") is True, rb


# ---------------------------------------------------------------------------
# 9. read run detached (ON): kill its runner just after another process saved an edit
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rep", REPS)
def test_t9_kill_detached_read_runner_after_an_edit(rep, copies, env):
    copy = copies("on", fresh=True)
    log = env[0] / "stamps.log"
    m = _tag() + "e"
    r = _srv(env, "R", copy, ql.script("R", log, sleep=120), timeout_seconds=300)
    ql.wait_stamp(env[0], "R", "script_start")
    assert "marker=detached" in _marker_of(env, "R")
    ch = _chain(env, "R")
    mine = set(ch.values()) | {p for p, _, _ in _snapshot(r.launcher_pid)}
    w = _srv(env, "W", copy, ql.script("W", log, sleep=1, marker=m, write=True), write=True)
    assert w.finish().get("success") is True
    saved_in = ql.wait_marker(copy, m)
    assert saved_in is not None, "edit never reached .fwdata while the reader was attached"
    killed = ql.kill_pids(sorted(mine), mine)
    print("[T9] chain=%s killed=%s edit reached .fwdata %.1fs after W returned" % (ch, killed, saved_in))
    time.sleep(5)
    assert ql.has_marker(copy, m), "edit lost after killing the detached runner"
    assert m in ql.read_project_headwords(copy, "TEST_Q")


# ---------------------------------------------------------------------------
# 8. two real flextoolsmcp stdio servers, an MCP client that sends a progress token
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["on", "off"])
def test_t8_two_stdio_servers_queue_messages_and_progress_never_falls(mode, copies, env):
    import asyncio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    copy = copies(mode)
    work, qdir, _servers = env
    log = work / "stamps.log"
    mb = _tag() + "s"
    got = {"A": [], "B": []}

    async def one(name, code, started_evt=None, wait_evt=None, **extra):
        if wait_evt is not None:
            await wait_evt.wait()
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "flextoolsmcp"],
            env=ql.child_env(qdir, FLEXTOOLSMCP_STDIO_NAME=name))
        async with stdio_client(params) as (rd, wr):
            async with ClientSession(rd, wr) as sess:
                await sess.initialize()
                tools = await sess.list_tools()
                assert any(t.name == "flextools_run_module" for t in tools.tools)
                await asyncio.sleep(8)  # let the server finish loading its API index

                async def on_progress(progress, total, message=None):
                    got[name].append((time.time(), progress, total, message))

                with open(log, "a") as f:
                    f.write("%s client_call %.6f\n" % (name, time.time()))
                args = {"code": code, "project_name": copy, "skip_api_check": True,
                        "skip_module_check": True, "timeout_seconds": 240,
                        "write_enabled": True, "confirmed": True, "backup_before_write": False}
                args.update(extra)
                for _attempt in range(2):
                    res = await sess.call_tool("flextools_run_module", args, progress_callback=on_progress)
                    body = json.loads(res.content[0].text)
                    # A fresh real server has discovered nothing: the write gate runs the discovery
                    # inline and asks for a retry (observed). Nothing was executed by that refusal.
                    if body.get("error_code") != "api_discovery_required":
                        break
                    got[name].clear()
                return body

    async def main():
        a_code = ql.script("A", log, sleep=25, marker=_tag() + "sa", write=True)
        b_code = ql.script("B", log, sleep=22, marker=mb, write=True)  # > one 15 s heartbeat after the queue
        ta = asyncio.create_task(one("A", a_code))
        # B only starts after A's script is running (A holds the turn)
        while ("A", "script_start") not in ql.stamps(work) and not ta.done():
            await asyncio.sleep(0.5)
        tb = asyncio.create_task(one("B", b_code))
        return await asyncio.gather(ta, tb)

    ra, rb = asyncio.run(main())
    assert ra.get("success") is True, ra
    assert rb.get("success") is True, rb
    assert rb["queue"]["waited_seconds"] > 1
    assert _t(env, "B", "script_start") >= _t(env, "A", "script_end")
    msgs = [m for (_, _, _, m) in got["B"] if m]
    vals = [p for (_, p, _, _) in got["B"]]
    print("[T8 %s] B got %d progress notifications; first messages=%s" % (mode, len(got["B"]), msgs[:3]))
    print("[T8 %s] B progress values=%s" % (mode, vals))
    assert got["B"], "the queued server sent no progress notification"
    assert any("queue" in m.lower() or "wait" in m.lower() or "turn" in m.lower() for m in msgs), msgs
    assert all(vals[i] <= vals[i + 1] for i in range(len(vals) - 1)), "progress fell: %s" % vals
    assert ql.wait_marker(copy, mb) is not None


# ---------------------------------------------------------------------------
# 10. write_enabled=False script that opens its own unit of work through raw LCM
# ---------------------------------------------------------------------------
RAW_BODY = '''
import System
import SIL.LCModel.Core.Text as _T
from SIL.LCModel.Infrastructure import NonUndoableUnitOfWorkHelper
_cache = project.project
_lp = _cache.LanguageProject
_ws = _cache.DefaultAnalWs
def _b():
    _lp.LexDbOA.Name.set_String(_ws, _T.TsStringUtils.MakeString(%r, _ws))
try:
    NonUndoableUnitOfWorkHelper.Do(_cache.ActionHandlerAccessor, System.Action(_b))
    _st("raw_uow_done")
except Exception as _e:
    _st("raw_uow_failed", type(_e).__name__ + ": " + str(_e)[:200])
    raise
'''


# Same change, spelled so that the static "unprotected_writes" gate cannot see the setter.
RAW_BODY_EVADE = RAW_BODY.replace("_lp.LexDbOA.Name.set_String(_ws,", 'getattr(_lp.LexDbOA.Name, "set" + "_" + "String")(_ws,')


def _main_src():
    p = Path("C:/tmp/paq-live-main.path")
    if not p.exists():
        _need_live("no git-archive copy of origin/main (see C:/tmp/paq-live-main.path)")
    return Path(p.read_text().strip()) / "src"


def _raw_run(tree, mode, copies, env, body=RAW_BODY):
    copy = copies(mode, fresh=True)
    work, qdir, servers = env
    log = work / ("stamps-%s.log" % tree)
    mk = _tag() + tree
    args = {"code": ql.script(tree, work / "stamps.log", body=body % mk), "project_name": copy,
            "write_enabled": False, "timeout_seconds": 240}
    src = _main_src() if tree == "main" else None
    s = ql.Server(work, tree, qdir, args, src=src)
    servers.append(s)
    r = s.finish()
    time.sleep(12 if mode == "on" else 1)
    reached = ql.has_marker(copy, mk)
    return {"tree": tree, "mode": mode, "success": r.get("success"), "error_code": r.get("error_code"),
            "refused_by_gate": ("raw_uow_done" not in str(ql.stamps(work).get((tree, "raw_uow_done"), "")) and
                                (tree, "script_start") not in ql.stamps(work)),
            "raw_uow_done": (tree, "raw_uow_done") in ql.stamps(work),
            "raw_uow_failed": ql.stamps(work).get((tree, "raw_uow_failed")),
            "reached_fwdata": reached, "msg": json.dumps(r)[:400]}


@pytest.mark.parametrize("variant", ["plain", "evade_static_gate"])
@pytest.mark.parametrize("mode", ["on", "off"])
def test_t10_raw_lcm_unit_of_work_in_a_read_only_run_is_not_worse_than_main(mode, variant, copies, env):
    body = RAW_BODY if variant == "plain" else RAW_BODY_EVADE
    main = _raw_run("main", mode, copies, env, body)
    branch = _raw_run("branch", mode, copies, env, body)
    print("[T10 %s %s] main=%s" % (mode, variant, json.dumps(main)))
    print("[T10 %s %s] branch=%s" % (mode, variant, json.dumps(branch)))
    assert not (branch["reached_fwdata"] and not main["reached_fwdata"]), "branch is worse than main"
    if main["refused_by_gate"] and branch["refused_by_gate"]:
        print("[T10 %s %s] a gate refused the script on both trees" % (mode, variant))


# ---------------------------------------------------------------------------
# 11. names: <open_name>_Mutex exists while a run is open, under the spelling given to OpenProject
# ---------------------------------------------------------------------------
def _exists(kind, name):
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenMutexW.restype = wintypes.HANDLE
    k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k32.OpenFileMappingW.restype = wintypes.HANDLE
    k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.OpenMutexW(0x00100000, False, name) if kind == "mutex" else k32.OpenFileMappingW(4, False, name)
    if h:
        k32.CloseHandle(h)
        return True
    return False


@pytest.mark.parametrize("mode", ["on", "off"])
def test_t11_mutex_name_uses_the_spelling_passed_to_openproject(mode, copies, env):
    copy = copies(mode)
    log = env[0] / "stamps.log"
    other = copy.swapcase()
    assert other != copy
    before = (_exists("mutex", copy + "_Mutex"), _exists("mutex", other + "_Mutex"))
    a = _srv(env, "A", copy, ql.script("A", log, sleep=20, marker=_tag() + "m", write=True), write=True,
             project_name=other)
    ql.wait_stamp(env[0], "A", "script_start")
    time.sleep(1)
    seen = {
        "stem_Mutex": _exists("mutex", copy + "_Mutex"),
        "caller_spelling_Mutex": _exists("mutex", other + "_Mutex"),
        "stem_CommitLogMetadata": _exists("mapping", copy + "_CommitLogMetadata"),
        "caller_spelling_CommitLogMetadata": _exists("mapping", other + "_CommitLogMetadata"),
    }
    ra = a.finish()
    after = (_exists("mutex", copy + "_Mutex"), _exists("mutex", other + "_Mutex"))
    st = ql.stamps(env[0])
    print("[T11 %s] caller passed %r, on-disk stem %r; before=%s during=%s after=%s" % (mode, other, copy, before, seen, after))
    print("[T11 %s] check saw: %s" % (mode, [v[1] for k, v in st.items() if k[1] in ("mutex_wait_begin",)]))
    assert ra.get("success") is True, ra
    assert before == (False, False)
    assert "open_name='%s'" % copy in st[("A", "mutex_wait_begin")][1]
    assert seen["caller_spelling_Mutex"] is False and seen["caller_spelling_CommitLogMetadata"] is False
    if mode == "on":
        assert seen["stem_Mutex"] is True and seen["stem_CommitLogMetadata"] is True
    else:  # sharing OFF: LCM creates neither name (observed); only the open_name passed to the check is asserted
        print("[T11 off] LCM created no <stem>_Mutex with sharing OFF: %s" % (not seen["stem_Mutex"]))


# ---------------------------------------------------------------------------
# 14. grammar scan (ON): detaches, normal result, a write from another process gets in
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rep", REPS)
def test_t14_grammar_scan_detaches_and_a_write_gets_in(rep, copies, env):
    copy = copies("on")
    work, qdir, servers = env
    log = work / "stamps.log"
    m = _tag() + "g"
    s = ql.Server(work, "S", qdir, {"project_name": copy, "limit": 5}, tool="grammar_health")
    servers.append(s)
    ql.wait_stamp(work, "S", "acquired")
    w = _srv(env, "W", copy, ql.script("W", log, sleep=1, marker=m, write=True), write=True)
    rw = w.finish()
    st = ql.stamps(work)
    scan_over_at_w_done = ("S", "ended") in st
    rs = s.finish()
    st = ql.stamps(work)
    print("[T14] scan result keys=%s scan_ended_before_write_returned=%s" % (sorted(rs)[:8], scan_over_at_w_done))
    assert rw.get("success") is True, rw
    assert "project_busy" not in json.dumps(rs)[:300] and "error" not in rs, json.dumps(rs)[:400]
    assert "checks_run" in rs or "findings" in rs, sorted(rs)
    assert st[("S", "released")][0] <= st[("W", "acquired")][0]
    assert ql.wait_marker(copy, m) is not None
    assert ql.has_marker(copy, m)
    assert m in ql.read_project_headwords(copy, "TEST_Q")


# ---------------------------------------------------------------------------
# 15. the 60 s close watchdog on a detached read, forced with a hung CloseProject
# ---------------------------------------------------------------------------
def test_t15_close_watchdog_returns_the_result(copies, env):
    copy = copies("on")
    log = env[0] / "stamps.log"
    code = ql.script("A", log, body="project.CloseProject = lambda: time.sleep(100000)\n_st('close_replaced')")
    a = _srv(env, "A", copy, code, timeout_seconds=300)
    t0 = time.time()
    ra = a.finish()
    st = ql.stamps(env[0])
    print("[T15] marker=%s script_end->returned %.1fs result=%s" % (
        st[("A", "script_start")][1].split()[0], st[("A", "returned")][0] - st[("A", "script_end")][0],
        json.dumps(ra)[:500]))
    assert "marker=detached" in st[("A", "script_start")][1]
    assert ra.get("success") is True, ra
    assert "CloseTimeout" in json.dumps(ra), ra


# ---------------------------------------------------------------------------
# 12. open and close only, read-only, on the real Target and the real Sena 3
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("real", ["Target", "Sena 3"])
def test_t12_read_only_open_and_close_of_the_real_project(real):
    import hashlib
    import subprocess
    import lcm_writer
    from make_disposable import projects_dir
    d = projects_dir() / real
    fw = d / (real + ".fwdata")
    if not fw.is_file():
        _need_live("%s not found" % real)
    if (d / (real + ".fwdata.lock")).exists():
        pytest.skip("%s is open in another program (.fwdata.lock exists); not touched" % real)
    before = (fw.stat().st_size, hashlib.sha1(fw.read_bytes()).hexdigest())
    done = subprocess.run(
        [sys.executable, "-c", lcm_writer._RUNNER, real, "0", str(ql.src_dir())],
        input="out['entries'] = sum(1 for _ in project.LexEntry.GetAll())\n",
        capture_output=True, text=True, encoding="utf-8", timeout=600, env=ql.child_env(tempfile_dir()))
    lines = [ln[7:] for ln in done.stdout.splitlines() if ln.startswith("LCMOUT ")]
    assert lines, done.stderr[-2000:]
    out = json.loads(lines[-1])
    print("[T12 %s] %s" % (real, {k: v for k, v in out.items() if k != "traceback"}))
    assert "error" not in out and "close_error" not in out, out
    after = (fw.stat().st_size, hashlib.sha1(fw.read_bytes()).hexdigest())
    print("[T12 %s] .fwdata unchanged by a read-only open/close: %s" % (real, before == after))
    assert not (d / (real + ".fwdata.lock")).exists()


def tempfile_dir():
    import tempfile
    return tempfile.mkdtemp(prefix="paq_live_q_")
