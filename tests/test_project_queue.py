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
    with h.inherit_for_spawn() as kw:
        assert kw == {}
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


# ---------------------------------------------------------------------------
# Cycle 2 review fixes (in-process: share 0 conflicts between handles of one
# process too, so a handle taken here is a real holder)
# ---------------------------------------------------------------------------

import threading


def test_p1_1_probe_collisions_do_not_read_as_busy(qenv, project):
    """A probe loop must not make a FREE turn look held (max_wait=0, 200 times)."""
    turn = pq.project_queue_dir(project) / "turn.lock"
    pq.acquire_turn_sync(project, max_wait=0).release()  # creates dir + file
    stop_probe = threading.Event()

    def probe():
        while not stop_probe.is_set():
            h = pq._native_open_turn(turn)
            if h is not None:
                pq._native_close(h)

    t = threading.Thread(target=probe, daemon=True)
    t.start()
    timeouts = 0
    spurious_wait = 0
    try:
        for _ in range(200):
            try:
                h = pq.acquire_turn_sync(project, max_wait=0)
            except pq.QueueTimeout:
                timeouts += 1
                continue
            if h.waited:
                spurious_wait += 1
            h.release()
    finally:
        stop_probe.set()
        t.join(5)
    assert timeouts == 0
    assert spurious_wait == 0


def test_queue_status_retries_probes_before_reporting_held():
    """P1.1: status must not treat two probe collisions as held (#915)."""
    path = Path(pq.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "def queue_status"
    block = text[text.index(marker) : text.index(marker) + 1600]
    assert "for _ in range(2):" in block
    assert "Extra separated probes" in block


def test_p1_1_status_is_not_held_under_probe_collisions(qenv, project):
    pq.acquire_turn_sync(project, max_wait=0).release()
    turn = pq.project_queue_dir(project) / "turn.lock"
    stop_probe = threading.Event()

    def probe():
        while not stop_probe.is_set():
            h = pq._native_open_turn(turn)
            if h is not None:
                pq._native_close(h)

    t = threading.Thread(target=probe, daemon=True)
    t.start()
    try:
        held = sum(1 for _ in range(300) if pq.queue_status(project)["held"])
    finally:
        stop_probe.set()
        t.join(5)
    assert held == 0


def test_p1_2_failure_mid_wait_never_bypasses(qenv, project, monkeypatch):
    with pq.acquire_turn_sync(project, max_wait=0) as holder:
        assert holder.held
        real = pq._native_list_tickets
        calls = {"n": 0}

        def flaky(qdir):
            calls["n"] += 1
            if calls["n"] >= 3:
                raise OSError("antivirus has the directory")
            return real(qdir)

        monkeypatch.setattr(pq, "_native_list_tickets", flaky)
        with pytest.raises(pq.QueueError):
            pq.acquire_turn_sync(project, max_wait=BOUND)
        assert holder.held


def test_p1_2_one_transient_failure_is_retried(qenv, project, monkeypatch):
    holder = pq.acquire_turn_sync(project, max_wait=0)
    real = pq._native_list_tickets
    calls = {"n": 0}

    def flaky(qdir):
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("one-off")
        return real(qdir)

    monkeypatch.setattr(pq, "_native_list_tickets", flaky)
    threading.Timer(1.0, holder.release).start()
    h = pq.acquire_turn_sync(project, max_wait=BOUND)
    try:
        assert h.held and h.degraded is False
    finally:
        h.release()


def test_p1_2_setup_failure_still_falls_through(tmp_path, project, monkeypatch):
    # Before a ticket exists there is nothing to protect: bypass (existing test
    # covers the warning text); here only that no QueueError is raised.
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_DIR", str(blocker / "sub"))
    assert pq.acquire_turn_sync(project, max_wait=0).degraded is True


def test_p1_3_stale_holder_record_is_not_ours(qenv, project):
    h1 = pq.acquire_turn_sync(project, max_wait=0)
    assert h1.write_holder("run_module", op_id="old")
    h1.release()
    holder_file = pq.project_queue_dir(project) / "holder.json"
    assert holder_file.exists()
    # A reader has the old record open (no share-delete): unlink fails for a while.
    fh = open(holder_file, "r", encoding="utf-8")
    threading.Timer(0.3, fh.close).start()
    h2 = pq.acquire_turn_sync(project, max_wait=0)
    try:
        rec = pq._read_holder(pq.project_queue_dir(project))
        assert rec is None or rec.get("token") == h2.token
        assert rec is None or rec.get("op_id") != "old"
    finally:
        h2.release()


def test_p2_c_record_held_open_for_two_seconds_is_still_replaced(qenv, project):
    h1 = pq.acquire_turn_sync(project, max_wait=0)
    assert h1.write_holder("run_module", op_id="old")
    h1.release()
    holder_file = pq.project_queue_dir(project) / "holder.json"
    fh = open(holder_file, "r", encoding="utf-8")  # no share-delete
    threading.Timer(2.0, fh.close).start()
    h2 = pq.acquire_turn_sync(project, max_wait=0)
    try:
        rec = pq._read_holder(pq.project_queue_dir(project))
        assert rec is None or (rec.get("token") == h2.token and rec.get("op_id") != "old")
    finally:
        fh.close()
        h2.release()


def test_p2_c_record_that_cannot_be_replaced_gives_the_turn_back(qenv, project, monkeypatch):
    monkeypatch.setattr(pq, "_HOLDER_CLEAR_SECONDS", 0.4)
    h1 = pq.acquire_turn_sync(project, max_wait=0)
    assert h1.write_holder("run_module", op_id="old")
    h1.release()
    fh = open(pq.project_queue_dir(project) / "holder.json", "r", encoding="utf-8")
    try:
        with pytest.raises(pq.QueueError):
            pq.acquire_turn_sync(project, max_wait=0)
    finally:
        fh.close()
    assert pq.queue_status(project)["held"] is False  # turn given back
    pq.acquire_turn_sync(project, max_wait=0).release()


def test_p2_e_discovery_failure_warns_in_acquire_and_status(qenv, project, monkeypatch):
    from flextoolsmcp.server import project_discovery

    def boom(_):
        raise RuntimeError("no projects dir")
    monkeypatch.setattr(project_discovery, "get_project_fwdata_path", boom)
    key, warning = pq.project_key_checked(project)
    assert warning and "keyed by name" in warning and "no projects dir" in warning
    h = pq.acquire_turn_sync(project, max_wait=0)
    try:
        assert h.warning and "keyed by name" in h.warning
        st = pq.queue_status(project)
        assert st["warning"] and st["held"] is True
    finally:
        h.release()
    # With a path given nothing is discovered, so nothing to warn about.
    assert pq.project_key_checked(project, "C:/x/y.fwdata")[1] is None


def test_p1_3_timeout_names_only_the_current_holder(qenv, project):
    """A previous holder's record is on disk when the next one takes the turn.
    The timeout of a third caller must never name it (it fails if the stale
    record is not cleared at acquire)."""
    h1 = pq.acquire_turn_sync(project, max_wait=0)
    assert h1.write_holder("run_module", op_id="old")
    h1.release()
    assert pq.queue_status(project)["held"] is False
    assert pq.queue_status(project)["holder"] is None
    holder = pq.acquire_turn_sync(project, max_wait=0)  # has not written a record
    try:
        with pytest.raises(pq.QueueTimeout) as ei:
            pq.acquire_turn_sync(project, max_wait=0)
        h = ei.value.detail["holder"]
        assert h is None or (h.get("token") == holder.token and h.get("op_id") != "old")
        assert pq.queue_status(project)["held"] is True
        assert (pq.queue_status(project)["holder"] or {}).get("op_id") != "old"
        assert holder.write_holder("run_module", op_id="new")
        with pytest.raises(pq.QueueTimeout) as ei2:
            pq.acquire_turn_sync(project, max_wait=0)
        assert ei2.value.detail["holder"]["op_id"] == "new"
    finally:
        holder.release()


def test_p2_4_clock_going_backwards_keeps_fifo(qenv, project, monkeypatch):
    qdir = pq.project_queue_dir(project)
    qdir.mkdir(parents=True, exist_ok=True)
    n1, h1 = pq._native_make_ticket(qdir)
    monkeypatch.setattr(pq.time, "time_ns", lambda: 5)
    n2, h2 = pq._native_make_ticket(qdir)
    try:
        assert pq._native_list_tickets(qdir) == [n1, n2]
    finally:
        pq._native_drop_ticket(qdir, n1, h1)
        pq._native_drop_ticket(qdir, n2, h2)


def test_p2_5_missing_own_ticket_does_not_become_head(qenv, project, monkeypatch):
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_FROZEN_HEAD_SECONDS", "60")
    qdir = pq.project_queue_dir(project)
    qdir.mkdir(parents=True, exist_ok=True)
    a_name, a_handle = pq._native_make_ticket(qdir)  # live head, never tries
    real = pq._native_list_tickets
    calls = {"n": 0}

    def hiding(d):
        calls["n"] += 1
        out_ = real(d)
        return [n for n in out_ if n == a_name] if calls["n"] == 1 else out_

    monkeypatch.setattr(pq, "_native_list_tickets", hiding)
    try:
        with pytest.raises(pq.QueueTimeout):  # must not jump ticket A
            pq.acquire_turn_sync(project, max_wait=1.0)
        # The recreated ticket was dropped on the way out; only A is left.
        assert pq._native_list_tickets(qdir) == [a_name]
    finally:
        pq._native_drop_ticket(qdir, a_name, a_handle)
    assert pq._native_list_tickets(qdir) == []


def test_p2_5_no_ticket_leaks_after_it_is_recreated(qenv, project, monkeypatch):
    """Own ticket vanishes once; it is recreated; after the turn is taken no
    ticket (old or new) remains."""
    holder = pq.acquire_turn_sync(project, max_wait=0)
    qdir = pq.project_queue_dir(project)
    real = pq._native_list_tickets
    first = {"done": False, "mine": None}

    def hiding(d):
        out_ = real(d)
        if not first["done"] and out_:
            first["done"] = True
            first["mine"] = out_[-1]
            return [n for n in out_ if n != out_[-1]]
        return out_

    monkeypatch.setattr(pq, "_native_list_tickets", hiding)
    box = {}
    t = threading.Thread(
        target=lambda: box.update(h=pq.acquire_turn_sync(project, max_wait=BOUND)),
        daemon=True)
    t.start()
    wait_until(lambda: first["done"], "own ticket hidden once")
    time.sleep(0.5)  # recreated, waiting behind the holder
    holder.release()
    t.join(BOUND)
    try:
        assert box["h"].held
        assert real(qdir) == []
    finally:
        if "h" in box:
            box["h"].release()


def test_p2_6_position_change_restarts_the_frozen_clock(qenv, project, monkeypatch):
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_FROZEN_HEAD_SECONDS", "1.5")
    qdir = pq.project_queue_dir(project)
    qdir.mkdir(parents=True, exist_ok=True)
    a = pq._native_make_ticket(qdir)
    x = pq._native_make_ticket(qdir)
    box = {}

    def waiter():
        box["h"] = pq.acquire_turn_sync(project, max_wait=BOUND)

    t = threading.Thread(target=waiter, daemon=True)
    t.start()
    try:
        time.sleep(1.8)  # W (ahead 2) has seen a free turn for longer than 1.5 s
        pq._native_drop_ticket(qdir, a[0], a[1])  # W is promoted to ahead == 1
        time.sleep(0.8)
        assert "h" not in box  # the old clock must not let it skip X at once
        t.join(BOUND)
        assert box["h"].held
    finally:
        pq._native_drop_ticket(qdir, x[0], x[1])
        if "h" in box:
            box["h"].release()


def test_p2_7_inheritance_only_inside_the_context(qenv, project):
    h = pq.acquire_turn_sync(project, max_wait=0)
    pids = []
    try:
        with h.inherit_for_spawn() as kw:
            assert "startupinfo" in kw
            assert os.get_handle_inheritable(h._native) is True
        assert os.get_handle_inheritable(h._native) is False
        # release() from another thread waits for the spawn block to end.
        done = []
        with h.inherit_for_spawn():
            t = threading.Thread(target=lambda: done.append(h.release()))
            t.start()
            time.sleep(0.3)
            assert done == [] and h.held
        t.join(10)
        assert done == [True]
    finally:
        for pid in pids:
            _kill_tree(pid)


def test_p2_7_runner_inherits_but_a_stray_child_does_not(qenv, project):
    """The runner spawned inside the block keeps the turn after release(); an
    inherit-all child spawned after it must not. Fails if the handle stays
    inheritable (the stray child would then hold the turn after the runner dies)."""
    h = pq.acquire_turn_sync(project, max_wait=0)
    sleeper = [sys.executable, "-c", "import time; time.sleep(120)"]
    started = []
    try:
        with h.inherit_for_spawn() as kw:
            runner = subprocess.Popen(sleeper, **kw)
            started.append(runner.pid)
        stray = subprocess.Popen(sleeper, close_fds=False)
        started.append(stray.pid)
        h.release()
        assert pq.queue_status(project)["held"] is True  # the runner has it
        _kill_pid(runner.pid)
        runner.wait(60)
        wait_until(lambda: pq.queue_status(project)["held"] is False,
                   "turn free once only the runner held it", timeout=30)
    finally:
        for pid in started:
            _kill_tree(pid)


def test_p2_8_undeliverable_handle_is_released_explicitly(qenv, project, monkeypatch):
    made = []
    orig_init = pq.TurnHandle.__init__

    def spy(self, *a, **k):
        orig_init(self, *a, **k)
        made.append(self)

    monkeypatch.setattr(pq.TurnHandle, "__init__", spy)
    holder = pq.acquire_turn_sync(project, max_wait=0)
    loop = asyncio.new_event_loop()
    task = loop.create_task(pq.acquire_turn(project, max_wait=BOUND))
    loop.run_until_complete(asyncio.sleep(0.4))
    loop.close()  # the awaiting side is gone
    holder.release()
    wait_until(lambda: len(made) >= 2, "waiter thread took the turn")
    waiter_handle = made[-1]
    wait_until(lambda: not waiter_handle.held, "undeliverable handle released", timeout=30)
    # Released by the library, not by garbage collection (the spy keeps it alive):
    # the turn is free, no ticket is left, and the next caller gets it at once.
    qdir = pq.project_queue_dir(project)
    assert pq.queue_status(project)["held"] is False
    assert pq._native_list_tickets(qdir) == []
    pq.acquire_turn_sync(project, max_wait=0).release()


def test_p2_9_holder_identity_keys_are_reserved(qenv, project):
    h = pq.acquire_turn_sync(project, max_wait=0)
    try:
        assert h.write_holder("run_module", token="evil", server_pid=1, note="ok")
        rec = pq._read_holder(pq.project_queue_dir(project))
        assert rec["token"] == h.token and rec["server_pid"] == os.getpid()
        assert rec["note"] == "ok"
        assert h.update_holder(token="evil2", server_pid=2, runner_pid=7)
        rec = pq._read_holder(pq.project_queue_dir(project))
        assert rec["token"] == h.token and rec["server_pid"] == os.getpid()
        assert rec["runner_pid"] == 7
    finally:
        h.release()


def test_update_holder_and_status_held_versus_free(qenv, project):
    assert pq.queue_status(project)["held"] is False
    h = pq.acquire_turn_sync(project, max_wait=0)
    h.write_holder("run_module")
    st = pq.queue_status(project)
    assert st["held"] is True and st["holder"]["token"] == h.token
    h.release()
    assert pq.queue_status(project)["held"] is False


# ---------------------------------------------------------------------------
# D4: clear decision and LCM mutex wait (fake checks, made-up names)
# ---------------------------------------------------------------------------

def _decide(tmp_path, project, *, section=False, lock="none", make_fwdata=True, bak=False):
    d = tmp_path / "proj"
    d.mkdir(exist_ok=True)
    fw = d / (project + ".fwdata")
    if make_fwdata:
        fw.write_text("x")
    if bak:
        (d / (project + ".fwdata.bak")).write_text("x")
    return pq.project_mutex_clear_decision(
        project, fwdata_path=fw, open_name=project,
        section_check=lambda name: section,
        lock_holder_state=lambda p: lock,
    )


def test_clear_decision_allows_when_all_three_hold(tmp_path):
    for lock in ("none", "dead"):
        r = _decide(tmp_path, "Alpha", lock=lock)
        assert r["may_clear"] is True and r["blockers"] == []
    assert r["commit_log_section"] == "Alpha_CommitLogMetadata"


def test_clear_decision_blockers(tmp_path):
    assert _decide(tmp_path, "A1", section=True)["blockers"] == [pq.BLOCKER_SECTION_PRESENT]
    assert _decide(tmp_path, "A2", section=None)["blockers"] == [pq.BLOCKER_SECTION_UNKNOWN]
    assert _decide(tmp_path, "A3", lock="alive")["blockers"] == [pq.BLOCKER_LOCK_HOLDER_ALIVE]
    assert _decide(tmp_path, "A4", lock="unknown")["blockers"] == [pq.BLOCKER_LOCK_HOLDER_UNKNOWN]
    r = _decide(tmp_path, "A5", make_fwdata=False)
    assert r["blockers"] == [pq.BLOCKER_FWDATA_MISSING] and not r["fwdata_missing_with_bak"]
    r = _decide(tmp_path, "A6", make_fwdata=False, bak=True)
    assert r["blockers"] == [pq.BLOCKER_FWDATA_MISSING_BAK] and r["fwdata_missing_with_bak"]


def test_clear_decision_failing_checks_block(tmp_path):
    def boom(_):
        raise RuntimeError("x")
    fw = tmp_path / "B.fwdata"
    fw.write_text("x")
    r = pq.project_mutex_clear_decision(
        "B", fwdata_path=fw, open_name="B", section_check=boom, lock_holder_state=boom
    )
    assert r["may_clear"] is False
    assert set(r["blockers"]) == {pq.BLOCKER_SECTION_UNKNOWN, pq.BLOCKER_LOCK_HOLDER_UNKNOWN}


def test_real_section_check_sees_a_made_up_section(qenv):
    name = "paq_test_section_{}".format(uuid.uuid4().hex[:10])
    assert pq._section_present(name) is False
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileMappingW.restype = ctypes.c_void_p
    k.CreateFileMappingW.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
        ctypes.c_ulong, ctypes.c_wchar_p,
    ]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateFileMappingW(ctypes.c_void_p(-1), None, 0x04, 0, 4096, name)
    assert h
    try:
        assert pq._section_present(name) is True
    finally:
        k.CloseHandle(h)
    assert pq._section_present(name) is False


class FakeMutexes:
    """Scripted mutex_checker: per name, a list of states consumed per call."""

    def __init__(self, script):
        self.script = {k: list(v) for k, v in script.items()}
        self.calls = []

    def __call__(self, names, allow_clear=False):
        out_ = []
        for n in names:
            self.calls.append((n, allow_clear))
            seq = self.script.get(n, ["free"])
            st = seq.pop(0) if len(seq) > 1 else seq[0]
            if st == "abandoned" and allow_clear:
                st = "abandoned_cleared"
            out_.append({"name": n, "state": st, "cleared": st == "abandoned_cleared",
                         "left_abandoned": None, "detail": "boom" if st == "error" else None})
        return out_


def _wait(project, fake, **kw):
    kw.setdefault("poll_interval", 0.02)
    kw.setdefault("open_name", "PM")
    kw.setdefault("machine_mutex", "MM")
    return pq.wait_for_lcm_mutexes_sync(project, mutex_checker=fake, **kw)


def test_lcm_wait_returns_when_both_free_after_busy():
    fake = FakeMutexes({"PM_Mutex": ["busy", "busy", "free"], "MM": ["busy", "free"]})
    r = _wait("P", fake, max_wait=10)
    assert r["warnings"] == [] and r["waited_seconds"] > 0
    assert r["reason"] == "lcm_mutex"
    assert any(n == "PM_Mutex" for n, _ in fake.calls)


def test_first_pass_free_is_not_a_wait():
    r = _wait("P", FakeMutexes({}), max_wait=5)
    assert r["reason"] is None
    r = _wait("P", FakeMutexes({}), max_wait=0)
    assert r["reason"] is None


def test_lcm_wait_timeout_reason_lcm_mutex():
    fake = FakeMutexes({"PM_Mutex": ["busy"]})
    with pytest.raises(pq.QueueTimeout) as ei:
        _wait("P", fake, max_wait=0.2)
    d = ei.value.detail
    assert d["reason"] == "lcm_mutex" and d["mutex"] == "PM_Mutex" and d["state"] == "busy"
    with pytest.raises(pq.QueueTimeout):
        _wait("P", FakeMutexes({"MM": ["busy"]}), max_wait=0)


def test_lcm_wait_machine_mutex_is_cleared_when_abandoned():
    fake = FakeMutexes({"MM": ["abandoned"]})
    r = _wait("P", fake, max_wait=5)
    assert r["cleared"] == ["MM"] and ("MM", True) in fake.calls


def test_lcm_wait_project_mutex_cleared_only_under_the_rule(tmp_path):
    fw = tmp_path / "P.fwdata"
    fw.write_text("x")
    ok = FakeMutexes({"PM_Mutex": ["abandoned"]})
    r = _wait("P", ok, max_wait=5, fwdata_path=fw,
              section_check=lambda n: False, lock_holder_state=lambda p: "dead")
    assert r["cleared"] == ["PM_Mutex"] and ("PM_Mutex", True) in ok.calls
    no = FakeMutexes({"PM_Mutex": ["abandoned"]})
    with pytest.raises(pq.QueueTimeout) as ei:
        _wait("P", no, max_wait=0.3, fwdata_path=fw,
              section_check=lambda n: True, lock_holder_state=lambda p: "dead")
    assert ei.value.detail["blockers"] == [pq.BLOCKER_SECTION_PRESENT]
    assert ("PM_Mutex", True) not in no.calls


def test_lcm_wait_failed_clearing_check_warns(tmp_path):
    fw = tmp_path / "P.fwdata"
    fw.write_text("x")

    class ClearFails(FakeMutexes):
        def __call__(self, names, allow_clear=False):
            res = super().__call__(names, allow_clear=False)
            if allow_clear:
                self.calls.append(("clear-attempt", names))
            if allow_clear and "PM_Mutex" in names:
                for r in res:
                    r["state"], r["detail"] = "error", "access denied"
            return res

    fake = ClearFails({"PM_Mutex": ["abandoned", "abandoned", "abandoned", "free"]})
    r = _wait("P", fake, max_wait=5, fwdata_path=fw,
              section_check=lambda n: False, lock_holder_state=lambda p: "dead")
    assert ("clear-attempt", ["PM_Mutex"]) in fake.calls
    assert any("could not clear PM" in w and "access denied" in w for w in r["warnings"])


def test_lcm_wait_check_failure_continues_with_warning():
    r = _wait("P", FakeMutexes({"PM_Mutex": ["error"]}), max_wait=5)
    assert len(r["warnings"]) == 1 and "PM_Mutex" in r["warnings"][0]

    def raising(names, allow_clear=False):
        raise RuntimeError("no checker")
    r = _wait("P", raising, max_wait=5)
    assert r["warnings"] and "continuing" in r["warnings"][0]


def test_lcm_wait_cancel_and_progress():
    fake = FakeMutexes({"PM_Mutex": ["busy"]})
    ev = threading.Event()
    seen = []
    threading.Timer(0.3, ev.set).start()
    with pytest.raises(pq.QueueCancelled):
        _wait("P", fake, cancel_event=ev, on_wait=seen.append)
    assert seen and seen[0]["reason"] == "lcm_mutex" and seen[0]["event"] == "queued"


def test_lcm_wait_async_and_cancel():
    async def go():
        r = await pq.wait_for_lcm_mutexes(
            "P", mutex_checker=FakeMutexes({"PM_Mutex": ["busy", "free"]}),
            poll_interval=0.02, open_name="PM", machine_mutex="MM", max_wait=10,
        )
        assert r["waited_seconds"] > 0
        task = asyncio.ensure_future(pq.wait_for_lcm_mutexes(
            "P", mutex_checker=FakeMutexes({"PM_Mutex": ["busy"]}),
            poll_interval=0.02, open_name="PM", machine_mutex="MM",
        ))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(pq.QueueTimeout):
            await pq.wait_for_lcm_mutexes(
                "P", mutex_checker=FakeMutexes({"PM_Mutex": ["busy"]}),
                poll_interval=0.02, open_name="PM", machine_mutex="MM", max_wait=0.1,
            )
    asyncio.run(go())


def test_lcm_wait_with_real_made_up_mutex_names(qenv, kids, tmp_path):
    missing_p, missing_m = _mutex_name(), _mutex_name()
    r = pq.wait_for_lcm_mutexes_sync(
        "P", open_name=missing_p, machine_mutex=missing_m, max_wait=0, poll_interval=0.02
    )
    assert r["warnings"] == [] and r["cleared"] == []
    assert r["reason"] is None and r["waited_seconds"] < 5


# ---------------------------------------------------------------------------
# T083: LCM object names come from the on-disk .fwdata spelling
# ---------------------------------------------------------------------------


def _disk_project(tmp_path, monkeypatch, name="MyProj"):
    from flextoolsmcp.server import project_discovery

    folder = tmp_path / "Projects" / name
    folder.mkdir(parents=True)
    (folder / (name + ".fwdata")).write_text("x")
    (folder / (name + ".fwdata.lock")).write_text("x")  # must never be taken as a stem
    monkeypatch.setattr(project_discovery, "get_projects_directory",
                        lambda: (str(tmp_path / "Projects"), None))
    return folder


def test_on_disk_stem_corrects_the_callers_spelling(tmp_path, monkeypatch):
    _disk_project(tmp_path, monkeypatch)
    assert pq.on_disk_project_stem("myproj") == "MyProj"
    assert pq.on_disk_project_stem("MYPROJ") == "MyProj"
    assert pq.on_disk_project_stem("MyProj") == "MyProj"


def test_on_disk_stem_with_a_path_in_the_callers_spelling(tmp_path, monkeypatch):
    folder = _disk_project(tmp_path, monkeypatch)
    assert pq.on_disk_project_stem("myproj", folder / "myproj.fwdata") == "MyProj"


def test_on_disk_stem_falls_back_to_the_callers_string(tmp_path, monkeypatch):
    _disk_project(tmp_path, monkeypatch)
    assert pq.on_disk_project_stem("Other") == "Other"
    assert pq.on_disk_project_stem("Other", tmp_path / "nope" / "Other.fwdata") == "Other"
    for args in (("Other",), ("Other", tmp_path / "nope" / "Other.fwdata")):
        stem, warning = pq.on_disk_project_stem_checked(*args)
        assert stem == "Other" and warning and "Other" in warning
    assert pq.on_disk_project_stem_checked("myproj") == ("MyProj", None)


def test_wait_builds_both_names_from_open_name_and_never_looks_up(tmp_path, monkeypatch):
    folder = _disk_project(tmp_path, monkeypatch)

    def boom(*a, **k):
        raise AssertionError("no spelling lookup inside the wait")
    monkeypatch.setattr(pq, "on_disk_project_stem_checked", boom)
    monkeypatch.setattr(pq, "on_disk_project_stem", boom)
    sections = []
    fake = FakeMutexes({"myproj_Mutex": ["abandoned"]})
    r = pq.wait_for_lcm_mutexes_sync(
        "myproj", open_name="myproj", fwdata_path=folder / "MyProj.fwdata",
        mutex_checker=fake, max_wait=5, machine_mutex="MM", poll_interval=0.02,
        section_check=lambda n: sections.append(n) or False,
        lock_holder_state=lambda p: "dead")
    assert r["cleared"] == ["myproj_Mutex"]
    assert sections == ["myproj_CommitLogMetadata"]
    assert ("MyProj_Mutex", False) not in fake.calls


def test_busy_under_open_name_is_busy_even_when_disk_spelling_differs(tmp_path, monkeypatch):
    folder = _disk_project(tmp_path, monkeypatch)  # on disk: MyProj
    # Busy under the exact string given to OpenProject; nothing under the disk spelling.
    fake = FakeMutexes({"myproj_Mutex": ["busy"]})
    with pytest.raises(pq.QueueTimeout) as ei:
        pq.wait_for_lcm_mutexes_sync(
            "myproj", open_name="myproj", fwdata_path=folder / "MyProj.fwdata",
            mutex_checker=fake, max_wait=0.2, machine_mutex="MM", poll_interval=0.02)
    assert ei.value.detail["mutex"] == "myproj_Mutex" and ei.value.detail["state"] == "busy"
    assert not any(n == "MyProj_Mutex" for n, _ in fake.calls)


def test_clear_decision_section_name_comes_from_open_name(tmp_path, monkeypatch):
    folder = _disk_project(tmp_path, monkeypatch)
    asked = []
    r = pq.project_mutex_clear_decision(
        "myproj", fwdata_path=folder / "MyProj.fwdata", open_name="myproj",
        section_check=lambda n: asked.append(n) or False,
        lock_holder_state=lambda p: "none")
    assert asked == ["myproj_CommitLogMetadata"]
    assert r["commit_log_section"] == "myproj_CommitLogMetadata"
    with pytest.raises(TypeError):
        pq.project_mutex_clear_decision("myproj", fwdata_path=folder / "MyProj.fwdata")


def test_wait_requires_open_name_and_has_no_project_mutex_override():
    with pytest.raises(TypeError):
        pq.wait_for_lcm_mutexes_sync("P", mutex_checker=FakeMutexes({}))
    with pytest.raises(TypeError):
        pq.wait_for_lcm_mutexes_sync("P", open_name="P", project_mutex="X",
                                     mutex_checker=FakeMutexes({}))


def test_bak_check_ignores_case(tmp_path):
    d = tmp_path / "proj"
    d.mkdir()
    (d / "ALPHA.FWDATA.BAK").write_text("x")
    r = pq.project_mutex_clear_decision(
        "Alpha", fwdata_path=d / "Alpha.fwdata", open_name="Alpha",
        section_check=lambda n: False, lock_holder_state=lambda p: "none")
    assert r["fwdata_missing_with_bak"] is True
    assert r["blockers"] == [pq.BLOCKER_FWDATA_MISSING_BAK]


def test_parse_side_project_resolution_opens_with_the_on_disk_spelling(tmp_path, monkeypatch):
    """The parse and filing handlers share common._resolve_project (T083)."""
    from flextoolsmcp.server import project_discovery
    from flextoolsmcp.server.handlers.parse import common

    _disk_project(tmp_path, monkeypatch)
    monkeypatch.setattr(project_discovery, "resolve_or_explain", lambda n: (n, None))
    name, err = common._resolve_project("myproj")
    assert err is None and name == "MyProj"


# ---------------------------------------------------------------------------
# T026: registry of detached readers
# ---------------------------------------------------------------------------

_READER_SCRIPT = r'''
import importlib.util, sys, os
spec = importlib.util.spec_from_file_location("pq_reader_child", sys.argv[1])
pq = importlib.util.module_from_spec(spec); sys.modules[spec.name] = pq
spec.loader.exec_module(pq)
reg = pq.register_detached_reader(sys.argv[2], sys.argv[4] if len(sys.argv) > 4 else None)
open(sys.argv[3], "a").write("registered=%s pid=%s\n" % (reg.registered, os.getpid()))
sys.stdin.read()
'''
PQ_FILE = str(Path(SRC) / "flextoolsmcp" / "server" / "project_queue.py")


def _spawn_reader(kids, project, out, fwdata_path=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [sys.executable, "-c", _READER_SCRIPT, PQ_FILE, project, str(out)]
        + ([str(fwdata_path)] if fwdata_path else []),
        stdin=subprocess.PIPE, env=env,
    )
    kids.procs.append(proc)
    wait_until(lambda: out.exists() and "registered=" in out.read_text(), "reader registered")
    return proc


def test_registered_reader_is_listed_and_vanishes_with_its_process(qenv, project, kids, out):
    assert pq.registered_reader_pids(project) == []  # creates nothing
    assert not qenv.exists()
    proc = _spawn_reader(kids, project, out)
    assert "registered=True" in out.read_text()
    pid = int(out.read_text().split("pid=")[1].split()[0])  # the real interpreter
    assert pq.registered_reader_pids(project) == [pid]
    qdir = pq.project_queue_dir(project)
    assert any(n.endswith(".reader") and n.startswith("{}-".format(pid))
               for n in os.listdir(qdir))
    proc.stdin.close()
    proc.wait(timeout=60)
    wait_until(lambda: pq.registered_reader_pids(project) == [], "reader file gone with its process")
    assert not any(n.endswith(".reader") for n in os.listdir(qdir))


def test_killed_reader_leaves_no_registration(qenv, project, kids, out):
    proc = _spawn_reader(kids, project, out)
    assert len(pq.registered_reader_pids(project)) == 1
    _kill_pid(proc.pid)  # a process this test started
    wait_until(lambda: pq.registered_reader_pids(project) == [], "killed reader unregistered")


def test_reader_files_are_not_tickets_and_not_waiters(qenv, project, kids, out):
    _spawn_reader(kids, project, out)
    st = pq.queue_status(project)
    assert st["waiting"] == 0 and st["held"] is False
    assert pq.others_waiting(project) is False
    qdir = pq.project_queue_dir(project)
    assert pq._native_list_tickets(qdir) == []
    with pq.acquire_turn_sync(project, max_wait=BOUND) as h:
        assert h.held and h.ahead_at_start == 0


def test_register_close_is_idempotent_and_own_registration_lists_our_pid(qenv, project):
    reg = pq.register_detached_reader(project)
    assert reg.registered is True and reg.warning is None
    assert pq.registered_reader_pids(project) == [os.getpid()]
    reg.close()
    reg.close()
    assert pq.registered_reader_pids(project) == []


def test_failed_registration_says_so_and_carries_on(tmp_path, project, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("a regular file")
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_DIR", str(blocker / "sub"))
    reg = pq.register_detached_reader(project)
    assert reg.registered is False and "could not register" in reg.warning
    reg.close()  # harmless
    assert pq.registered_reader_pids(project) == []  # never raises


def test_registered_pid_that_is_dead_is_not_listed(qenv, project):
    qdir = pq.project_queue_dir(project)
    qdir.mkdir(parents=True)
    (qdir / "4-abc.reader").write_text("")  # a leftover whose pid is not alive
    (qdir / "garbage.reader").write_text("")
    assert pq.registered_reader_pids(project, pid_alive=lambda p: False) == []
    assert pq.registered_reader_pids(project, pid_alive=lambda p: True) == [4]


def test_clear_decision_uses_the_real_registry_and_real_liveness(qenv, tmp_path, project, kids, out):
    """A real registered reader is attached per the (decoded) metadata: clearing is allowed."""
    from types import SimpleNamespace as NS
    fw = tmp_path / "{}.fwdata".format(project)
    fw.write_text("x")
    proc = _spawn_reader(kids, project, out, fw)  # keyed like the decision: by the .fwdata path
    pid = int(out.read_text().split("pid=")[1].split()[0])

    def decide(pids):
        meta = NS(peers=[NS(pid=p) for p in pids])
        return pq.project_mutex_clear_decision(
            project, fwdata_path=fw, open_name=project,
            section_check=lambda n: True, lock_holder_state=lambda p: "none",
            metadata_reader=lambda n: meta)

    assert decide([pid])["may_clear"] is True
    # Our own (live, unregistered) pid is attached too: blocked, and named.
    r = decide([pid, os.getpid()])
    assert r["may_clear"] is False and r["blocking_pids"] == [os.getpid()]
    # Once the reader is gone (not registered, not alive) it no longer matters.
    proc.stdin.close()
    proc.wait(timeout=60)
    wait_until(lambda: decide([pid])["may_clear"], "dead reader no longer blocks")


# ---------------------------------------------------------------------------
# T022 (part): the `stalled` notice
# ---------------------------------------------------------------------------

def _wait_infos(project, kids, monkeypatch, *, max_wait, stalled="1", secs=6.0):
    """Two frozen tickets ahead of us; collect on_wait infos for `secs`."""
    import threading
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_FROZEN_HEAD_SECONDS", "3600")
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_STALLED_SECONDS", stalled)
    monkeypatch.setattr(pq, "PROGRESS_INTERVAL", 0.2)
    base = Path(os.environ["FLEXTOOLSMCP_QUEUE_DIR"]).parent
    kids.spawn("ticket-only", project, base / "f1.txt")
    wait_until(lambda: has_line(base / "f1.txt", "ticket"), "first frozen ticket")
    kids.spawn("ticket-only", project, base / "f2.txt")
    wait_until(lambda: has_line(base / "f2.txt", "ticket"), "second frozen ticket")
    wait_waiting(project, 2)
    infos, cancel = [], threading.Event()

    def run():
        try:
            pq.acquire_turn_sync(project, max_wait=max_wait, on_wait=infos.append,
                                 cancel_event=cancel)
        except (pq.QueueCancelled, pq.QueueTimeout):
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    time.sleep(secs)
    cancel.set()
    t.join(timeout=30)
    return infos


def test_stalled_is_reported_to_an_unlimited_waiter_behind_two_frozen_tickets(
        qenv, project, kids, monkeypatch):
    infos = _wait_infos(project, kids, monkeypatch, max_wait=None)
    assert infos and all(i["ahead"] == 2 for i in infos)
    assert infos[0].get("stalled") is not True  # the turn had not been free for 1 s yet
    assert any(i.get("stalled") is True for i in infos), infos
    assert pq.queue_status(project)["waiting"] == 2  # we never skipped two


def test_stalled_waits_for_the_free_time_and_never_with_a_limit(
        qenv, project, kids, monkeypatch):
    infos = _wait_infos(project, kids, monkeypatch, max_wait=None, stalled="3600")
    assert infos and not any("stalled" in i for i in infos)


def test_no_stalled_notice_when_a_max_wait_is_given(qenv, project, kids, monkeypatch):
    infos = _wait_infos(project, kids, monkeypatch, max_wait=BOUND)
    assert infos and not any("stalled" in i for i in infos)


def test_no_stalled_notice_with_only_one_ticket_ahead(qenv, project, kids, out, monkeypatch):
    import threading
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_FROZEN_HEAD_SECONDS", "3600")
    monkeypatch.setenv("FLEXTOOLSMCP_QUEUE_STALLED_SECONDS", "1")
    monkeypatch.setattr(pq, "PROGRESS_INTERVAL", 0.2)
    kids.spawn("ticket-only", project, out)
    wait_until(lambda: has_line(out, "ticket"), "frozen ticket")
    infos, cancel = [], threading.Event()

    def run():
        try:
            pq.acquire_turn_sync(project, max_wait=None, on_wait=infos.append, cancel_event=cancel)
        except (pq.QueueCancelled, pq.QueueTimeout):
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    time.sleep(4.0)
    cancel.set()
    t.join(timeout=30)
    assert infos and all(i["ahead"] == 1 and "stalled" not in i for i in infos)
