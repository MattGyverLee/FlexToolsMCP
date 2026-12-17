"""run_module and the grammar scan take the per-project turn (T011, T012, T013, T015,
T016, T018) -- project-access-queue, #499, design D2-D5.

Mock tests only: made-up project names, a fake runner (no FieldWorks), the queue
in a temp directory (conftest sets FLEXTOOLSMCP_QUEUE_DIR for the suite; each
test here points it somewhere of its own). Two-process tests start real python
children that call ``handle_run_module`` with a fake runner script; each child
is waited for by the test that started it.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import textwrap
import time
import uuid
from pathlib import Path

import pytest

from flextoolsmcp.server import project_queue as pq
from flextoolsmcp.server import project_turn as pt
from flextoolsmcp.server import runner_detach
from flextoolsmcp.server import subprocess_helpers as sh
from flextoolsmcp.server import write_ladder
from flextoolsmcp.server.handlers import execution as execution_mod
from flextoolsmcp.server.handlers import runner_output

from test_issue96_teardown_visibility import _stub_env  # noqa: E402

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
BOUND = 90

READ = "report.Info('hi')\n"
WRITE = "if modifyAllowed:\n    project.LexEntry.Create(x)\n"
OK_STDOUT = "===FLEXTOOLS_RESULT_JSON===" + json.dumps(
    {"success": True, "summary": {"info_count": 0, "warning_count": 0, "error_count": 0},
     "messages": []})


@pytest.fixture
def qenv(tmp_path, monkeypatch):
    monkeypatch.setenv(pq.ENV_QUEUE_DIR, str(tmp_path / "queue"))
    monkeypatch.delenv(pq.ENV_QUEUE_SWITCH, raising=False)
    return tmp_path


@pytest.fixture
def project():
    return "PaqRun_{}".format(uuid.uuid4().hex[:10])


class FakeLock:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class Calls:
    """Counts calls; ``boom`` makes it fail the test when called."""

    def __init__(self, result=None, boom=False):
        self.result, self.boom, self.calls = result, boom, 0

    def __call__(self, *a, **k):
        self.calls += 1
        if self.boom:
            raise AssertionError("must not be called")
        return self.result


class Runner:
    """Fake run_script_async: records what the turn looked like while it 'ran'."""

    def __init__(self, project, stdout=OK_STDOUT, timeout=False, sleep=0.0):
        self.project, self.stdout, self.timeout, self.sleep = project, stdout, timeout, sleep
        self.calls = 0
        self.timeout_seconds = None
        self.held_during = None
        self.opts = None

    async def __call__(self, path, timeout_seconds=None):
        self.calls += 1
        self.timeout_seconds = timeout_seconds
        self.held_during = pq.queue_status(self.project)["held"]
        self.opts = sh._LAUNCH_OPTIONS.get()
        if self.sleep:
            await asyncio.sleep(self.sleep)
        return {"stdout": self.stdout, "stderr": "", "timeout": self.timeout, "returncode": 0}


def setup(monkeypatch, tmp_path, project, runner=None, backup=None):
    _stub_env(monkeypatch, tmp_path)
    monkeypatch.setattr(execution_mod, "get_project_write_lock", lambda name: FakeLock())
    monkeypatch.setattr(
        execution_mod, "perform_pre_write_backup",
        lambda name, **k: {"path": None, "created": False,
                           "skipped_reason": "backup_before_write=false"})
    runner = runner or Runner(project)
    monkeypatch.setattr(execution_mod, "run_script_async", runner)
    return runner


def args_for(project, code=READ, *, write=False, confirmed=None, **extra):
    a = {"code": code, "project_name": project, "write_enabled": write,
         "confirmed": write if confirmed is None else confirmed,
         "skip_api_check": True, "skip_module_check": True}
    a.update(extra)
    return a


def call(args):
    content = asyncio.run(execution_mod.handle_run_module(args))
    return json.loads(content[0].text)


def hold_turn(project, **kw):
    return asyncio.run(pq.acquire_turn(project, max_wait=5, **kw))


def held(project):
    return pq.queue_status(project)["held"]


def no_writes_committed(payload):
    assert "writes_committed" not in payload
    assert "writes_committed" not in (payload.get("error") or {}) if isinstance(
        payload.get("error"), dict) else True


# ---------------------------------------------------------------------------
# P2-2: project_busy never gets writes_committed
# ---------------------------------------------------------------------------

def test_apply_write_status_leaves_project_busy_alone():
    payload = {"success": False, "error_code": "project_busy"}
    out = runner_output.apply_write_status(payload, True, None, next_steps_key="next_steps")
    assert out is payload
    assert "writes_committed" not in payload and "next_steps" not in payload
    # An ordinary failed write is still stamped (the exemption is only project_busy).
    other = runner_output.apply_write_status({"success": False}, True, None)
    assert "writes_committed" in other


# ---------------------------------------------------------------------------
# P2-1: a second launch of a write in one scope fails, it does not run without the turn
# ---------------------------------------------------------------------------

def test_second_write_launch_in_one_scope_is_refused(qenv, project):
    async def scenario():
        turn = await pt.acquire_project_turn(
            project, open_name=project, kind="run_module", op_id="o", write=True, max_wait=5)
        try:
            with turn.launch_scope() as opts:
                assert opts.inherit_turn is True
                turn.release()  # what run_script_async does when it returns
                with pytest.raises(pt.TurnReleasedError):
                    turn.launch_options()
            with pytest.raises(pt.TurnReleasedError):
                with turn.launch_scope():
                    pass
        finally:
            turn.release()

    asyncio.run(scenario())


def test_a_read_or_unqueued_run_can_always_build_options(qenv, project, monkeypatch):
    async def scenario():
        turn = await pt.acquire_project_turn(
            project, open_name=project, kind="run_module", op_id="o", write=False, max_wait=5)
        turn.release()
        assert turn.launch_options().turn is None  # nothing to hand over; reads go on
        monkeypatch.setenv(pq.ENV_QUEUE_SWITCH, "off")
        off = await pt.acquire_project_turn(
            project, open_name=project, kind="run_module", op_id="o", write=True, max_wait=5)
        assert off.launch_options().turn is None  # queue off: no turn was ever held

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# A confirmed write that cannot get the turn / the mutex: nothing run, nothing written
# ---------------------------------------------------------------------------

def assert_nothing_ran(runner, backup, payload):
    assert payload["error_code"] == "project_busy"
    no_writes_committed(payload)
    assert "next_steps" in payload and payload["retryable"] is True
    assert "nothing was changed" in payload["message"].lower()
    assert "nothing was run" in payload["message"].lower()
    assert runner.calls == 0 and backup.calls == 0


def test_confirmed_write_times_out_in_the_queue(qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    backup = Calls(boom=True)
    monkeypatch.setattr(write_ladder, "take_backup", backup)
    monkeypatch.setattr(execution_mod, "perform_pre_write_backup", backup)
    other = hold_turn(project)
    try:
        t0 = time.monotonic()
        payload = call(args_for(project, WRITE, write=True, queue_timeout_seconds=1))
        assert time.monotonic() - t0 < 30
    finally:
        other.release()
    assert_nothing_ran(runner, backup, payload)
    assert payload["reason"] == "project_turn"
    assert payload["queue"]["reason"] == "project_turn"
    assert payload["queue"]["waited_seconds"] >= 0.9
    assert held(project) is False


def test_confirmed_write_times_out_in_the_mutex_wait(qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    backup = Calls(boom=True)
    monkeypatch.setattr(write_ladder, "take_backup", backup)

    def busy_checker(names, allow_clear=False):
        return [{"name": n, "state": "busy" if n.endswith("_Mutex") else "free",
                 "cleared": False, "left_abandoned": None, "detail": None} for n in names]

    monkeypatch.setattr(pt, "_default_mutex_checker", lambda: busy_checker)
    payload = call(args_for(project, WRITE, write=True, queue_timeout_seconds=1))
    assert_nothing_ran(runner, backup, payload)
    assert payload["reason"] == "lcm_mutex"
    assert payload["queue"]["reason"] == "lcm_mutex"
    assert held(project) is False  # the turn taken first was given back


def test_project_busy_does_not_go_through_assistance_and_is_logged(
        qenv, tmp_path, monkeypatch, project):
    setup(monkeypatch, tmp_path, project)
    monkeypatch.setattr(execution_mod, "_attach_assistance_if_loop", Calls(boom=True))
    rejects = []
    monkeypatch.setattr(execution_mod, "_log_preflight_reject",
                        lambda *a, **k: rejects.append(a[3]))
    other = hold_turn(project)
    try:
        payload = call(args_for(project, READ, queue_timeout_seconds=0))
    finally:
        other.release()
    assert payload["error_code"] == "project_busy" and rejects == ["project_busy"]


def test_stem_warning_is_in_the_busy_result(qenv, tmp_path, monkeypatch, project):
    setup(monkeypatch, tmp_path, project)
    monkeypatch.setattr(project_queue_mod(), "on_disk_project_stem_checked",
                        lambda name, fwdata_path=None: (name, "STEM-UNCONFIRMED-WARNING"))
    other = hold_turn(project)
    try:
        payload = call(args_for(project, READ, queue_timeout_seconds=0))
    finally:
        other.release()
    assert payload["error_code"] == "project_busy"
    assert "STEM-UNCONFIRMED-WARNING" in payload["warnings"]


def project_queue_mod():
    return execution_mod.project_queue


# ---------------------------------------------------------------------------
# open_name: where the unconfirmed spelling warning goes, and what the runner opens
# ---------------------------------------------------------------------------

def test_unconfirmed_spelling_warning_is_in_the_run_result(qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    monkeypatch.setattr(project_queue_mod(), "on_disk_project_stem_checked",
                        lambda name, fwdata_path=None: (name, "STEM-UNCONFIRMED-WARNING"))
    payload = call(args_for(project, READ))
    assert payload["success"] is True and runner.calls == 1
    assert "STEM-UNCONFIRMED-WARNING" in payload["warnings"]


def test_runner_opens_with_open_name_and_everything_else_keeps_the_project_name(
        qenv, tmp_path, monkeypatch, project):
    scripts = []

    class Capture(Runner):
        async def __call__(self, path, timeout_seconds=None):
            scripts.append(Path(path).read_text(encoding="utf-8"))
            return await super().__call__(path, timeout_seconds)

    setup(monkeypatch, tmp_path, project, runner=Capture(project))
    seen = {}
    monkeypatch.setattr(project_queue_mod(), "on_disk_project_stem_checked",
                        lambda name, fwdata_path=None: ("DiskSpelling_" + name, None))
    real_acquire = pt.acquire_project_turn

    async def spy(proj, **kw):
        seen["acquire"] = (proj, kw["open_name"])
        return await real_acquire(proj, **kw)

    monkeypatch.setattr(pt, "acquire_project_turn", spy)
    probed = []
    real_probe = write_ladder.probe_write_access
    monkeypatch.setattr(write_ladder, "probe_write_access",
                        lambda name: probed.append(name) or real_probe(name))
    payload = call(args_for(project, READ))
    assert payload["success"] is True
    assert "PROJECT_NAME = 'DiskSpelling_{}'".format(project) in scripts[0]
    assert seen["acquire"] == (project, "DiskSpelling_" + project)
    assert probed == [project]  # the probe keeps the project name


# ---------------------------------------------------------------------------
# Queue time is not run time
# ---------------------------------------------------------------------------

def test_queue_time_is_not_counted_in_timeout_seconds_and_shows_in_queue(
        qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    other = hold_turn(project)
    import threading
    threading.Timer(1.5, other.release).start()
    payload = call(args_for(project, READ, timeout_seconds=10, queue_timeout_seconds=30))
    assert payload["success"] is True
    assert runner.timeout_seconds == 10  # untouched by the 1.5 s spent queued
    q = payload["queue"]
    assert q["waited_seconds"] >= 1.2 and q["reason"] == "project_turn"
    assert q["ahead_at_start"] >= 0


def test_a_timeout_result_that_waited_carries_queue(qenv, tmp_path, monkeypatch, project):
    setup(monkeypatch, tmp_path, project, runner=Runner(project, timeout=True))
    other = hold_turn(project)
    import threading
    threading.Timer(1.0, other.release).start()
    payload = call(args_for(project, READ, timeout_seconds=10, queue_timeout_seconds=30))
    assert payload["error_type"] == "Timeout"
    assert payload["queue"]["waited_seconds"] >= 0.8


def test_a_result_that_did_not_wait_has_no_queue_key(qenv, tmp_path, monkeypatch, project):
    setup(monkeypatch, tmp_path, project)
    payload = call(args_for(project, READ))
    assert payload["success"] is True and "queue" not in payload


# ---------------------------------------------------------------------------
# Cancelling a queued call
# ---------------------------------------------------------------------------

def test_cancelling_a_queued_call_drops_its_ticket_and_launches_nothing(
        qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    backup = Calls(boom=True)
    monkeypatch.setattr(write_ladder, "take_backup", backup)

    async def scenario():
        other = await pq.acquire_turn(project, max_wait=5)
        task = asyncio.ensure_future(execution_mod.handle_run_module(
            args_for(project, WRITE, write=True, queue_timeout_seconds=60)))
        end = time.monotonic() + BOUND
        while pq.queue_status(project)["waiting"] < 1:
            assert time.monotonic() < end, "never queued"
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        waiting = pq.queue_status(project)["waiting"]
        other.release()
        return waiting, held(project)

    waiting, still_held = asyncio.run(scenario())
    assert waiting == 0 and still_held is False
    assert runner.calls == 0 and backup.calls == 0


# ---------------------------------------------------------------------------
# QueueError
# ---------------------------------------------------------------------------

def test_queue_error_for_a_read_goes_ahead_with_a_warning(qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)

    async def broken(*a, **k):
        raise pq.QueueError("disk on fire")

    monkeypatch.setattr(pq, "acquire_turn", broken)
    payload = call(args_for(project, READ))
    assert payload["success"] is True and runner.calls == 1
    assert any("project queue failed" in w and "disk on fire" in w for w in payload["warnings"])


def test_queue_error_for_a_write_is_project_busy_queue_error(qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    backup = Calls(boom=True)
    monkeypatch.setattr(write_ladder, "take_backup", backup)

    async def broken(*a, **k):
        raise pq.QueueError("disk on fire")

    monkeypatch.setattr(pq, "acquire_turn", broken)
    payload = call(args_for(project, WRITE, write=True))
    assert_nothing_ran(runner, backup, payload)
    assert payload["reason"] == "queue_error"


# ---------------------------------------------------------------------------
# "Write" is write_enabled, not needs_lock
# ---------------------------------------------------------------------------

def test_write_enabled_script_that_certifies_read_only_keeps_the_turn(
        qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    payload = call(args_for(project, READ, write=True))  # no mutation found, still write-enabled
    assert payload["success"] is True
    assert runner.held_during is True
    assert runner.opts is not None and runner.opts.inherit_turn is True
    assert runner.opts.marker_path is None  # a write never detaches
    assert held(project) is False  # released when the run returned


def test_a_read_run_gets_a_marker_and_does_not_inherit(qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    call(args_for(project, READ))
    assert runner.held_during is True
    assert runner.opts.inherit_turn is False and runner.opts.marker_path
    assert held(project) is False


def test_exactly_one_launch_per_run(qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    call(args_for(project, WRITE, write=True))
    assert runner.calls == 1


# ---------------------------------------------------------------------------
# Refusals: no waiting for an unconfirmed write, and the turn is free afterwards
# ---------------------------------------------------------------------------

def test_unconfirmed_write_does_not_wait(qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    other = hold_turn(project)
    try:
        t0 = time.monotonic()
        payload = call(args_for(project, WRITE, write=True, confirmed=False,
                                queue_timeout_seconds=60))
        elapsed = time.monotonic() - t0
    finally:
        other.release()
    assert payload["error_code"] == "confirmation_required"
    assert elapsed < 20 and runner.calls == 0
    assert "queue" not in payload


def refused_decision(project):
    return write_ladder.AccessDecision(
        project_name=project, access=object(), verdict="open_exclusive",
        refusal={"guidance": "Close FieldWorks.", "lock_file_path": None,
                 "verdict": "open_exclusive", "sharing_enabled": False,
                 "holder_pid": 1, "holder_process": "FieldWorks", "remedy": "Close FieldWorks."},
        advisory=None)


@pytest.mark.parametrize("kind", [
    "confirmation_required", "project_locked", "own_worker_busy", "backup_raises"])
def test_the_turn_is_free_again_after_each_kind_of_refusal(
        qenv, tmp_path, monkeypatch, project, kind):
    runner = setup(monkeypatch, tmp_path, project)
    if kind in ("project_locked", "own_worker_busy"):
        refused = refused_decision(project)
        monkeypatch.setattr(write_ladder, "probe_write_access", lambda name: refused)
    if kind == "own_worker_busy":
        from flextoolsmcp.response_utils import error_response

        async def busy(name, decision, op_id=None):
            return error_response("project_locked", "own worker busy"), decision

        monkeypatch.setattr(execution_mod, "_release_own_worker_or_refuse", busy)
    if kind == "backup_raises":
        monkeypatch.setattr(write_ladder, "take_backup", Calls(boom=True))
    payload = call(args_for(project, WRITE, write=True,
                            confirmed=(kind != "confirmation_required")))
    if kind == "confirmation_required":
        assert payload["error_code"] == "confirmation_required"
    elif kind == "backup_raises":
        assert payload["success"] is False
    else:
        assert payload["error_code"] == "project_locked"
    assert runner.calls == 0
    assert held(project) is False


def test_the_turn_is_released_when_the_call_is_cancelled_mid_run(
        qenv, tmp_path, monkeypatch, project):
    setup(monkeypatch, tmp_path, project, runner=Runner(project, sleep=30))

    async def scenario():
        task = asyncio.ensure_future(execution_mod.handle_run_module(
            args_for(project, WRITE, write=True)))
        end = time.monotonic() + BOUND
        while not held(project):
            assert time.monotonic() < end
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return held(project)

    assert asyncio.run(scenario()) is False


# ---------------------------------------------------------------------------
# validate_only never waits; it reports
# ---------------------------------------------------------------------------

def test_validate_only_reports_queue_status_and_does_not_wait(
        qenv, tmp_path, monkeypatch, project):
    runner = setup(monkeypatch, tmp_path, project)
    other = hold_turn(project)
    try:
        t0 = time.monotonic()
        payload = call(args_for(project, READ, validate_only=True, queue_timeout_seconds=60))
        elapsed = time.monotonic() - t0
    finally:
        other.release()
    assert elapsed < 20 and runner.calls == 0
    assert payload["queue_status"]["held"] is True
    assert "queue" not in payload


# ---------------------------------------------------------------------------
# The embedded detach code
# ---------------------------------------------------------------------------

class FakeProject:
    def __init__(self, cache):
        self.project = cache
        self.closed = 0

    def CloseProject(self):
        self.closed += 1


def fake_cache(storer_name="SharedXMLBackendProvider"):
    storer = type("S", (), {})()
    storer.GetType = lambda: type("T", (), {"Name": storer_name})()
    itype = object()
    asm = type("A", (), {"GetType": staticmethod(lambda n: itype)})()
    cache = type("C", (), {})()
    cache.GetType = lambda: type("CT", (), {"Assembly": asm})()
    cache.ServiceLocator = type("L", (), {
        "GetService": staticmethod(lambda t: storer if t is itype else None)})()
    return cache


def detach_ns(monkeypatch, tmp_path, *, unsaved=False, timer_raises=False, unlock_raises=False):
    ns = {}
    exec(compile(runner_detach.build_detach_source(), "detach_block", "exec"), ns)
    calls = []

    class Manager:
        @property
        def HasUnsavedChanges(self):
            calls.append("HasUnsavedChanges")
            return unsaved

        def StopSaveTimer(self):
            calls.append("StopSaveTimer")
            if timer_raises:
                raise RuntimeError("timer")

    def unlock(cache):
        calls.append("UnlockCurrentProject")
        if unlock_raises:
            raise RuntimeError("unlock")

    ns["_undo_stack_manager"] = lambda cache: Manager()
    ns["_unlock_current_project"] = unlock
    marker = tmp_path / "opened.marker"
    monkeypatch.setenv("FLEXTOOLSMCP_OPENED_MARKER", str(marker))
    return ns, calls, marker


def test_detach_runs_in_the_right_order_and_marks_detached(monkeypatch, tmp_path):
    ns, calls, marker = detach_ns(monkeypatch, tmp_path)
    proj = FakeProject(fake_cache())
    out, detached, outcome, err = ns["_rd_detach_after_open"](proj, lambda: 1 / 0)
    assert calls == ["HasUnsavedChanges", "StopSaveTimer", "UnlockCurrentProject"]
    assert (out, detached, outcome, err) == (proj, True, "detached", None)
    assert marker.read_text() == "detached" and proj.closed == 0


def test_detach_skipped_without_sharing_and_marks_attached(monkeypatch, tmp_path):
    ns, calls, marker = detach_ns(monkeypatch, tmp_path)
    proj = FakeProject(fake_cache("XMLBackendProvider"))
    _, detached, outcome, _ = ns["_rd_detach_after_open"](proj, lambda: 1 / 0)
    assert (detached, outcome, calls) == (False, "not_shared", [])
    assert marker.read_text() == "attached"


def test_detach_skipped_with_unsaved_changes_or_a_failed_timer(monkeypatch, tmp_path):
    ns, calls, marker = detach_ns(monkeypatch, tmp_path, unsaved=True)
    _, detached, outcome, _ = ns["_rd_detach_after_open"](FakeProject(fake_cache()), lambda: 1 / 0)
    assert (detached, outcome, calls) == (False, "unsaved_changes", ["HasUnsavedChanges"])
    assert marker.read_text() == "attached"
    ns, calls, marker = detach_ns(monkeypatch, tmp_path, timer_raises=True)
    _, detached, outcome, _ = ns["_rd_detach_after_open"](FakeProject(fake_cache()), lambda: 1 / 0)
    assert (detached, outcome) == (False, "stop_timer_failed")
    assert marker.read_text() == "attached"


def test_unlock_failed_closes_and_reopens_once_without_detaching(monkeypatch, tmp_path):
    ns, calls, marker = detach_ns(monkeypatch, tmp_path, unlock_raises=True)
    first = FakeProject(fake_cache())
    second = FakeProject(fake_cache())
    reopened = []
    out, detached, outcome, err = ns["_rd_detach_after_open"](
        first, lambda: reopened.append(1) or second)
    assert calls == ["HasUnsavedChanges", "StopSaveTimer", "UnlockCurrentProject"]  # never retried
    assert first.closed == 1 and reopened == [1]
    assert (out, detached, err) == (second, False, None)
    assert marker.read_text() == "attached"


def test_a_failed_reopen_leaves_nothing_open_and_says_so(monkeypatch, tmp_path):
    ns, calls, marker = detach_ns(monkeypatch, tmp_path, unlock_raises=True)

    def reopen():
        raise RuntimeError("locked now")

    out, detached, outcome, err = ns["_rd_detach_after_open"](FakeProject(fake_cache()), reopen)
    assert out is None and detached is False and "locked now" in err


def test_the_block_never_imports_the_server_packages():
    code = textwrap.dedent("""
        import sys
        sys.path.insert(0, {src!r})
        from flextoolsmcp.server import runner_detach
        text = runner_detach.build_detach_source()
        for m in [m for m in sys.modules if m.startswith('flextoolsmcp')]:
            del sys.modules[m]
        ns = {{}}
        exec(compile(text, 'blk', 'exec'), ns)
        print('LEAK' if any(m.startswith('flextoolsmcp') for m in sys.modules) else 'CLEAN')
    """).format(src=str(SRC))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=BOUND, env=child_env())
    assert out.stdout.strip().endswith("CLEAN"), out.stderr


def test_the_block_is_embedded_in_both_runners_and_both_are_valid_python(
        monkeypatch, tmp_path):
    import ast
    scripts = []

    class Capture(Runner):
        async def __call__(self, path, timeout_seconds=None):
            scripts.append(Path(path).read_text(encoding="utf-8"))
            return await super().__call__(path, timeout_seconds)

    setup(monkeypatch, tmp_path, "PaqEmb", runner=Capture("PaqEmb"))
    call(args_for("PaqEmb", READ))
    scan = execution_mod._build_scan_script("some.module", "fn", "PaqEmb", False)
    for script in (scripts[0], scan):
        ast.parse(script)
        assert "def _rd_detach_after_open" in script and "def detach_from_shared_project" in script
    assert "_rd_close_with_watchdog(project, result, _ro_emit_result)" in scripts[0]
    assert "_rd_close_with_watchdog(project, result, _ro_emit_result)" in scan
    assert "def _ro_dump_result" in scan


HUNG = textwrap.dedent("""
    import sys, time, json
    sys.path.insert(0, {src!r})
    from flextoolsmcp.server import runner_detach
    ns = {{}}
    exec(compile(runner_detach.build_detach_source(), 'blk', 'exec'), ns)

    class P:
        def CloseProject(self):
            time.sleep(60)

    result = {{"success": True, "messages": []}}
    def emit(r):
        print("===FLEXTOOLS_RESULT_JSON===")
        print(json.dumps(r))
    print("===FLEXTOOLS_USER_RESULT===")
    print('{{"findings": []}}')
    ns["_rd_close_with_watchdog"](P(), result, emit, timeout=0.5)
    print("NOT-REACHED")
""")


def child_env(**extra):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env.update({k: str(v) for k, v in extra.items()})
    return env


def test_a_hung_close_emits_the_result_and_the_output_markers_then_exits_3():
    proc = subprocess.run([sys.executable, "-c", HUNG.format(src=str(SRC))],
                          capture_output=True, text=True, timeout=BOUND, env=child_env())
    assert proc.returncode == 3
    assert "NOT-REACHED" not in proc.stdout
    out = proc.stdout
    assert out.index("===FLEXTOOLS_USER_RESULT===") < out.index("===FLEXTOOLS_RESULT_JSON===")
    body = json.loads(out.split("===FLEXTOOLS_RESULT_JSON===")[1].strip())
    assert body["success"] is True and body["teardown_warning"]["type"] == "CloseTimeout"


def test_a_close_that_returns_in_time_does_not_exit_and_a_raise_propagates():
    ns = {}
    exec(compile(runner_detach.build_detach_source(), "blk", "exec"), ns)

    class Quick:
        def CloseProject(self):
            pass

    class Raising:
        def CloseProject(self):
            raise RuntimeError("commit failed")

    emitted = []
    ns["_rd_close_with_watchdog"](Quick(), {}, emitted.append, timeout=5)
    with pytest.raises(RuntimeError):
        ns["_rd_close_with_watchdog"](Raising(), {}, emitted.append, timeout=5)
    time.sleep(0.2)
    assert emitted == []


def test_write_runs_get_no_watchdog_and_no_detach():
    script = (HERE.parent / "src/flextoolsmcp/server/handlers/execution.py").read_text(
        encoding="utf-8")
    assert script.count("if not WRITE_ENABLED:\n            def _rd_reopen") == 1
    assert "if _rd_detached:" in script  # the close takes the watchdog only when detached


# ---------------------------------------------------------------------------
# The scan: a read that takes the turn; project_busy at the limit
# ---------------------------------------------------------------------------

def test_scan_that_cannot_get_the_turn_returns_project_busy(qenv, monkeypatch, project):
    monkeypatch.setattr(execution_mod, "run_script_async", Calls(boom=True))
    other = hold_turn(project)
    try:
        res = asyncio.run(execution_mod.run_scan_module(
            "some.module", "fn", project, queue_timeout_seconds=0))
    finally:
        other.release()
    assert res["ran"] is False and res["error_type"] == "ProjectBusy"
    assert res["project_busy"]["detail"]["reason"] == "project_turn"
    assert "writes_committed" not in res["project_busy"]["detail"]
    assert held(project) is False


def test_grammar_health_returns_project_busy(qenv, tmp_path, monkeypatch, project):
    from flextoolsmcp.server.handlers import grammar_health as gh
    _stub_env(monkeypatch, tmp_path)
    monkeypatch.setattr(execution_mod, "run_script_async", Calls(boom=True))
    monkeypatch.setattr(gh, "SCAN_QUEUE_TIMEOUT_SECONDS", 0)
    other = hold_turn(project)
    try:
        content = asyncio.run(gh.handle_flextools_grammar_health({"project_name": project}))
    finally:
        other.release()
    data = json.loads(content[0].text)
    assert data["error_code"] == "project_busy"
    assert "writes_committed" not in data
    assert data["queue"]["reason"] == "project_turn"


def test_scan_default_limit_is_300_seconds():
    from flextoolsmcp.server.handlers import grammar_health as gh
    assert gh.SCAN_QUEUE_TIMEOUT_SECONDS == 300
    assert pt.resolve_queue_timeout(gh.SCAN_QUEUE_TIMEOUT_SECONDS, False) == 300


def test_scan_takes_and_gives_back_the_turn(qenv, tmp_path, monkeypatch, project):
    runner = Runner(project, stdout=OK_STDOUT)
    monkeypatch.setattr(execution_mod, "run_script_async", runner)
    asyncio.run(execution_mod.run_scan_module("some.module", "fn", project))
    assert runner.held_during is True and held(project) is False
    assert runner.opts.inherit_turn is False and runner.opts.marker_path


# ---------------------------------------------------------------------------
# Two real server processes, one fake runner
# ---------------------------------------------------------------------------

CHILD = textwrap.dedent("""
    import asyncio, json, os, sys, time
    sys.path.insert(0, {tests!r})
    from _pytest.monkeypatch import MonkeyPatch
    from flextoolsmcp.server import subprocess_helpers as sh
    from flextoolsmcp.server.handlers import execution as ex
    from test_issue96_teardown_visibility import _stub_env
    import pathlib

    name, kind, project, workdir = sys.argv[1:5]
    work = pathlib.Path(workdir)
    mp = MonkeyPatch()
    _stub_env(mp, work)
    mp.setattr(ex, "perform_pre_write_backup", lambda n, **k: {{"path": None, "created": False,
               "skipped_reason": "backup_before_write=false"}})
    fake = str(work / "fake_runner.py")
    real = sh.run_script_async

    async def run(path, timeout_seconds=None):
        return await real(fake, timeout_seconds=timeout_seconds)

    mp.setattr(ex, "run_script_async", run)
    code = {write!r} if kind == "write" else {read!r}
    args = {{"code": code, "project_name": project, "write_enabled": kind == "write",
            "confirmed": kind == "write", "skip_api_check": True, "skip_module_check": True,
            "queue_timeout_seconds": 80}}
    out = asyncio.run(ex.handle_run_module(args))
    (work / (name + ".result.json")).write_text(out[0].text, encoding="utf-8")
""")

FAKE_RUNNER = textwrap.dedent("""
    import json, os, pathlib, sys, time
    name = os.environ["FAKE_NAME"]
    log = os.environ["FAKE_LOG"]
    queue = pathlib.Path(os.environ["FLEXTOOLSMCP_QUEUE_DIR"])
    def tickets():
        return {t.name for t in queue.rglob("*.ticket")}
    before = tickets()
    def hold(until):
        # Wait for the other server instead of guessing how long it takes to start.
        # "ticket": until it is in line, then 0.5 s more; else until it has made that stamp.
        end = time.monotonic() + 60
        while until and time.monotonic() < end:
            if until == "ticket":
                if tickets() - before:
                    time.sleep(0.5)
                    return
            elif until + " " in open(log).read():
                return
            time.sleep(0.05)
    def stamp(what):
        with open(log, "a") as f:
            f.write("%s %s %.6f\\n" % (name, what, time.time()))
    stamp("start")
    time.sleep(float(os.environ.get("FAKE_OPEN_SECONDS", "0.3")))
    hold(os.environ.get("FAKE_OPEN_UNTIL"))
    state = os.environ.get("FAKE_MARKER_STATE")
    marker = os.environ.get("FLEXTOOLSMCP_OPENED_MARKER")
    if state and marker:
        with open(marker + ".tmp", "w") as f:
            f.write(state)
        os.replace(marker + ".tmp", marker)
        stamp("opened")
    time.sleep(float(os.environ.get("FAKE_RUN_SECONDS", "1")))
    hold(os.environ.get("FAKE_RUN_UNTIL"))
    stamp("end")
    print("===FLEXTOOLS_RESULT_JSON===")
    print(json.dumps({"success": True, "summary": {"info_count": 0, "warning_count": 0,
                      "error_count": 0}, "messages": []}))
""")


class Server:
    """One child 'server process' running handle_run_module against the fake runner."""

    def __init__(self, work, name, kind, project, queue_dir, *, marker=None, run_seconds=1,
                 open_seconds=0.3, run_until="", open_until=""):
        self.name, self.work = name, work
        env = child_env(
            FLEXTOOLSMCP_QUEUE_DIR=queue_dir, FLEXTOOLSMCP_LCM_MUTEX_CHECK="off",
            FAKE_NAME=name, FAKE_LOG=work / "stamps.log", FAKE_RUN_SECONDS=run_seconds,
            FAKE_OPEN_SECONDS=open_seconds, FAKE_RUN_UNTIL=run_until,
            FAKE_OPEN_UNTIL=open_until)
        if marker:
            env["FAKE_MARKER_STATE"] = marker
        self.proc = subprocess.Popen(
            [sys.executable, str(work / "child.py"), name, kind, project, str(work)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def finish(self):
        out, _ = self.proc.communicate(timeout=BOUND)
        assert self.proc.returncode == 0, out
        return json.loads((self.work / (self.name + ".result.json")).read_text(encoding="utf-8"))


def stamps(work):
    seen = {}
    for line in (work / "stamps.log").read_text().splitlines():
        name, what, t = line.split()
        seen[(name, what)] = float(t)
    return seen


def wait_for_stamp(work, name, what):
    end = time.monotonic() + BOUND
    while time.monotonic() < end:
        p = work / "stamps.log"
        if p.exists() and "{} {} ".format(name, what) in p.read_text():
            return
        time.sleep(0.05)
    raise AssertionError("no stamp {} {}".format(name, what))


@pytest.fixture
def two_servers(tmp_path):
    (tmp_path / "child.py").write_text(
        CHILD.format(tests=str(HERE), write=WRITE, read=READ), encoding="utf-8")
    (tmp_path / "fake_runner.py").write_text(FAKE_RUNNER, encoding="utf-8")
    proj = "PaqTwo_{}".format(uuid.uuid4().hex[:10])
    return tmp_path, proj, str(tmp_path / "queue")


def test_two_servers_write_then_write_do_not_overlap(two_servers):
    work, proj, qdir = two_servers
    a = Server(work, "A", "write", proj, qdir, run_until="ticket")
    wait_for_stamp(work, "A", "start")
    b = Server(work, "B", "write", proj, qdir, run_seconds=0.2)
    ra, rb = a.finish(), b.finish()
    t = stamps(work)
    assert t[("B", "start")] >= t[("A", "end")]
    assert ra["success"] and rb["success"]
    assert "queue" not in ra
    assert rb["queue"]["waited_seconds"] > 0.1 and rb["queue"]["reason"] == "project_turn"


def test_two_servers_a_read_waits_for_a_write(two_servers):
    work, proj, qdir = two_servers
    w = Server(work, "W", "write", proj, qdir, run_until="ticket")
    wait_for_stamp(work, "W", "start")
    r = Server(work, "R", "read", proj, qdir, marker="detached", run_seconds=0.2)
    rw, rr = w.finish(), r.finish()
    t = stamps(work)
    assert t[("R", "start")] >= t[("W", "end")]
    assert rr["queue"]["waited_seconds"] > 0.1


def test_two_servers_a_write_waits_for_a_reads_open(two_servers):
    work, proj, qdir = two_servers
    r = Server(work, "R", "read", proj, qdir, marker="detached", open_until="ticket", run_seconds=0.2)
    wait_for_stamp(work, "R", "start")
    w = Server(work, "W", "write", proj, qdir, run_seconds=0.2)
    r.finish()
    w.finish()
    t = stamps(work)
    assert t[("W", "start")] >= t[("R", "opened")]


def test_two_servers_reads_overlap_when_the_marker_says_detached(two_servers):
    work, proj, qdir = two_servers
    a = Server(work, "A", "read", proj, qdir, marker="detached", run_until="B start")
    wait_for_stamp(work, "A", "opened")
    b = Server(work, "B", "read", proj, qdir, marker="detached", run_seconds=0.2)
    a.finish()
    b.finish()
    t = stamps(work)
    assert t[("B", "start")] < t[("A", "end")]  # B ran while A was still running


def test_two_servers_reads_do_not_overlap_when_the_marker_says_attached(two_servers):
    work, proj, qdir = two_servers
    a = Server(work, "A", "read", proj, qdir, marker="attached", run_until="ticket")
    wait_for_stamp(work, "A", "opened")
    b = Server(work, "B", "read", proj, qdir, marker="attached", run_seconds=0.2)
    a.finish()
    rb = b.finish()
    t = stamps(work)
    assert t[("B", "start")] >= t[("A", "end")]
    assert rb["queue"]["waited_seconds"] > 0.1


# ---------------------------------------------------------------------------
# The real runner scripts against a fake flexicon + fake LCM services
# ---------------------------------------------------------------------------

FAKE_FLEXICON = textwrap.dedent("""
    import os, sys, time
    CAPABILITIES = frozenset({"per-operation-uow"})

    def _log(what):
        with open(os.environ["FAKE_LOG"], "a") as f:
            f.write(what + "\\n")

    def FLExInitialize():
        pass

    def FLExCleanup():
        pass

    class _Storer:
        def GetType(self):
            return type("T", (), {"Name": os.environ.get("FAKE_BACKEND", "SharedXMLBackendProvider")})()

    class _Manager:
        HasUnsavedChanges = False
        def StopSaveTimer(self):
            _log("StopSaveTimer")

    class _Asm:
        def GetType(self, name):
            return "IDataStorer"

    class _Locator:
        def GetService(self, t):
            return _Storer() if t == "IDataStorer" else _Manager()

    class _Cache:
        ServiceLocator = _Locator()
        def GetType(self):
            return type("CT", (), {"Assembly": _Asm()})()

    class FLExProject:
        def OpenProject(self, projectName=None, writeEnabled=False, undoable=True, ui=None):
            _log("open " + str(projectName) + " write=" + str(writeEnabled))
            self.project = _Cache()

        def CloseProject(self):
            _log("close")
            if os.environ.get("FAKE_CLOSE_HANGS"):
                time.sleep(120)
""")


def write_fake_lcm(root):
    (root / "flexicon").mkdir(parents=True, exist_ok=True)
    (root / "flexicon" / "__init__.py").write_text(FAKE_FLEXICON, encoding="utf-8")
    (root / "clr.py").write_text("def GetClrType(t):\n    return t\n", encoding="utf-8")
    ds = root / "SIL" / "LCModel" / "DomainServices"
    ds.mkdir(parents=True, exist_ok=True)
    (root / "SIL" / "__init__.py").write_text("", encoding="utf-8")
    (root / "SIL" / "LCModel" / "__init__.py").write_text(
        "IUndoStackManager = 'IUndoStackManager'\n", encoding="utf-8")
    (ds / "__init__.py").write_text(textwrap.dedent("""
        import os
        class ProjectLockingService:
            @staticmethod
            def UnlockCurrentProject(cache):
                with open(os.environ["FAKE_LOG"], "a") as f:
                    f.write("UnlockCurrentProject\\n")
                if os.environ.get("FAKE_UNLOCK_FAILS"):
                    raise RuntimeError("cannot unlock")
    """), encoding="utf-8")


def run_generated(script, tmp_path, **env_extra):
    root = tmp_path / "fake_lcm"
    write_fake_lcm(root)
    log = tmp_path / "fake.log"
    marker = tmp_path / "opened.marker"
    for f in (log, marker):
        if f.exists():
            f.unlink()
    path = tmp_path / "runner.py"
    path.write_text(script, encoding="utf-8")
    env = dict(os.environ)
    env.update(PYTHONPATH=str(root), FAKE_LOG=str(log), PYTHONIOENCODING="utf-8",
               FLEXTOOLSMCP_OPENED_MARKER=str(marker))
    env.update({k: str(v) for k, v in env_extra.items()})
    proc = subprocess.run([sys.executable, str(path)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env, timeout=BOUND)
    return proc, (log.read_text().splitlines() if log.exists() else []), (
        marker.read_text() if marker.exists() else None)


def generated_read_script(monkeypatch, tmp_path, code=READ):
    scripts = []

    class Capture(Runner):
        async def __call__(self, path, timeout_seconds=None):
            scripts.append(Path(path).read_text(encoding="utf-8"))
            return await super().__call__(path, timeout_seconds)

    setup(monkeypatch, tmp_path, "PaqGen", runner=Capture("PaqGen"))
    call(args_for("PaqGen", code))
    return scripts[0]


def result_of(proc):
    return json.loads(proc.stdout.split("===FLEXTOOLS_RESULT_JSON===")[1].strip().split(
        "\n===FLEXTOOLS")[0])


def test_generated_read_runner_detaches_and_writes_the_marker(monkeypatch, tmp_path, qenv):
    script = generated_read_script(monkeypatch, tmp_path)
    proc, log, marker = run_generated(script, tmp_path)
    assert result_of(proc)["success"] is True, proc.stderr
    assert log == ["open PaqGen write=False", "StopSaveTimer", "UnlockCurrentProject", "close"]
    assert marker == "detached"


def test_generated_read_runner_without_sharing_marks_attached(monkeypatch, tmp_path, qenv):
    script = generated_read_script(monkeypatch, tmp_path)
    proc, log, marker = run_generated(script, tmp_path, FAKE_BACKEND="XMLBackendProvider")
    assert result_of(proc)["success"] is True
    assert log == ["open PaqGen write=False", "close"] and marker == "attached"


def test_generated_read_runner_reopens_once_when_the_unlock_fails(monkeypatch, tmp_path, qenv):
    script = generated_read_script(monkeypatch, tmp_path)
    proc, log, marker = run_generated(script, tmp_path, FAKE_UNLOCK_FAILS=1)
    res = result_of(proc)
    assert res["success"] is True, proc.stderr
    assert log == ["open PaqGen write=False", "StopSaveTimer", "UnlockCurrentProject", "close",
                   "open PaqGen write=False", "close"]
    assert marker == "attached"


def test_generated_write_runner_never_detaches_or_marks(monkeypatch, tmp_path, qenv):
    script = generated_read_script(monkeypatch, tmp_path).replace(
        "WRITE_ENABLED = False", "WRITE_ENABLED = True", 1)
    proc, log, marker = run_generated(script, tmp_path)
    assert "StopSaveTimer" not in log and marker is None
    assert "_rd_close_with_watchdog" in script  # present, but only a detached read uses it
    assert log == ["open PaqGen write=True", "close"]


def test_generated_read_runner_with_a_hung_close_still_returns_its_result(
        monkeypatch, tmp_path, qenv):
    script = generated_read_script(monkeypatch, tmp_path).replace(
        "CLOSE_TIMEOUT_SECONDS_RUNNER = 60.0", "CLOSE_TIMEOUT_SECONDS_RUNNER = 1.0", 1)
    proc, log, marker = run_generated(script, tmp_path, FAKE_CLOSE_HANGS=1)
    assert proc.returncode == 3
    res = result_of(proc)
    assert res["teardown_warning"]["type"] == "CloseTimeout"
    assert res["success"] is True and marker == "detached"


def test_generated_scan_runner_detaches_and_a_hung_close_keeps_the_findings(
        monkeypatch, tmp_path, qenv):
    root = tmp_path / "fake_lcm"
    write_fake_lcm(root)
    (root / "fake_scan.py").write_text("def run(project):\n    return {'findings': [1]}\n",
                                       encoding="utf-8")
    script = execution_mod._build_scan_script("fake_scan", "run", "PaqScan", False).replace(
        "CLOSE_TIMEOUT_SECONDS_RUNNER = 60.0", "CLOSE_TIMEOUT_SECONDS_RUNNER = 1.0", 1)
    proc, log, marker = run_generated(script, tmp_path, FAKE_CLOSE_HANGS=1)
    assert proc.returncode == 3 and marker == "detached"
    assert "===FLEXTOOLS_USER_RESULT===" in proc.stdout
    assert "CloseTimeout" in proc.stdout.split("===FLEXTOOLS_RESULT_JSON===")[1]
    proc2, log2, marker2 = run_generated(script.replace(
        "CLOSE_TIMEOUT_SECONDS_RUNNER = 1.0", "CLOSE_TIMEOUT_SECONDS_RUNNER = 60.0"), tmp_path)
    assert proc2.returncode == 0 and log2[-1] == "close" and marker2 == "detached"


# ---------------------------------------------------------------------------
# T097: a detached read says when the project changed after it opened
# ---------------------------------------------------------------------------

def _state(ns, current, own):
    return ns["CommitState"](current, own)


def _opened_ns(monkeypatch, tmp_path, state):
    ns, _calls, _marker = detach_ns(monkeypatch, tmp_path)
    proj = FakeProject(fake_cache())
    ns["_rd_detach_after_open"](proj, lambda: 1 / 0)
    ns["read_commit_state"] = lambda cache, attempts=3: state(ns) if callable(state) else state
    return ns, proj


def test_changed_project_is_noted_with_the_open_time(monkeypatch, tmp_path):
    ns, proj = _opened_ns(monkeypatch, tmp_path, lambda ns: _state(ns, 7, 5))
    result = {"success": False, "error": "boom"}
    assert ns["_rd_note_project_change"](result, proj) is True
    assert result["project_changed_since_open"] is True
    expected = time.strftime("%H:%M:%S", time.localtime(ns["_RD_OPENED_AT"][0]))
    assert "read at {}".format(expected) in result["project_changed_warning"]
    assert "not included" in result["project_changed_warning"]
    assert result["success"] is False  # never changes success


@pytest.mark.parametrize("state", [lambda ns: _state(ns, 5, 5), lambda ns: None])
def test_unchanged_or_unknown_adds_no_field_and_no_warning(monkeypatch, tmp_path, state):
    ns, proj = _opened_ns(monkeypatch, tmp_path, state)
    result = {"success": True}
    assert ns["_rd_note_project_change"](result, proj) is False
    assert result == {"success": True}


def test_the_check_never_raises_and_skips_a_read_that_did_not_detach(monkeypatch, tmp_path):
    ns, proj = _opened_ns(monkeypatch, tmp_path, lambda ns: 1 / 0)
    result = {"success": True}
    assert ns["_rd_note_project_change"](result, proj) is False and result == {"success": True}
    ns2, _c, _m = detach_ns(monkeypatch, tmp_path)  # never opened/detached
    ns2["read_commit_state"] = lambda cache, attempts=3: _state(ns2, 9, 1)
    assert ns2["_rd_note_project_change"](result, proj) is False and result == {"success": True}


CHANGED_FIELDS = {
    "project_changed_since_open": True,
    "project_changed_warning": "This result comes from a copy of the project read at 14:32:05. "
                               "The project has changed since then and those changes are "
                               "not included. Run it again to see them.",
}


def test_run_module_hands_the_change_to_the_caller_as_field_and_warning(
        qenv, monkeypatch, tmp_path, project):
    out = "===FLEXTOOLS_RESULT_JSON===" + json.dumps(
        {"success": True, "messages": [], **CHANGED_FIELDS})
    setup(monkeypatch, tmp_path, project, runner=Runner(project, stdout=out))
    payload = call(args_for(project, READ))
    assert payload["project_changed_since_open"] is True
    assert any("read at 14:32:05" in w for w in payload["warnings"])
    assert "project_changed_warning" not in payload and payload["success"] is True


def test_run_module_without_the_field_stays_as_it_was(qenv, monkeypatch, tmp_path, project):
    setup(monkeypatch, tmp_path, project)
    payload = call(args_for(project, READ))
    assert "project_changed_since_open" not in payload
    assert not any("changed since" in str(w) for w in payload.get("warnings") or [])


def test_grammar_health_hands_the_change_to_the_caller(qenv, tmp_path, monkeypatch, project):
    from flextoolsmcp.server.handlers import grammar_health as gh
    _stub_env(monkeypatch, tmp_path)
    findings = {"checks_run": [], "checks_skipped": [], "findings": []}
    out = ("===FLEXTOOLS_USER_RESULT===\n" + json.dumps(findings) + "\n"
           "===FLEXTOOLS_RESULT_JSON===" + json.dumps(
               {"success": True, "messages": [], **CHANGED_FIELDS}))
    monkeypatch.setattr(execution_mod, "run_script_async", Runner(project, stdout=out))
    data = json.loads(asyncio.run(
        gh.handle_flextools_grammar_health({"project_name": project}))[0].text)
    assert data["project_changed_since_open"] is True
    assert any("read at 14:32:05" in w for w in data["warnings"])


# ---------------------------------------------------------------------------
# T098: an honest TurnReleasedError, one serialiser, a complete embedded block
# ---------------------------------------------------------------------------

def test_turn_released_error_says_nothing_was_launched_or_written(
        qenv, monkeypatch, tmp_path, project):
    runner = setup(monkeypatch, tmp_path, project)

    def refuse(self):
        raise pt.TurnReleasedError("this write's turn was already released")

    monkeypatch.setattr(pt.ProjectTurn, "launch_options", refuse)
    payload = call(args_for(project, WRITE, write=True))
    text = json.dumps(payload).lower()
    assert payload["success"] is False and runner.calls == 0
    assert "nothing was launched and nothing was written" in payload["error"].lower()
    assert "may have been" not in text and "writes_committed" not in payload
    assert payload["error_type"] == "TurnReleasedError"


def test_with_queue_block_uses_the_json_response_serialiser():
    import re
    src = Path(execution_mod.__file__).read_text(encoding="utf-8")
    body = src.split("def _with_queue_block", 1)[1].split("\nasync def ", 1)[0]
    assert "json_response(data)" in body and "json.dumps" not in body
    assert re.search(r"ensure_ascii", body) is None


def test_the_embedded_block_defines_every_name_it_relies_on(monkeypatch, tmp_path):
    ns = {}
    exec(compile(runner_detach.build_detach_source(), "blk", "exec"), {} if False else ns)
    for name in runner_detach._WORKER_FUNCTIONS + runner_detach._STORER_COMMIT_STATE_NAMES:
        assert name in ns, name
    for name in ("_rd_detach_after_open", "_rd_close_with_watchdog", "_rd_note_project_change",
                 "write_opened_marker", "storer_type_name", "_get_storer"):
        assert name in ns, name
    # a detach on a fake SHARED cache detaches; a sharing-OFF cache is "not_shared"
    ns2, _calls, _marker = detach_ns(monkeypatch, tmp_path)
    assert ns2["detach_from_shared_project"](fake_cache(), lambda m: None) == "detached"
    assert ns2["detach_from_shared_project"](
        fake_cache("XMLBackendProvider"), lambda m: None) == "not_shared"
