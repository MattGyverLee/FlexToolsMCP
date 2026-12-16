"""Multi-process tests for the cross-process project queue (#499, T003).

Real child processes; every wait is bounded (generous: the machine can be
slow). Each test gets its own FLEXTOOLSMCP_QUEUE_DIR under tmp_path and made-up
project and mutex names, so the real queue directory and the real SIL mutex
names are never touched. Only processes a test started are killed.
"""

import asyncio
import ctypes
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from flextoolsmcp.server import project_queue as pq

CHILD = str(Path(__file__).parent / "_project_queue_child.py")
SRC = str(Path(__file__).parent.parent / "src")
BOUND = 120.0  # seconds; every wait in this file is bounded by this

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="cross-process queue tests target Windows"
)


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def qenv(tmp_path, monkeypatch):
    qdir = tmp_path / "queue"
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_DIR", str(qdir))
    monkeypatch.delenv("FLEXTOOLSMCP_PROJECT_QUEUE", raising=False)
    return qdir


@pytest.fixture
def project():
    return "paq-test-{}".format(uuid.uuid4().hex[:10])


@pytest.fixture
def out(tmp_path):
    return tmp_path / "out.txt"


class Kids:
    """Tracks the processes a test started and cleans up only those."""

    def __init__(self):
        self.procs = []
        self.extra_pids = []

    def spawn(self, *args):
        env = dict(os.environ)
        env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
        # FLEXTOOLSMCP_QUEUE_DIR is already in os.environ (qenv monkeypatch).
        proc = subprocess.Popen(
            [sys.executable, CHILD] + [str(a) for a in args],
            stdin=subprocess.PIPE, env=env,
        )
        self.procs.append(proc)
        return proc

    def track_pid(self, pid):
        self.extra_pids.append(int(pid))

    def cleanup(self):
        for proc in self.procs:
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            except OSError:
                pass
        deadline = time.time() + 10
        for proc in self.procs:
            try:
                proc.wait(timeout=max(0.1, deadline - time.time()))
            except subprocess.TimeoutExpired:
                _kill_tree(proc.pid)
        for pid in self.extra_pids:
            _kill_tree(pid)


@pytest.fixture
def kids():
    k = Kids()
    yield k
    k.cleanup()


def _kill_tree(pid):
    """Kill a process (and its children) THIS TEST started."""
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
    )


def _kill_pid(pid):
    """Kill exactly one process this test started (no children)."""
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/F"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
    )


def _pid_alive(pid):
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    h = k.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        k.GetExitCodeProcess(h, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.CloseHandle(h)


def wait_until(pred, what, timeout=BOUND, step=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return
        time.sleep(step)
    raise AssertionError("timed out waiting for: " + what)


def lines(path):
    try:
        return Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def has_line(path, prefix):
    return any(l.startswith(prefix) for l in lines(path))


def status(project):
    return pq.queue_status(project)


def wait_held(project):
    wait_until(lambda: status(project)["held"], "turn held")


def wait_waiting(project, n):
    wait_until(lambda: status(project)["waiting"] == n, "{} waiting".format(n))


def holder_pid(out):
    """The REAL interpreter pid of a `hold` child (proc.pid is the venv launcher)."""
    for l in lines(out):
        if l.startswith("acquired"):
            return int(l.split()[1])
    raise AssertionError("no holder pid recorded")


def stop(proc):
    proc.stdin.close()
    proc.wait(timeout=BOUND)


# ---------------------------------------------------------------------------
# Turn
# ---------------------------------------------------------------------------

def test_holder_blocks_second_process_and_timeout_is_structured(qenv, project, kids, out):
    holder = kids.spawn("hold", project, out)
    wait_until(lambda: has_line(out, "acquired"), "holder acquired")

    # 0 = do not wait.
    with pytest.raises(pq.QueueTimeout) as ei:
        pq.acquire_turn_sync(project, max_wait=0)
    d = ei.value.detail
    assert d["reason"] == "project_turn"
    assert d["ahead"] == 0
    assert d["holder"]["server_pid"] == holder_pid(out)
    assert d["holder"]["kind"] == "run_module"
    assert d["waited_seconds"] < 5

    # A bounded wait reports how long it waited.
    t0 = time.monotonic()
    with pytest.raises(pq.QueueTimeout) as ei:
        pq.acquire_turn_sync(project, max_wait=1.5)
    assert ei.value.detail["waited_seconds"] >= 1.4
    assert time.monotonic() - t0 < 30
    # Our timed-out ticket is gone.
    wait_waiting(project, 0)

    st = status(project)
    assert st["held"] is True and st["holder"]["server_pid"] == holder_pid(out)

    stop(holder)
    with pq.acquire_turn_sync(project, max_wait=BOUND) as h:
        assert h.held and not h.degraded
        assert status(project)["held"] is True
    assert status(project)["held"] is False
    assert status(project)["holder"] is None


def test_two_processes_are_serialised(qenv, project, kids, out):
    a = kids.spawn("slice", project, out, "A", 1.0)
    b = kids.spawn("slice", project, out, "B", 1.0)
    wait_until(lambda: sum(l.startswith("end") for l in lines(out)) == 2, "both slices done")
    a.wait(timeout=BOUND)
    b.wait(timeout=BOUND)
    ev = {}
    for l in lines(out):
        kind, label, ts = l.split()
        ev[(kind, label)] = float(ts)
    first, second = sorted("AB", key=lambda x: ev[("start", x)])
    assert ev[("end", first)] <= ev[("start", second)], "turns overlapped"


def test_fifo_order(qenv, project, kids, out):
    h = kids.spawn("hold", project, out)
    wait_until(lambda: has_line(out, "acquired"), "holder acquired")
    waiters = []
    for i, label in enumerate(("w1", "w2", "w3"), start=1):
        waiters.append(kids.spawn("wait", project, out, label))
        wait_waiting(project, i)
    assert pq.others_waiting(project) is True
    stop(h)
    order = []
    for label, proc in zip(("w1", "w2", "w3"), waiters, strict=True):
        wait_until(lambda lb=label: has_line(out, "acquired " + lb), label + " acquired")
        order.append(label)
        stop(proc)
    acquired = [l.split()[1] for l in lines(out) if l.startswith("acquired w")]
    assert acquired == ["w1", "w2", "w3"]


def test_killed_waiter_ticket_goes(qenv, project, kids, out):
    h = kids.spawn("hold", project, out)
    wait_until(lambda: has_line(out, "acquired"), "holder acquired")
    w = kids.spawn("wait", project, out, "w")
    wait_waiting(project, 1)
    _kill_tree(w.pid)
    w.wait(timeout=BOUND)
    wait_waiting(project, 0)
    assert status(project)["held"] is True
    stop(h)


def test_killed_holder_frees_the_turn(qenv, project, kids, out):
    h = kids.spawn("hold", project, out)
    wait_until(lambda: has_line(out, "acquired"), "holder acquired")
    assert status(project)["held"] is True
    _kill_tree(h.pid)
    h.wait(timeout=BOUND)
    handle = pq.acquire_turn_sync(project, max_wait=BOUND)
    try:
        assert handle.held
        # The dead holder's record does not survive the new holder taking over.
        assert status(project)["holder"] is None
    finally:
        handle.release()


def test_server_killed_while_runner_lives_keeps_turn_until_runner_exits(
    qenv, project, kids, out
):
    server = kids.spawn("server", project, out)
    wait_until(lambda: has_line(out, "ready"), "server ready")
    info = {l.split()[0]: int(l.split()[1]) for l in lines(out)}
    runner_pid, unrelated_pid = info["runner"], info["unrelated"]
    kids.track_pid(runner_pid)
    kids.track_pid(unrelated_pid)
    assert status(project)["held"] is True
    waiter_out = out.with_name("waiter.txt")
    waiter = kids.spawn("wait", project, waiter_out, "w")
    wait_waiting(project, 1)

    # Kill the server interpreter ITSELF (not its tree: the runner is its child).
    _kill_pid(info["ready"])
    server.wait(timeout=BOUND)

    # The runner still lives: for a while, the turn stays held and the waiter
    # does not get in. The orphan runner can still be named.
    for _ in range(12):
        st = status(project)
        assert st["held"] is True, "turn dropped while the runner is alive"
        assert st["holder"]["runner_pid"] == runner_pid
        assert not has_line(waiter_out, "acquired")
        time.sleep(0.25)
    assert _pid_alive(runner_pid)
    with pytest.raises(pq.QueueTimeout) as ei:
        pq.acquire_turn_sync(project, max_wait=0)
    assert ei.value.detail["holder"]["runner_pid"] == runner_pid

    # The runner exits (killed by its own pid tree): the waiter gets the turn,
    # while the unrelated child (which never inherited the handle) lives on.
    _kill_tree(runner_pid)
    wait_until(lambda: has_line(waiter_out, "acquired"), "waiter acquired after runner exit")
    assert _pid_alive(unrelated_pid), "unrelated child should not have held the turn"
    stop(waiter)


def test_cancelled_waiter_goes_and_next_moves_up(qenv, project, kids, out):
    holder = kids.spawn("hold", project, out)
    wait_until(lambda: has_line(out, "acquired"), "holder acquired")
    w2_out = out.with_name("w2.txt")

    async def scenario():
        first = asyncio.create_task(pq.acquire_turn(project, max_wait=None))
        deadline = time.time() + BOUND
        while status(project)["waiting"] < 1 and time.time() < deadline:
            await asyncio.sleep(0.05)
        assert status(project)["waiting"] == 1
        w2 = kids.spawn("wait", project, w2_out, "w2")
        while status(project)["waiting"] < 2 and time.time() < deadline:
            await asyncio.sleep(0.05)
        assert status(project)["waiting"] == 2
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        # The cancelled ticket is dropped before cancellation propagates
        # (allow a short settle for the file system).
        while status(project)["waiting"] != 1 and time.time() < deadline:
            await asyncio.sleep(0.05)
        assert status(project)["waiting"] == 1
        return w2

    w2 = asyncio.run(scenario())
    assert not has_line(w2_out, "acquired")
    stop(holder)
    wait_until(lambda: has_line(w2_out, "acquired"), "w2 acquired after cancel")
    stop(w2)


def test_frozen_head_is_skipped(qenv, project, kids, out, monkeypatch):
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_FROZEN_HEAD_SECONDS", "2")
    frozen = kids.spawn("ticket-only", project, out)
    wait_until(lambda: has_line(out, "ticket"), "frozen ticket created")
    # Within the frozen-head window the free turn is NOT taken behind a live head.
    with pytest.raises(pq.QueueTimeout) as ei:
        pq.acquire_turn_sync(project, max_wait=0.5)
    assert ei.value.detail["ahead"] == 1
    assert ei.value.detail["holder"] is None  # the turn was free, not held
    # After the window, the next ticket may take the free turn.
    t0 = time.monotonic()
    with pq.acquire_turn_sync(project, max_wait=BOUND) as h:
        assert h.held
        assert h.ahead_at_start == 1
        assert h.waited_seconds >= 1.8
    assert time.monotonic() - t0 < BOUND
    # The frozen process is still alive, its ticket still there.
    assert frozen.poll() is None
    assert status(project)["waiting"] == 1
    stop(frozen)


def test_head_waiter_without_callback_reports_that_it_waited(qenv, project, kids, out):
    """D5: a result that waited carries queue time, callback or not."""
    kids.spawn("slice", project, out, "A", 3.0)
    wait_until(lambda: has_line(out, "start"), "slice holder started")
    with pq.acquire_turn_sync(project, max_wait=BOUND) as h:  # no on_wait
        assert h.held
        assert h.waited is True
        assert h.waited_seconds > 0
        assert h.queue_info()["waited_seconds"] > 0


def test_only_the_next_ticket_may_skip_a_frozen_head(qenv, project, kids, out, monkeypatch):
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_FROZEN_HEAD_SECONDS", "15")  # both waiters must queue first
    frozen = kids.spawn("ticket-only", project, out)
    wait_until(lambda: has_line(out, "ticket"), "frozen ticket created")
    w_out = out.with_name("w.txt")
    w1 = kids.spawn("wait", project, w_out, "w1")
    wait_waiting(project, 2)
    w2 = kids.spawn("wait", project, w_out, "w2")
    wait_waiting(project, 3)
    wait_until(lambda: has_line(w_out, "acquired"), "a waiter got past the frozen head")
    assert has_line(w_out, "acquired w1"), "FIFO broken: " + repr(lines(w_out))
    # w2 stays behind while w1 holds the turn.
    time.sleep(3.0)
    assert not has_line(w_out, "acquired w2")
    stop(w1)
    wait_until(lambda: has_line(w_out, "acquired w2"), "w2 acquired after w1 released")
    stop(w2)
    stop(frozen)


# ---------------------------------------------------------------------------
# Fall-through, off switch, handle behaviour
# ---------------------------------------------------------------------------

def test_queue_failure_falls_through(tmp_path, project, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("a regular file, so no directory can be made under it")
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_DIR", str(blocker / "sub"))
    h = pq.acquire_turn_sync(project, max_wait=0)
    assert h.degraded is True and h.held is False
    assert "unavailable" in h.warning
    assert h.spawn_kwargs() == {}
    assert h.write_holder("run_module") is False
    assert h.release() is False
    # Async path falls through the same way.
    h2 = asyncio.run(pq.acquire_turn(project, max_wait=0))
    assert h2.degraded is True and h2.held is False
    # Status never raises.
    assert pq.queue_status(project)["held"] is False


def test_off_switch(qenv, project, monkeypatch):
    monkeypatch.setenv("FLEXTOOLSMCP_PROJECT_QUEUE", "off")
    h = pq.acquire_turn_sync(project, max_wait=0)
    assert h.degraded is True and h.held is False and h.bypass_reason == "off"
    assert h.warning is None
    assert not qenv.exists()  # nothing was created


def test_release_is_idempotent_and_frees_the_turn(qenv, project):
    h = pq.acquire_turn_sync(project, max_wait=BOUND)
    assert h.held
    assert pq.queue_status(project)["held"] is True
    assert h.release() is True
    assert h.release() is False
    assert h.held is False
    assert pq.queue_status(project)["held"] is False
    # Re-acquirable at once, in the same process.
    with pq.acquire_turn_sync(project, max_wait=0) as h2:
        assert h2.held


def test_holder_record_and_others_waiting(qenv, project, kids, out):
    h = pq.acquire_turn_sync(project, max_wait=0)
    try:
        assert h.others_waiting() is False
        assert h.write_holder("grammar_scan", op_id="op-1") is True
        st = pq.queue_status(project)
        assert st["holder"]["kind"] == "grammar_scan"
        assert st["holder"]["op_id"] == "op-1"
        assert st["holder"]["server_pid"] == os.getpid()
        assert "script" not in st["holder"]
        assert h.update_holder(runner_pid=4242) is True
        assert pq.queue_status(project)["holder"]["runner_pid"] == 4242
        w = kids.spawn("wait", project, out, "w")
        wait_waiting(project, 1)
        assert h.others_waiting() is True
        _kill_tree(w.pid)
        w.wait(timeout=BOUND)
        wait_waiting(project, 0)
        assert h.others_waiting() is False
    finally:
        h.release()


def test_progress_callback_while_waiting(qenv, project, kids, out):
    holder = kids.spawn("hold", project, out)
    wait_until(lambda: has_line(out, "acquired"), "holder acquired")
    events = []
    with pytest.raises(pq.QueueTimeout):
        pq.acquire_turn_sync(project, max_wait=1.0, on_wait=events.append)
    assert events and events[0]["event"] == "queued"
    assert events[0]["holder"]["server_pid"] == holder_pid(out)

    async_events = []

    async def go():
        with pytest.raises(pq.QueueTimeout):
            await pq.acquire_turn(project, max_wait=0.5, on_wait=async_events.append)
        await asyncio.sleep(0.2)

    asyncio.run(go())
    assert async_events and async_events[0]["event"] == "queued"
    stop(holder)


def test_distinct_projects_do_not_block_each_other(qenv, kids, out):
    p1 = "paq-test-{}".format(uuid.uuid4().hex[:10])
    p2 = "paq-test-{}".format(uuid.uuid4().hex[:10])
    h = kids.spawn("hold", p1, out)
    wait_until(lambda: has_line(out, "acquired"), "holder acquired")
    with pq.acquire_turn_sync(p2, max_wait=0) as other:
        assert other.held
    stop(h)


# ---------------------------------------------------------------------------
# Named-mutex check (D4)
# ---------------------------------------------------------------------------

def _mutex_name():
    return "Local\\paq-test-{}".format(uuid.uuid4().hex)


def test_mutex_missing(qenv):
    r = pq.check_mutexes([_mutex_name()])[0]
    assert r["state"] == "missing"


def test_mutex_free_and_busy(qenv, kids, tmp_path):
    name = _mutex_name()
    o = tmp_path / "m1.txt"
    owner = kids.spawn("mutex-owner", name, o, "0")  # created, released: free
    wait_until(lambda: has_line(o, "ready"), "free mutex ready")
    assert pq.check_mutexes([name])[0]["state"] == "free"
    # Checking acquired and released: still free the second time.
    assert pq.check_mutexes([name])[0]["state"] == "free"
    stop(owner)

    name2 = _mutex_name()
    o2 = tmp_path / "m2.txt"
    busy = kids.spawn("mutex-owner", name2, o2, "busy")  # owned, live thread
    wait_until(lambda: has_line(o2, "ready"), "busy mutex ready")
    r = pq.check_mutexes([name2])[0]
    assert r["state"] == "busy" and r["cleared"] is False
    stop(busy)


def test_mutex_abandoned_reported_left_then_cleared(qenv, kids, tmp_path):
    name = _mutex_name()
    o = tmp_path / "m3.txt"
    owner = kids.spawn("mutex-owner", name, o, "1")  # owner thread exits owning it
    wait_until(lambda: has_line(o, "ready"), "abandoned mutex ready")

    # Without permission: reported, and still abandoned afterwards.
    for _ in range(2):
        r = pq.check_mutexes([name], allow_clear=False)[0]
        assert r["state"] == "abandoned"
        assert r["cleared"] is False and r["left_abandoned"] is True

    # With permission: cleared (acquire + release in one call on one thread).
    r = pq.check_mutexes([name], allow_clear=True)[0]
    assert r["state"] == "abandoned_cleared" and r["cleared"] is True
    assert pq.check_mutexes([name])[0]["state"] == "free"
    stop(owner)


def test_mutex_check_several_names_in_one_call(qenv, kids, tmp_path):
    missing, abandoned = _mutex_name(), _mutex_name()
    o = tmp_path / "m4.txt"
    owner = kids.spawn("mutex-owner", abandoned, o, "1")
    wait_until(lambda: has_line(o, "ready"), "abandoned mutex ready")
    res = pq.check_mutexes([missing, abandoned], allow_clear=False)
    assert [r["state"] for r in res] == ["missing", "abandoned"]
    assert [r["name"] for r in res] == [missing, abandoned]
    assert asyncio.run(pq.check_mutexes_async([missing]))[0]["state"] == "missing"
    stop(owner)
