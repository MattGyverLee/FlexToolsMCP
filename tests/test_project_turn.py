"""project_turn (T019), run_script_async's queue options (T010), progress (T014),
project_busy (T013 model) -- project-access-queue, #499.

Made-up project names and mutex names only; real child processes for
inheritance, the marker and release. Children are killed by the pid this test
started, never by name.
"""

from __future__ import annotations

import asyncio
import os
import textwrap
import time
import uuid

import pytest

from flextoolsmcp.server import project_queue as pq
from flextoolsmcp.server import project_turn as pt
from flextoolsmcp.server import subprocess_helpers as sh
from flextoolsmcp.server.progress import (
    ProgressReporter,
    progress_heartbeat,
    reset_progress_reporter,
    set_progress_reporter,
)
from flextoolsmcp.server.response_models import ProjectBusyDetail, validate_detail

BOUND = 30


@pytest.fixture
def qenv(tmp_path, monkeypatch):
    monkeypatch.setenv(pq.ENV_QUEUE_DIR, str(tmp_path / "queue"))
    monkeypatch.delenv(pq.ENV_QUEUE_SWITCH, raising=False)
    return tmp_path


@pytest.fixture
def project():
    return "PaqTurn_{}".format(uuid.uuid4().hex[:10])


def wait_until(pred, what, timeout=BOUND):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.05)
    raise AssertionError("timed out: " + what)


def held(project):
    return pq.queue_status(project)["held"]


class Busy:
    """Scripted mutex checker: every name reports `state` until `free_after` calls."""

    def __init__(self, state="busy", free_after=None):
        self.state, self.free_after, self.calls = state, free_after, 0

    def __call__(self, names, allow_clear=False):
        self.calls += 1
        st = self.state
        if self.free_after is not None and self.calls > self.free_after:
            st = "free"
        return [{"name": n, "state": st if n.endswith("_Mutex") else "free",
                 "cleared": False, "left_abandoned": None, "detail": None}
                for n in names]


def acquire(project, **kw):
    kw.setdefault("open_name", project)
    kw.setdefault("kind", "run_module")
    kw.setdefault("op_id", "op1")
    kw.setdefault("write", False)
    kw.setdefault("max_wait", 5)
    return pt.acquire_project_turn(project, **kw)


# ---------------------------------------------------------------------------
# Defaults and the contract of the error
# ---------------------------------------------------------------------------

def test_default_queue_timeout_by_kind():
    assert pt.resolve_queue_timeout(None, False) == 300
    assert pt.resolve_queue_timeout(None, True) == 60
    assert pt.resolve_queue_timeout(0, True) == 0
    assert pt.resolve_queue_timeout(45, False) == 45


def test_input_model_field_and_description():
    from flextoolsmcp.server.models import RunModuleInput
    from pydantic import ValidationError

    assert RunModuleInput(code="x").queue_timeout_seconds is None
    assert RunModuleInput(code="x", queue_timeout_seconds=0).queue_timeout_seconds == 0
    for bad in (-1, 3601):
        with pytest.raises(ValidationError):
            RunModuleInput(code="x", queue_timeout_seconds=bad)
    desc = RunModuleInput.model_fields["queue_timeout_seconds"].description
    assert "WITHOUT" in desc and "still run" in desc


@pytest.mark.parametrize("reason", ["project_turn", "lcm_mutex", "queue_error"])
def test_project_busy_detail_validates_and_never_has_writes_committed(reason):
    exc = pt.ProjectBusy(
        reason=reason, waited_seconds=3.2, ahead=2, holder={"kind": "parse", "server_pid": 5},
        max_wait_seconds=3, mutex="X_Mutex", mutex_state="busy", blockers=["section_present"],
        warnings=["w"], project="P", error="boom")
    model = validate_detail(exc.detail)
    assert isinstance(model, ProjectBusyDetail) and model.reason == reason
    assert "writes_committed" not in exc.detail
    assert "writes_committed" not in ProjectBusyDetail.model_fields
    assert exc.message and exc.detail["next_steps"]


def test_lcm_mutex_next_steps_name_a_parse_that_can_be_cancelled():
    steps = " ".join(pt.ProjectBusy(reason="lcm_mutex", waited_seconds=1, project="P").detail["next_steps"])
    assert "parse" in steps and "cancel" in steps.lower()


def test_session_never_counts_project_busy_as_a_failure():
    from flextoolsmcp.server.session import SessionState

    s = SessionState()
    for _ in range(8):
        assert s.record_failure_and_detect("project_busy", 100) is None
    assert len(s.recent_op_signals) == 0


# ---------------------------------------------------------------------------
# The turn
# ---------------------------------------------------------------------------

def test_free_project_does_not_wait_and_release_is_safe_twice(qenv, project):
    async def go():
        t = await acquire(project)
        assert t.held and held(project) is True
        assert t.queue_block() is None
        assert pq.queue_status(project)["holder"]["kind"] == "run_module"
        t.release()
        t.release()
        assert held(project) is False
    asyncio.run(go())


def test_busy_turn_at_the_limit_is_project_busy_project_turn(qenv, project):
    other = pq.acquire_turn_sync(project, max_wait=0)
    other.write_holder("parse", op_id="runX")
    try:
        async def go():
            with pytest.raises(pt.ProjectBusy) as ei:
                await acquire(project, max_wait=0.3)
            return ei.value
        exc = asyncio.run(go())
        assert exc.reason == "project_turn"
        assert exc.detail["holder"]["kind"] == "parse" and exc.detail["max_wait_seconds"] == 0.3
        validate_detail(exc.detail)
        assert pq._native_list_tickets(pq.project_queue_dir(project)) == []
    finally:
        other.release()


def test_waited_turn_reports_a_queue_block(qenv, project):
    other = pq.acquire_turn_sync(project, max_wait=0)
    import threading
    threading.Timer(0.6, other.release).start()

    async def go():
        t = await acquire(project)
        try:
            return t.queue_block()
        finally:
            t.release()
    block = asyncio.run(go())
    assert block["reason"] == "project_turn" and block["waited_seconds"] >= 0.4
    assert set(block) == {"waited_seconds", "ahead_at_start", "reason"}


def test_mutex_wait_that_ends_reports_lcm_mutex(qenv, project, monkeypatch):
    fake = Busy(free_after=2)
    monkeypatch.setattr(pt, "_default_mutex_checker", lambda: fake)

    async def go():
        t = await acquire(project)
        try:
            return t.queue_block()
        finally:
            t.release()
    block = asyncio.run(go())
    assert block["reason"] == "lcm_mutex" and block["waited_seconds"] > 0


def test_mutex_limit_is_what_is_left_of_max_wait(qenv, project, monkeypatch):
    seen = {}
    orig = pq.wait_for_lcm_mutexes

    async def spy(*a, **k):
        seen.update(k)
        return await orig(*a, **k)
    monkeypatch.setattr(pq, "wait_for_lcm_mutexes", spy)
    other = pq.acquire_turn_sync(project, max_wait=0)
    import threading
    threading.Timer(0.8, other.release).start()

    async def go():
        t = await acquire(project, max_wait=3)
        t.release()
    asyncio.run(go())
    assert seen["open_name"] == project
    assert 0 <= seen["max_wait"] < 3 - 0.5  # the turn wait used part of it


def test_busy_lcm_mutex_at_the_limit_releases_the_turn(qenv, project, monkeypatch):
    monkeypatch.setattr(pt, "_default_mutex_checker", lambda: Busy())

    async def go():
        with pytest.raises(pt.ProjectBusy) as ei:
            await acquire(project, max_wait=0.3, write=True)
        return ei.value
    exc = asyncio.run(go())
    assert exc.reason == "lcm_mutex" and exc.detail["mutex"] == project + "_Mutex"
    assert exc.detail["mutex_state"] == "busy"
    validate_detail(exc.detail)
    assert held(project) is False


def test_cancel_during_the_mutex_wait_releases_the_turn(qenv, project, monkeypatch):
    monkeypatch.setattr(pt, "_default_mutex_checker", lambda: Busy())

    async def go():
        task = asyncio.ensure_future(acquire(project, max_wait=None))
        await asyncio.sleep(1.0)
        assert held(project) is True
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(go())
    wait_until(lambda: held(project) is False, "turn released after cancel")


def test_queue_error_for_a_write_is_project_busy(qenv, project, monkeypatch):
    async def boom(*a, **k):
        raise pq.QueueError("disk gone")
    monkeypatch.setattr(pq, "acquire_turn", boom)

    async def go():
        with pytest.raises(pt.ProjectBusy) as ei:
            await acquire(project, write=True)
        return ei.value
    exc = asyncio.run(go())
    assert exc.reason == "queue_error" and "disk gone" in exc.message
    validate_detail(exc.detail)


def test_queue_error_for_a_read_goes_ahead_with_a_warning(qenv, project, monkeypatch):
    async def boom(*a, **k):
        raise pq.QueueError("disk gone")
    monkeypatch.setattr(pq, "acquire_turn", boom)

    async def go():
        t = await acquire(project, write=False)
        return t
    t = asyncio.run(go())
    assert not t.held and t.queue_block() is None
    assert any("disk gone" in w for w in t.warnings)
    assert t.launch_options().turn is None


def test_off_switch_skips_the_turn_and_the_mutex_wait(qenv, project, monkeypatch):
    monkeypatch.setenv(pq.ENV_QUEUE_SWITCH, "off")
    fake = Busy()
    monkeypatch.setattr(pt, "_default_mutex_checker", lambda: fake)

    async def go():
        return await acquire(project, max_wait=0)
    t = asyncio.run(go())
    assert not t.held and fake.calls == 0 and t.queue_block() is None
    assert held(project) is False


def test_conftest_makes_the_default_mutex_checker_harmless(project, monkeypatch):
    assert os.environ.get(pt.ENV_MUTEX_CHECK) == "off"
    chk = pt._default_mutex_checker()
    assert chk(["whatever_Mutex"], True)[0]["state"] == "free"


def test_real_lcm_mutexes_fixture_opts_in(real_lcm_mutexes):
    assert pt._default_mutex_checker() is None


# ---------------------------------------------------------------------------
# T014: progress while queued never falls
# ---------------------------------------------------------------------------

def test_progress_while_queued_never_falls_when_the_heartbeat_starts(qenv, project, monkeypatch):
    sent = []

    async def sink(progress, total, message):
        sent.append((progress, message))
    rep = ProgressReporter(sink)
    monkeypatch.setattr(pq, "PROGRESS_INTERVAL", 0.3)
    monkeypatch.setattr(pt, "_default_mutex_checker", lambda: Busy(free_after=6))
    other = pq.acquire_turn_sync(project, max_wait=0)
    import threading
    threading.Timer(0.9, other.release).start()

    async def go():
        tok = set_progress_reporter(rep)
        try:
            t = await acquire(project, max_wait=20)
            queued = list(sent)
            async with progress_heartbeat("run", interval=0.1):
                await asyncio.sleep(0.35)
            t.release()
            return queued
        finally:
            reset_progress_reporter(tok)
    queued = asyncio.run(go())
    assert queued and any("Queued" in (m or "") or "Waiting" in (m or "") for _, m in queued)
    values = [v for v, _ in sent]
    assert values == sorted(values), values
    assert len(sent) > len(queued)
    assert values[len(queued)] > max(v for v, _ in queued)


def test_noop_reporter_is_never_mutated():
    from flextoolsmcp.server.progress import NO_OP_REPORTER
    NO_OP_REPORTER.raise_floor(99)
    assert NO_OP_REPORTER.progress_floor == 0.0


# ---------------------------------------------------------------------------
# T010: run_script_async with real children
# ---------------------------------------------------------------------------

def _script(tmp_path, body):
    p = tmp_path / "child_{}.py".format(uuid.uuid4().hex[:8])
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return str(p)


MARKER_CHILD = """
    import os, sys, time
    state = sys.argv[1] if len(sys.argv) > 1 else "{state}"
    path = os.environ.get("FLEXTOOLSMCP_OPENED_MARKER")
    if path:
        with open(path, "w") as fh:
            fh.write("{state}")
    time.sleep({sleep})
    print("done")
"""


def _run(turn, script, timeout=60):
    async def go():
        with turn.launch_scope():
            return await sh.run_script_async(script, timeout_seconds=timeout)
    return go


def test_read_run_releases_the_turn_when_the_marker_says_detached(qenv, project, tmp_path):
    script = _script(tmp_path, MARKER_CHILD.format(state="detached", sleep=8))

    async def go():
        turn = await acquire(project, open_name=project, write=False)
        task = asyncio.ensure_future(_run(turn, script)())
        try:
            await asyncio.sleep(0.2)
            end = time.monotonic() + BOUND
            rec_pid = None
            while time.monotonic() < end and held(project):
                await asyncio.sleep(0.1)
            freed_at = time.monotonic()
            assert held(project) is False
            assert not task.done(), "the child must still be running"
            res = await task
            assert res["returncode"] == 0 and "done" in res["stdout"]
            return freed_at
        finally:
            turn.release()
            if not task.done():
                task.cancel()
    asyncio.run(go())


def test_read_run_without_detach_keeps_the_turn_until_the_child_exits(qenv, project, tmp_path):
    script = _script(tmp_path, MARKER_CHILD.format(state="attached", sleep=3))

    async def go():
        turn = await acquire(project, open_name=project, write=False)
        task = asyncio.ensure_future(_run(turn, script)())
        try:
            await asyncio.sleep(1.5)
            assert not task.done() and held(project) is True  # marker said "attached"
            res = await task
            assert res["returncode"] == 0
            assert held(project) is False  # released when the child exited
        finally:
            turn.release()
    asyncio.run(go())


def test_read_child_does_not_inherit_the_turn(qenv, project, tmp_path):
    script = _script(tmp_path, MARKER_CHILD.format(state="attached", sleep=6))

    async def go():
        turn = await acquire(project, open_name=project, write=False)
        task = asyncio.ensure_future(_run(turn, script)())
        try:
            await asyncio.sleep(1.0)
            assert not task.done()
            turn.release()  # the server's copy is the only one
            assert held(project) is False
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    asyncio.run(go())


def test_write_child_inherits_the_turn_and_it_outlives_the_servers_copy(qenv, project, tmp_path):
    script = _script(tmp_path, MARKER_CHILD.format(state="attached", sleep=6))

    async def go():
        turn = await acquire(project, open_name=project, write=True)
        assert turn.launch_options().inherit_turn is True
        task = asyncio.ensure_future(_run(turn, script)())
        try:
            wait_until_pid = time.monotonic() + BOUND
            while time.monotonic() < wait_until_pid:
                rec = pq.queue_status(project)["holder"] or {}
                if rec.get("runner_pid"):
                    break
                await asyncio.sleep(0.1)
            assert rec.get("runner_pid"), "runner pid reported into the holder record"
            assert rec["kind"] == "run_module"
            turn.release()  # the server lets go; the child still holds the turn
            assert held(project) is True
            res = await task
            assert res["returncode"] == 0
            wait_until(lambda: held(project) is False, "turn free once the child exited")
        finally:
            turn.release()
            if not task.done():
                task.cancel()
    asyncio.run(go())


def test_write_run_releases_after_the_run_returns(qenv, project, tmp_path):
    script = _script(tmp_path, "print('quick')")

    async def go():
        turn = await acquire(project, open_name=project, write=True)
        res = await _run(turn, script)()
        assert res["returncode"] == 0
        assert not turn.held
        wait_until(lambda: held(project) is False, "free after a quick write child")
    asyncio.run(go())


def test_cancelling_the_run_kills_the_child_and_frees_the_turn(qenv, project, tmp_path):
    script = _script(tmp_path, MARKER_CHILD.format(state="attached", sleep=60))

    async def go():
        turn = await acquire(project, open_name=project, write=True)
        task = asyncio.ensure_future(_run(turn, script)())
        await asyncio.sleep(1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        wait_until(lambda: held(project) is False, "turn freed after cancel")
    asyncio.run(go())


def test_timeout_still_starts_at_launch(qenv, project, tmp_path):
    script = _script(tmp_path, MARKER_CHILD.format(state="attached", sleep=60))

    async def go():
        other = pq.acquire_turn_sync(project, max_wait=0)
        import threading
        threading.Timer(1.5, other.release).start()
        turn = await acquire(project, open_name=project, write=False, max_wait=10)
        t0 = time.monotonic()
        res = await _run(turn, script, timeout=2)()
        elapsed = time.monotonic() - t0
        assert res["timeout"] is True and elapsed < 10  # the 1.5 s queue wait is not in it
        assert turn.queue_block()["waited_seconds"] >= 1.0
    asyncio.run(go())


def test_marker_env_is_added_to_a_copy_of_the_callers_env(qenv, project, tmp_path):
    out = tmp_path / "seen.txt"
    script = _script(tmp_path, """
        import os
        open(r"{}", "w").write(os.environ.get("FLEXTOOLSMCP_OPENED_MARKER", "NONE"))
    """.format(out))
    caller_env = dict(os.environ)
    snapshot = dict(caller_env)

    async def go():
        turn = await acquire(project, open_name=project, write=False)
        try:
            with turn.launch_scope():
                await sh.run_script_async(script, 30, caller_env)
        finally:
            turn.release()
    asyncio.run(go())
    assert out.read_text().endswith(".marker")
    assert caller_env == snapshot  # not mutated


def test_launch_options_are_reset_by_token(qenv, project):
    async def go():
        turn = await acquire(project, open_name=project, write=True)
        try:
            assert sh._LAUNCH_OPTIONS.get() is None
            with turn.launch_scope() as opts:
                assert sh._LAUNCH_OPTIONS.get() is opts
            assert sh._LAUNCH_OPTIONS.get() is None
            with pytest.raises(RuntimeError):
                with turn.launch_scope():
                    raise RuntimeError("x")
            assert sh._LAUNCH_OPTIONS.get() is None
        finally:
            turn.release()
    asyncio.run(go())


def test_signature_of_run_script_async_is_unchanged():
    import inspect
    sig = inspect.signature(sh.run_script_async)
    assert list(sig.parameters) == ["script_path", "timeout_seconds", "env"]


def test_write_opened_marker_is_atomic_and_never_raises(tmp_path, monkeypatch):
    p = tmp_path / "m.marker"
    assert pt.write_opened_marker("detached", str(p)) is True
    assert p.read_text() == "detached"
    monkeypatch.delenv(sh.ENV_OPENED_MARKER, raising=False)
    assert pt.write_opened_marker("detached") is False
    assert pt.write_opened_marker("x", str(tmp_path / "nope" / "m")) is False


# ---------------------------------------------------------------------------
# T099: wording for a linguist; the technical names stay in the detail fields
# ---------------------------------------------------------------------------

JARGON = ("turn", "LCM mutex", "ahead in line", "held by")


def _all_text(exc):
    return " ".join([exc.message] + list(exc.detail["next_steps"]) + [exc.detail["guidance"]])


def _no_jargon(text):
    low = text.lower()
    for word in JARGON:
        assert word.lower() not in low, (word, text)


def test_turn_refusal_is_plain_and_names_what_the_other_request_is():
    exc = pt.ProjectBusy(reason=pq.REASON_PROJECT_TURN, waited_seconds=60.2, ahead=1,
                         holder={"kind": "run_module"}, project="X")
    assert exc.message == ("Project 'X' is being used by a script. I waited 60 seconds. "
                           "Your script did not run and nothing in the project was changed. "
                           "Try again in a minute.")
    _no_jargon(_all_text(exc))
    assert "queue_timeout_seconds (at most 3600)" in exc.detail["next_steps"][2]
    assert "flextools_parse_status" in exc.detail["next_steps"][1]
    assert exc.detail["holder"]["kind"] == "run_module" and exc.detail["ahead"] == 1


@pytest.mark.parametrize("kind,words", [
    ("grammar_scan", "a grammar check"), ("parse", "a parse run, which can take a long time"),
    ("filing", "a run that files parse results")])
def test_the_other_kinds_read_plainly(kind, words):
    exc = pt.ProjectBusy(reason=pq.REASON_PROJECT_TURN, waited_seconds=1, holder={"kind": kind},
                         project="X")
    assert "used by {}.".format(words) in exc.message
    assert ("Try again in a minute" in exc.message) == (kind != "parse")


@pytest.mark.parametrize("caller,said,not_said", [
    ("grammar_scan", "Your grammar check did not run", "Your script"),
    ("parse", "Your parse did not start", "Your script"),
])
def test_the_refusal_never_says_your_script_to_another_caller(caller, said, not_said):
    exc = pt.ProjectBusy(reason=pq.REASON_PROJECT_TURN, waited_seconds=1,
                         holder={"kind": "parse"}, project="X", caller=caller)
    text = _all_text(exc)
    assert said in exc.message and not_said not in text
    assert "queue_timeout_seconds" not in text and "Try again in a minute" not in text
    assert exc.detail["next_steps"][0].startswith("1. A parse run is using this project.")


def _mutex_busy(monkeypatch, project="X", mutex="X_Mutex", live=None):
    monkeypatch.setattr(pt, "_live_lock_holder", lambda name: live)
    return pt.ProjectBusy(reason=pq.REASON_LCM_MUTEX, waited_seconds=60, mutex=mutex,
                          mutex_state="busy", project=project)


def test_a_project_mutex_held_by_fieldworks_says_so(monkeypatch):
    exc = _mutex_busy(monkeypatch, live={"name": "FieldWorks", "pid": 1, "fieldworks": True})
    assert exc.message.startswith("Project 'X' is open in FieldWorks and is busy right now")
    assert "close the project in FieldWorks" in exc.detail["next_steps"][0]
    _no_jargon(_all_text(exc))
    assert exc.detail["mutex"] == "X_Mutex"  # the technical name stays in the detail


def test_a_project_mutex_held_by_another_named_program_names_it(monkeypatch):
    exc = _mutex_busy(monkeypatch, live={"name": "python", "pid": 77, "fieldworks": False})
    assert "in use by python (process 77)" in exc.message
    assert "wait" in exc.message.lower() or "wait" in exc.detail["next_steps"][0].lower()
    _no_jargon(_all_text(exc))


def test_an_unnamed_holder_gets_both_remedies(monkeypatch):
    exc = _mutex_busy(monkeypatch, live=None)
    assert "another program, such as FieldWorks or FLExTools, or by another AI session" in exc.message
    step = exc.detail["next_steps"][0].lower()
    assert "close" in step and "wait" in step


def test_the_machine_wide_mutex_never_says_this_project_is_open(monkeypatch):
    exc = _mutex_busy(monkeypatch, mutex=pq.MACHINE_WS_MUTEX,
                      live={"name": "FieldWorks", "pid": 1, "fieldworks": True})
    text = _all_text(exc)
    assert "opening or closing a FieldWorks project" in text and "Try again in a minute" in text
    assert "holds FieldWorks' shared writing-system lock" in text
    assert "is open in" not in text and "Project 'X'" not in text
    _no_jargon(text)


def test_progress_text_is_plain():
    assert pt._queued_message({"reason": pq.REASON_PROJECT_TURN, "ahead": 1,
                               "holder": {"kind": "parse"}}, "X") == (
        "Waiting for another script or parse run to finish with project X (1 ahead of you)")
    for info in ({"reason": pq.REASON_LCM_MUTEX, "mutex": "X_Mutex"},
                 {"reason": pq.REASON_LCM_MUTEX, "mutex": pq.MACHINE_WS_MUTEX}):
        _no_jargon(pt._queued_message(info, "X"))


def test_queue_timeout_description_is_short_and_leads_with_one_plain_sentence():
    from flextoolsmcp.server.models import RunModuleInput
    text = RunModuleInput.model_fields["queue_timeout_seconds"].description
    assert text.startswith("How many seconds to wait for other work on the same project")
    assert "WILL still run" in text and "300" in text and "60" in text
    assert len(text) < 520
