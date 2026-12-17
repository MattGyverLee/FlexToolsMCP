#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
#499 T021: the parse worker takes its project's turn around its open.

Real child processes (the stub backend, asked by environment variable to take
a turn), one queue directory (conftest sets FLEXTOOLSMCP_QUEUE_DIR, children
inherit it), and this test process playing the other server: it holds the
turn, and the worker has to wait.

What is proved here:
  * a held turn delays the open, then the run completes; the server hears
    `turn` queued / acquired / released;
  * cancel, shutdown and stdin-closed are answered while the worker waits, and
    no ticket is left;
  * a worker killed while it keeps the turn frees it; another project's worker
    is not blocked; a run_module-like holder releasing its worker does not
    deadlock with a queued one;
  * time spent queued is not counted against client timeouts or against the
    measurement's bound;
  * a control request that waited too long gets `project_busy`, and the
    handlers pass that code through; QueueError and the off switches behave.

Run with:
    .venv\\Scripts\\python -m pytest -q -m "not requires_flex" tests/test_parse_worker_turn.py
"""

import asyncio
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from flextoolsmcp.server import project_queue as pq  # noqa: E402
from flextoolsmcp.server.handlers.parse import common, try_word  # noqa: E402
from flextoolsmcp.server.handlers.parse.summary import _worker_error_response  # noqa: E402
from flextoolsmcp.server.parse.measure import measure_word  # noqa: E402
from flextoolsmcp.server.parse.priority import Priority  # noqa: E402
from flextoolsmcp.server.parse.runner import ParseRunner  # noqa: E402
from flextoolsmcp.server.parse.worker_client import (  # noqa: E402
    ParseWorkerClient,
    WorkerError,
    WorkerPool,
    _error_from,
)
from flextoolsmcp.server.parse.worker_main import ParseWorker, _StubBackend  # noqa: E402
from flextoolsmcp.server.parse.worker_real_backend import _RealBackend  # noqa: E402
from flextoolsmcp.server.parse.worker_turn import WorkerTurn  # noqa: E402


def _name(label):
    return f"Turn499-{label}-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def stub_turn(monkeypatch):
    """The stub worker takes a turn, like a real read worker that detaches."""
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", "detached")


async def _until(predicate, timeout=15.0, step=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(step)
    return False


def _holder_thread(project, hold_seconds=None):
    """Take the project's turn on a thread; `release()` gives it up. Returns (box, release)."""
    box = {}
    got = threading.Event()
    stop = threading.Event()

    def _run():
        handle = pq.acquire_turn_sync(project)
        box["handle"] = handle
        got.set()
        stop.wait(hold_seconds)
        handle.release()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    assert got.wait(15), "the test could not take the turn"

    def release():
        stop.set()
        thread.join(10)

    return box, release


def _word(worker, run_id, word="kata", index=0):
    return worker.parse_word(
        request_id=f"{run_id}:{index}", run_id=run_id, wordform=word, index_in_run=index)


# ---------------------------------------------------------------------------
# A held turn delays the open; then the run completes
# ---------------------------------------------------------------------------


async def test_a_held_turn_delays_the_open_then_the_run_completes(stub_turn):
    project = _name("delay")
    seen = []
    pool = WorkerPool(stub=True)
    _, release = _holder_thread(project)
    try:
        worker = await pool.get(project)  # `ready` first: no wait here
        worker.turn_listener = seen.append
        task = asyncio.ensure_future(_word(worker, "run1"))
        assert await _until(lambda: any(m["state"] == "queued" for m in seen)), seen
        assert not task.done(), "the word must wait for the turn"
        queued = next(m for m in seen if m["state"] == "queued")
        assert queued["run_ids"] == ["run1"]
        assert queued["reason"] == "project_turn"
        assert queued["stalled"] is False
        assert queued["holder"] is None or isinstance(queued["holder"], dict)
        assert set(queued) >= {"type", "state", "run_ids", "ahead", "holder", "reason",
                               "waited_seconds", "stalled"}
        assert worker.turn_queued

        release()
        result = await asyncio.wait_for(task, 20)
        assert result["wordform"] == "kata"
        states = [m["state"] for m in seen]
        assert "acquired" in states and states.index("acquired") > states.index("queued")
        assert await _until(lambda: "released" in states)
        assert not worker.turn_queued
        assert worker.queued_seconds() > 0
        assert not pq.queue_status(project)["held"], "a detached worker gives the turn back"
    finally:
        release()
        await pool.aclose()


async def test_a_run_is_not_delayed_when_nobody_holds_the_turn(stub_turn):
    project = _name("free")
    seen = []
    pool = WorkerPool(stub=True)
    try:
        worker = await pool.get(project)
        worker.turn_listener = seen.append
        await asyncio.wait_for(_word(worker, "run1"), 20)
        assert [m["state"] for m in seen if m["state"] == "queued"] == [], "never waited"
        assert await _until(lambda: [m["state"] for m in seen][-1:] == ["released"])
    finally:
        await pool.aclose()


# ---------------------------------------------------------------------------
# Cancel, shutdown and stdin-closed while the worker waits
# ---------------------------------------------------------------------------


async def test_cancel_while_queued_answers_the_word_at_once(stub_turn):
    project = _name("cancel")
    pool = WorkerPool(stub=True)
    _, release = _holder_thread(project)
    try:
        worker = await pool.get(project)
        task = asyncio.ensure_future(_word(worker, "run1"))
        assert await _until(lambda: worker.turn_queued)
        started = time.monotonic()
        await worker.cancel_run("run1")
        with pytest.raises(WorkerError) as info:
            await asyncio.wait_for(task, 5)
        assert getattr(info.value, "error_code", None) == "parse_job_cancelled"
        assert time.monotonic() - started < 3.0, "answered while still waiting"
        assert await _until(lambda: pq.queue_status(project)["waiting"] == 0), "ticket dropped"
        assert worker.is_running()

        # still alive: a new run waits its turn and completes when it is free
        release()
        result = await asyncio.wait_for(_word(worker, "run2", index=0), 20)
        assert result["run_id"] == "run2"
    finally:
        release()
        await pool.aclose()


async def test_cancelling_one_run_keeps_waiting_for_the_other(stub_turn):
    project = _name("cancel-one")
    pool = WorkerPool(stub=True)
    _, release = _holder_thread(project)
    try:
        worker = await pool.get(project)
        first = asyncio.ensure_future(_word(worker, "runA"))
        second = asyncio.ensure_future(_word(worker, "runB"))
        assert await _until(lambda: worker.turn_queued)
        await worker.cancel_run("runA")
        with pytest.raises(WorkerError):
            await asyncio.wait_for(first, 5)
        assert not second.done() and worker.turn_queued, "still waiting for run B"
        release()
        assert (await asyncio.wait_for(second, 20))["run_id"] == "runB"
    finally:
        release()
        await pool.aclose()


async def test_shutdown_while_queued_ends_the_wait_and_answers_everything(stub_turn):
    project = _name("shutdown")
    pool = WorkerPool(stub=True)
    _, release = _holder_thread(project)
    try:
        worker = await pool.get(project)
        words = [asyncio.ensure_future(_word(worker, "run1", f"w{i}", i)) for i in range(3)]
        control = asyncio.ensure_future(worker.check_engine(request_id="engine1", timeout=60))
        assert await _until(lambda: worker.turn_queued)
        started = time.monotonic()
        await worker.aclose()
        assert time.monotonic() - started < 4.0, "well inside aclose's 5 s"
        for pending in (*words, control):
            with pytest.raises(WorkerError):
                await asyncio.wait_for(pending, 5)
        assert worker.exit_code == 0, "left by its own shutdown, not killed"
        assert pq.queue_status(project)["waiting"] == 0, "no ticket remains"
    finally:
        release()
        await pool.aclose()


async def test_stdin_closed_while_queued_ends_the_wait(stub_turn):
    project = _name("stdin")
    pool = WorkerPool(stub=True)
    _, release = _holder_thread(project)
    try:
        worker = await pool.get(project)
        task = asyncio.ensure_future(_word(worker, "run1"))
        assert await _until(lambda: worker.turn_queued)
        worker._proc.stdin.close()
        await asyncio.wait_for(worker._proc.wait(), 4)
        assert worker._proc.returncode == 0
        with pytest.raises(WorkerError):
            await asyncio.wait_for(task, 5)
        assert pq.queue_status(project)["waiting"] == 0
    finally:
        release()
        await pool.aclose()


def test_shutdown_while_queued_answers_every_pending_request_with_a_fatal_error():
    project = _name("shutdown-wire")
    sink = _Sink()
    worker, backend = _in_process_worker(project, sink)
    _, release = _holder_thread(project)
    thread = threading.Thread(target=worker.run, daemon=True)
    try:
        for index in range(3):
            worker.handle_message({"type": "parse", "request_id": f"w{index}", "run_id": "run1",
                                   "wordform": f"w{index}", "level": "batch",
                                   "restricted_to": None, "priority": int(Priority.LOW),
                                   "index_in_run": index, "engine_at_submission": "HC"})
        worker.handle_message({"type": "engine_check", "request_id": "engine1"})
        worker.handle_message({"type": "resolve", "request_id": "resolve1", "run_id": "run1",
                               "morphs": []})
        thread.start()
        deadline = time.monotonic() + 15
        while not any(m.get("state") == "queued" for m in sink.messages
                      if m.get("type") == "turn") and time.monotonic() < deadline:
            time.sleep(0.05)
        started = time.monotonic()
        worker.handle_message({"type": "shutdown"})
        thread.join(5)
        assert not thread.is_alive(), "the worker left its wait at once"
        assert time.monotonic() - started < 3.0
        answers = sink.answers()
        assert set(answers) == {"w0", "w1", "w2", "engine1", "resolve1"}
        for answer in answers.values():
            assert answer["type"] == "error" and answer["fatal"] is True
            assert answer["open_failed"] is False
        assert backend.open_count == 0, "nothing was opened"
        assert pq.queue_status(project)["waiting"] == 0, "no ticket remains"
        states = [m["state"] for m in sink.messages if m.get("type") == "turn"]
        assert states[0] == "queued" and states[-1] == "released"
    finally:
        release()
        worker.handle_message({"type": "shutdown"})


# ---------------------------------------------------------------------------
# Who holds the turn, and who is not blocked
# ---------------------------------------------------------------------------


async def test_a_worker_killed_while_it_keeps_the_turn_frees_it(monkeypatch):
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", "attached_unshared")
    project = _name("kill")
    pool = WorkerPool(stub=True)
    try:
        worker = await pool.get(project)
        await asyncio.wait_for(_word(worker, "run1"), 20)
        status = pq.queue_status(project)
        assert status["held"], "attached to an unshared project: the turn is kept"
        assert (status["holder"] or {}).get("kind") == "parse"
        assert (status["holder"] or {}).get("op_id") == "run1"

        await worker.terminate()  # kills the process TREE (the venv python is a launcher)
        assert await _until(lambda: not pq.queue_status(project)["held"], 10)
        again = await asyncio.to_thread(pq.acquire_turn_sync, project, max_wait=5)
        assert again.held
        again.release()
    finally:
        await pool.aclose()


@pytest.mark.parametrize(
    "mode, kept",
    [("detached", False), ("attached_shared", False), ("attached_unshared", True)],
)
async def test_which_turn_is_kept_after_the_open(monkeypatch, mode, kept):
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", mode)
    project = _name("kept-" + mode)
    seen = []
    pool = WorkerPool(stub=True)
    try:
        worker = await pool.get(project)
        worker.turn_listener = seen.append
        await asyncio.wait_for(_word(worker, "run1"), 20)
        await asyncio.sleep(0.3)
        assert pq.queue_status(project)["held"] is kept
        await worker.run_end("run1")  # idle: the worker closes the project
        assert await _until(lambda: not pq.queue_status(project)["held"], 10)
        if kept:
            assert await _until(lambda: seen[-1]["state"] == "released"), seen
            assert seen[-1]["reason"] == "closed"
    finally:
        await pool.aclose()


async def test_another_projects_worker_is_not_blocked(stub_turn):
    blocked, free = _name("blocked"), _name("free-other")
    pool = WorkerPool(stub=True)
    _, release = _holder_thread(blocked)
    try:
        waiting = await pool.get(blocked)
        stuck = asyncio.ensure_future(_word(waiting, "run1"))
        assert await _until(lambda: waiting.turn_queued)
        other = await pool.get(free)
        result = await asyncio.wait_for(_word(other, "run2"), 20)
        assert result["run_id"] == "run2"
        assert not stuck.done(), "the first project is still waiting"
    finally:
        release()
        await pool.aclose()


async def test_a_run_module_like_holder_releasing_the_worker_does_not_deadlock(monkeypatch):
    """The holder takes the turn behind the worker's open, then releases the worker."""
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", "detached")
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_OPEN_SECONDS", "1.5")
    project = _name("release")
    pool = WorkerPool(stub=True)
    try:
        worker = await pool.get(project)
        word = asyncio.ensure_future(_word(worker, "run1"))
        assert await _until(lambda: pq.queue_status(project)["held"]), "the worker is opening"
        # run_module: wait for the turn (behind the worker's open), then release the worker.
        turn = await asyncio.wait_for(asyncio.to_thread(pq.acquire_turn_sync, project), 20)
        try:
            await asyncio.wait_for(pool.release(project), 8)
        finally:
            turn.release()
        assert (await asyncio.wait_for(word, 5))["run_id"] == "run1"
    finally:
        await pool.aclose()


async def test_a_queued_worker_does_not_stop_run_module_releasing_its_own(stub_turn):
    project = _name("release-queued")
    pool = WorkerPool(stub=True)
    box, release = _holder_thread(project)  # this test is the run_module holding the turn
    try:
        worker = await pool.get(project)
        task = asyncio.ensure_future(_word(worker, "run1"))
        assert await _until(lambda: worker.turn_queued)
        started = time.monotonic()
        await asyncio.wait_for(pool.release(project), 8)  # does not wait on the turn it holds
        assert time.monotonic() - started < 5.0
        with pytest.raises(WorkerError):
            await asyncio.wait_for(task, 5)
    finally:
        release()
        await pool.aclose()


# ---------------------------------------------------------------------------
# Queued time is not counted
# ---------------------------------------------------------------------------


async def test_queued_time_does_not_count_against_a_client_timeout(stub_turn):
    project = _name("timeout")
    pool = WorkerPool(stub=True)
    release = lambda: None  # noqa: E731
    try:
        worker = await pool.get(project)  # start-up first, so the hold below is all queue
        _, release = _holder_thread(project, hold_seconds=3.0)
        started = time.monotonic()
        engine = await worker.check_engine(request_id="e1", timeout=1.0)  # 1 s limit, 3 s queued
        assert engine == "HC"
        assert time.monotonic() - started > 2.0, "it really waited"
    finally:
        release()
        await pool.aclose()


async def test_the_timeout_still_fires_when_the_wait_is_not_a_turn_wait():
    client = ParseWorkerClient("Timeout499", stub=True)
    future = asyncio.get_running_loop().create_future()
    started = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await client._await_answer(future, 0.3)
    assert 0.25 < time.monotonic() - started < 2.0
    assert future.cancelled()


async def test_a_queued_interval_is_given_back_to_the_timeout():
    client = ParseWorkerClient("Timeout499", stub=True)
    future = asyncio.get_running_loop().create_future()
    client._on_turn({"type": "turn", "state": "queued"})
    waiter = asyncio.ensure_future(client._await_answer(future, 0.3))
    await asyncio.sleep(0.8)
    assert not waiter.done(), "0.8 s queued does not count against 0.3 s"
    client._on_turn({"type": "turn", "state": "acquired"})
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(waiter, 2.0)
    assert client.queued_seconds() >= 0.7  # sleep(0.8) can return a few ms early


async def test_turn_messages_reach_the_client_and_every_runs_listener():
    client = ParseWorkerClient("Turn499Route", stub=True)
    got = {"a": [], "b": [], "client": []}
    client.listen_to_run("a", got["a"].append)
    client.listen_to_run("b", got["b"].append)
    client.turn_listener = got["client"].append
    message = {"type": "turn", "state": "queued", "run_ids": ["a", "b"], "ahead": 1,
               "holder": None, "reason": "project_turn", "waited_seconds": 0.5,
               "stalled": False}
    client._dispatch(message)
    assert got["a"] == got["b"] == got["client"] == [message]
    assert client.last_turn == message and client.turn_queued


async def test_the_measurement_does_not_count_time_spent_queued(monkeypatch):
    """The open waits behind another server twice; neither wait is the grammar's time."""
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", "detached")
    project = _name("measure")
    pool = WorkerPool(stub=True)
    runner = ParseRunner(pool=pool, record_dir=Path(os.environ["FLEXTOOLSMCP_QUEUE_DIR"]) / "runs",
                         grace_window=0.2)
    _, release_first = _holder_thread(project)
    second = {}
    try:
        measuring = asyncio.ensure_future(
            measure_word(runner, project_name=project, wordform="kata", bound_seconds=2.0))

        def _worker():
            return runner.pool.workers_for(project).get("measurement")

        # the parameter read (the open) is queued behind us: no clock runs yet
        assert await _until(lambda: _worker() is not None and _worker().turn_queued, 30)
        got = threading.Event()
        stop = threading.Event()

        def _take_second():  # queues BEHIND the worker's ticket, takes the turn when it lets go
            handle = pq.acquire_turn_sync(project)
            second["handle"] = handle
            got.set()
            stop.wait(4.0)  # longer than the 2 s bound: the word reopens behind it
            handle.release()

        thread = threading.Thread(target=_take_second, daemon=True)
        thread.start()
        await asyncio.sleep(0.5)
        release_first()
        assert await asyncio.to_thread(got.wait, 20)
        measurement = await asyncio.wait_for(measuring, 40)
        assert measurement.exceeded_bound is False, measurement.to_dict()
        assert measurement.outcome == "completed"
        assert measurement.elapsed_seconds < 2.0, "queued time is not part of the measurement"
        stop.set()
        thread.join(10)
    finally:
        release_first()
        if "handle" in second:
            second["handle"].release()
        await pool.aclose()


# ---------------------------------------------------------------------------
# project_busy for a control request, and the handlers pass it through
# ---------------------------------------------------------------------------


class _Sink:
    def __init__(self):
        self.messages = []

    def __call__(self, message):
        self.messages.append(message)

    def answers(self):
        return {m["request_id"]: m for m in self.messages if m.get("request_id")}


def _in_process_worker(project, sink, **kwargs):
    backend = _StubBackend(start_closed=True, turn_mode=kwargs.pop("turn_mode", "detached"))
    turn = WorkerTurn(project, emit=sink, **kwargs)
    return ParseWorker(project, backend=backend, idle_timeout=600, emit=sink, turn=turn), backend


def test_a_control_request_that_waited_too_long_gets_project_busy_while_a_run_waits():
    project = _name("busy")
    sink = _Sink()
    worker, backend = _in_process_worker(project, sink, control_wait_limit=1.0)
    _, release = _holder_thread(project)
    thread = threading.Thread(target=worker.run, daemon=True)
    try:
        worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                               "wordform": "kata", "level": "plain", "restricted_to": None,
                               "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
        worker.handle_message({"type": "engine_check", "request_id": "engine1"})
        thread.start()
        deadline = time.monotonic() + 15
        while "engine1" not in sink.answers() and time.monotonic() < deadline:
            time.sleep(0.05)
        busy = sink.answers()["engine1"]
        assert busy["error_code"] == "project_busy"
        assert busy["detail"]["reason"] == "project_turn"
        assert busy["detail"]["retryable"] is True and busy["detail"]["max_wait_seconds"] == 1.0
        assert "w1" not in sink.answers(), "the run goes on waiting"

        release()
        deadline = time.monotonic() + 15
        while "w1" not in sink.answers() and time.monotonic() < deadline:
            time.sleep(0.05)
        worker.handle_message({"type": "shutdown"})
        thread.join(20)
        assert sink.answers()["w1"]["type"] == "result"
    finally:
        release()
        worker.handle_message({"type": "shutdown"})


def test_a_parameter_read_sent_as_a_run_wait_has_no_300_second_limit():
    """The measurement's open is its parameter read: it waits like a run (T021 item 10)."""
    project = _name("runwait")
    sink = _Sink()
    worker, backend = _in_process_worker(project, sink, control_wait_limit=1.0)
    _, release = _holder_thread(project)
    thread = threading.Thread(target=worker.run, daemon=True)
    try:
        worker.handle_message({"type": "parser_parameters", "request_id": "params1",
                               "wait": "run"})
        worker.handle_message({"type": "engine_check", "request_id": "engine1"})
        thread.start()
        deadline = time.monotonic() + 15
        while "engine1" not in sink.answers() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert sink.answers()["engine1"]["error_code"] == "project_busy"
        time.sleep(1.5)  # well past the limit
        assert "params1" not in sink.answers(), "still waiting, like a run"

        release()
        deadline = time.monotonic() + 15
        while "params1" not in sink.answers() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert sink.answers()["params1"]["type"] == "parser_parameters"
    finally:
        release()
        worker.handle_message({"type": "shutdown"})
        thread.join(10)


def test_project_busy_from_the_worker_is_passed_through_by_the_handlers():
    sink = _Sink()
    turn = WorkerTurn("Busy499", emit=sink)
    turn._answer_busy("r1", None, 300.0)
    wire = sink.messages[0]
    exc = _error_from(wire, "Busy499")
    assert exc.error_code == "project_busy"
    body = _worker_error_response(exc)[0].text
    assert '"error_code": "project_busy"' in body or '"project_busy"' in body
    assert "retryable" in body


async def test_try_word_passes_a_worker_error_from_the_restriction_resolve_through(monkeypatch):
    sink = _Sink()
    WorkerTurn("Busy499", emit=sink)._answer_busy("r1", None, 300.0)
    exc = _error_from(sink.messages[0], "Busy499")

    async def _boom(project_name, morphs):
        raise exc

    monkeypatch.setattr(common, "_resolve_project", lambda name: ("Busy499", None))
    monkeypatch.setattr(try_word, "_resolve_restriction", _boom)
    monkeypatch.setattr(try_word, "_read_refused_during_filing", lambda project: None)
    response = await try_word.handle_flextools_try_word(
        {"word": "kata", "level": "restricted", "morphs": []})
    assert "project_busy" in response[0].text


# ---------------------------------------------------------------------------
# Switches, errors and who takes a turn at all
# ---------------------------------------------------------------------------


def test_a_stub_worker_under_conftest_never_calls_check_mutexes(monkeypatch):
    assert os.environ["FLEXTOOLSMCP_LCM_MUTEX_CHECK"] == "off"
    calls = []

    def _spy(names, allow_clear=False):
        calls.append(list(names))
        return [{"name": n, "state": pq.STATE_FREE, "cleared": False,
                 "left_abandoned": None, "detail": None} for n in names]

    monkeypatch.setattr(pq, "check_mutexes", _spy)
    sink = _Sink()
    worker, backend = _in_process_worker(_name("nomutex"), sink)
    worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                           "wordform": "kata", "level": "plain", "restricted_to": None,
                           "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert sink.answers()["w1"]["type"] == "result"
    assert calls == [], "the stub took its turn without touching the machine-wide mutex"

    # and the spy would have been called with the check switched on
    monkeypatch.delenv("FLEXTOOLSMCP_LCM_MUTEX_CHECK")
    sink2 = _Sink()
    worker2, _ = _in_process_worker(_name("withmutex"), sink2)
    worker2.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                            "wordform": "kata", "level": "plain", "restricted_to": None,
                            "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
    worker2.handle_message({"type": "shutdown"})
    worker2.run()
    assert calls, "the real checker is used when the switch is off the 'off' value"


def test_the_queue_off_switch_takes_no_turn_and_sends_no_turn_messages(monkeypatch):
    monkeypatch.setenv("FLEXTOOLSMCP_PROJECT_QUEUE", "off")
    project = _name("off")
    sink = _Sink()
    worker, backend = _in_process_worker(project, sink)
    _, release = _holder_thread(project)  # a held turn that must not matter
    try:
        # holding it with the queue off takes no real turn, so hold is a no-op here
        worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                               "wordform": "kata", "level": "plain", "restricted_to": None,
                               "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
        worker.handle_message({"type": "shutdown"})
        worker.run()
    finally:
        release()
    assert sink.answers()["w1"]["type"] == "result"
    assert [m for m in sink.messages if m.get("type") == "turn"] == []


def test_a_queue_error_lets_a_read_go_ahead(monkeypatch):
    def _broken(*args, **kwargs):
        raise pq.QueueError("the queue failed while waiting")

    monkeypatch.setattr(pq, "acquire_turn_sync", _broken)
    sink = _Sink()
    worker, backend = _in_process_worker(_name("qerror"), sink)
    worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                           "wordform": "kata", "level": "plain", "restricted_to": None,
                           "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert sink.answers()["w1"]["type"] == "result"
    assert backend.open_count == 1


def test_a_failed_open_gives_the_turn_back_and_says_so():
    project = _name("openfail")
    sink = _Sink()
    backend = _StubBackend(start_closed=True, open_error="no such project")
    turn = WorkerTurn(project, emit=sink)
    worker = ParseWorker(project, backend=backend, idle_timeout=600, emit=sink, turn=turn)
    worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                           "wordform": "kata", "level": "plain", "restricted_to": None,
                           "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert sink.answers()["w1"]["message"].startswith(f"Failed to open project '{project}'")
    states = [m["state"] for m in sink.messages if m.get("type") == "turn"]
    assert states == ["acquired", "released"]
    assert not pq.queue_status(project)["held"]


def test_only_a_worker_given_a_turn_takes_one(monkeypatch):
    """A worker built without a turn (filing, sandbox, the default stub) never touches the queue."""
    calls = []
    monkeypatch.setattr(pq, "acquire_turn_sync", lambda *a, **k: calls.append(1))
    sink = _Sink()
    backend = _StubBackend(start_closed=True)
    worker = ParseWorker("NoTurn499", backend=backend, idle_timeout=600, emit=sink)
    worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                           "wordform": "kata", "level": "plain", "restricted_to": None,
                           "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert sink.answers()["w1"]["type"] == "result"
    assert calls == []
    from flextoolsmcp.server.filing.worker_filing import FilingWorker, StubFilingBackend

    assert FilingWorker("F499", backend=StubFilingBackend())._turn is None


def test_the_real_backend_reports_what_decides_which_turn_is_kept():
    backend = _RealBackend("Facts499")
    assert backend.turn_facts() == {"detached": False, "shared": None}  # unopened: keep, safe side
    backend._backend_kind = "SharedXMLBackendProvider"
    backend._detached = True
    from flextoolsmcp.server.parse import worker_real_backend as wrb

    assert backend.turn_facts()["detached"] is True
    assert backend.turn_facts()["shared"] is (wrb.SHARED_STORER_NAME == "SharedXMLBackendProvider")
    backend._backend_kind = "XMLBackendProvider"
    backend._detached = False
    assert backend.turn_facts() == {"detached": False, "shared": False}


# ---------------------------------------------------------------------------
# What a caller reads when the project will not open (T020 item 3)
# ---------------------------------------------------------------------------


@pytest.fixture
def open_error_runner(monkeypatch, tmp_path):
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_OPEN_ERROR", "stub project would not open")
    pool = WorkerPool(stub=True)
    runner = ParseRunner(pool=pool, record_dir=tmp_path / "runs", grace_window=30.0)
    monkeypatch.setattr(common, "_resolve_project", lambda name: ("Unopenable499", None))
    monkeypatch.setattr(try_word, "get_runner", lambda: runner)
    monkeypatch.setattr(try_word, "_read_refused_during_filing", lambda project: None)
    yield runner


async def test_try_word_still_reads_failed_to_open_project(open_error_runner):
    try:
        response = await try_word.handle_flextools_try_word({"word": "kata", "level": "plain"})
    finally:
        await open_error_runner.pool.aclose()
    text = response[0].text
    assert "Failed to open project 'Unopenable499'" in text
    assert "stub project would not open" in text
    assert '"error_code": "runtime_error"' in text
    assert '"error_type": "WorkerStartupError"' in text  # as the startup failure had it


async def test_a_measurement_still_reads_failed_to_open_project(open_error_runner):
    try:
        response = await try_word.handle_flextools_try_word(
            {"word": "kata", "level": "plain", "bound_seconds": 5})
    finally:
        await open_error_runner.pool.aclose()
    text = response[0].text
    assert "Failed to open project 'Unopenable499'" in text
    assert '"error_type": "WorkerStartupError"' in text
    assert "measurement" not in text.replace("Failed to open project", "")


async def test_try_word_restricted_reads_failed_to_open_project(open_error_runner):
    from flextoolsmcp.server.models import MorphSpec  # noqa: F401 - the spec the handler builds

    morph = {"headword": "kata", "sense": None, "msa_hvo": None, "position": 0}
    try:
        response = await try_word.handle_flextools_try_word(
            {"word": "kata", "level": "restricted", "morphs": [morph]})
    finally:
        await open_error_runner.pool.aclose()
    assert "Failed to open project 'Unopenable499'" in response[0].text


# ---------------------------------------------------------------------------
# Cycle 6 review findings (B-P1, B-P2a, B-P2b)
# ---------------------------------------------------------------------------


def _wait_for(predicate, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_an_only_if_indexed_resolve_is_answered_at_once_and_never_opens_or_waits():
    """B-P1: a courtesy proposal never waits behind another server, and never opens."""
    project = _name("unindexed")
    sink = _Sink()
    worker, backend = _in_process_worker(project, sink)
    _, release = _holder_thread(project)  # another server holds the turn
    thread = threading.Thread(target=worker.run, daemon=True)
    try:
        worker.handle_message({"type": "resolve", "request_id": "q1", "run_id": "r1",
                               "morphs": [], "only_if_indexed": True})
        thread.start()
        assert _wait_for(lambda: "q1" in sink.answers(), 3.0), "answered while the turn is held"
        answer = sink.answers()["q1"]
        assert answer["type"] == "resolved" and answer["index_ready"] is False
        assert backend.open_count == 0 and not backend.is_open(), "it never opened the project"
        assert [m for m in sink.messages if m.get("type") == "turn"] == [], "never queued"
        assert pq.queue_status(project)["waiting"] == 0
    finally:
        release()
        worker.handle_message({"type": "shutdown"})
        thread.join(20)


def test_an_only_if_indexed_resolve_is_answered_while_a_word_waits_for_the_turn():
    project = _name("unindexed-wait")
    sink = _Sink()
    worker, backend = _in_process_worker(project, sink)
    _, release = _holder_thread(project)
    thread = threading.Thread(target=worker.run, daemon=True)
    try:
        worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                               "wordform": "kata", "level": "plain", "restricted_to": None,
                               "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
        thread.start()
        assert _wait_for(lambda: any(m.get("state") == "queued" for m in sink.messages))
        worker.handle_message({"type": "resolve", "request_id": "q1", "run_id": "r1",
                               "morphs": [], "only_if_indexed": True})
        assert _wait_for(lambda: "q1" in sink.answers(), 3.0), "answered mid-wait"
        assert sink.answers()["q1"]["index_ready"] is False
        assert "w1" not in sink.answers(), "the word still waits"
        release()
        assert _wait_for(lambda: "w1" in sink.answers())
    finally:
        release()
        worker.handle_message({"type": "shutdown"})
        thread.join(20)
    assert sink.answers()["w1"]["type"] == "result"


def _turn_states(sink):
    return [m["state"] for m in sink.messages if m.get("type") == "turn"]


def test_a_queue_error_after_queued_still_says_released(monkeypatch):
    """B-P2a: the client that heard `queued` must hear the end of it."""
    def _broken(project, *, on_wait=None, **kwargs):
        on_wait({"ahead": 1, "waited_seconds": 0.0, "reason": "project_turn"})
        raise pq.QueueError("the queue failed while waiting")

    monkeypatch.setattr(pq, "acquire_turn_sync", _broken)
    sink = _Sink()
    worker, backend = _in_process_worker(_name("qerror2"), sink)
    worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                           "wordform": "kata", "level": "plain", "restricted_to": None,
                           "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert sink.answers()["w1"]["type"] == "result", "the read went ahead"
    assert _turn_states(sink) == ["queued", "released"]


def test_a_failed_holder_write_after_queued_still_says_released(monkeypatch):
    class _Handle:
        warning = None
        degraded = False
        ahead_at_start = 0

        def write_holder(self, *args, **kwargs):
            raise OSError("disk full")

        def release(self):
            pass

    def _acquire(project, *, on_wait=None, **kwargs):
        on_wait({"ahead": 1, "waited_seconds": 0.0, "reason": "project_turn"})
        return _Handle()

    monkeypatch.setattr(pq, "acquire_turn_sync", _acquire)
    sink = _Sink()
    worker, backend = _in_process_worker(_name("holderfail"), sink)
    worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                           "wordform": "kata", "level": "plain", "restricted_to": None,
                           "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert sink.answers()["w1"]["type"] == "error"
    assert _turn_states(sink) == ["queued", "released"]


def test_project_busy_from_the_worker_omits_queue_timeout_seconds():
    """Parse tools have no queue_timeout_seconds; do not suggest raising it."""
    project = _name("busyhint")
    sink = _Sink()
    worker, _backend = _in_process_worker(project, sink, control_wait_limit=0.5)
    _, release = _holder_thread(project)
    thread = threading.Thread(target=worker.run, daemon=True)
    try:
        worker.handle_message({"type": "parse", "request_id": "w1", "run_id": "run1",
                               "wordform": "kata", "level": "plain", "restricted_to": None,
                               "priority": int(Priority.TRY_A_WORD), "index_in_run": 0})
        worker.handle_message({"type": "engine_check", "request_id": "engine1"})
        thread.start()
        deadline = time.monotonic() + 15
        while "engine1" not in sink.answers() and time.monotonic() < deadline:
            time.sleep(0.05)
        detail = sink.answers()["engine1"]["detail"]
        joined = " ".join(detail.get("next_steps") or [])
        assert "queue_timeout_seconds" not in joined.lower()
    finally:
        release()
        worker.handle_message({"type": "shutdown"})
        thread.join(20)


def test_a_request_answered_during_the_wait_is_not_answered_again_when_the_open_fails():
    """B-P2b: exactly one answer each."""
    project = _name("once")
    sink = _Sink()
    backend = _StubBackend(start_closed=True, open_error="no such project")
    turn = WorkerTurn(project, emit=sink, control_wait_limit=0.5)
    worker = ParseWorker(project, backend=backend, idle_timeout=600, emit=sink, turn=turn)
    _, release = _holder_thread(project)
    in_hand = (("c1", "r1", False), ("c2", "r1", True))  # c1 times out, c2 waits like a run
    thread = threading.Thread(target=lambda: worker._open_or_fail(in_hand), daemon=True)
    try:
        thread.start()
        assert _wait_for(lambda: "c1" in sink.answers(), 10), "c1 gets project_busy"
        assert sink.answers()["c1"]["error_code"] == "project_busy"
        release()
        thread.join(20)
    finally:
        release()
    answers = [m for m in sink.messages if m.get("request_id") in ("c1", "c2")]
    assert sorted(m["request_id"] for m in answers) == ["c1", "c2"], answers
    assert next(m for m in answers if m["request_id"] == "c2")["open_failed"] is True


# ---------------------------------------------------------------------------
# T026: a detached worker on a shared project is a registered reader, per OPEN
# ---------------------------------------------------------------------------


def _me_registered(project):
    return os.getpid() in pq.registered_reader_pids(project)


def _worker_with_mode(mode):
    project = _name("reader")
    sink = _Sink()
    backend = _StubBackend(start_closed=True, turn_mode=mode)
    worker = ParseWorker(project, backend=backend, idle_timeout=600, emit=sink,
                         turn=WorkerTurn(project, emit=sink))
    return project, worker


def test_a_detached_shared_worker_registers_once_per_open_and_closes_with_the_project():
    project, worker = _worker_with_mode("detached")
    assert not _me_registered(project)
    worker._ensure_project_open()
    assert _me_registered(project)
    files = [n for n in os.listdir(pq._queue_dir_checked(project, None)[0]) if n.endswith(".reader")]
    assert len(files) == 1
    worker._close_project()
    assert not _me_registered(project), "closed with the project"
    worker._ensure_project_open()  # a second open: one entry again, not two
    files = [n for n in os.listdir(pq._queue_dir_checked(project, None)[0]) if n.endswith(".reader")]
    assert len(files) == 1
    worker.release()
    assert not _me_registered(project)


@pytest.mark.parametrize("mode", ["attached_shared", "attached_unshared", "detached_unshared"])
def test_only_a_detached_worker_on_a_shared_project_registers(mode):
    project, worker = _worker_with_mode(mode)
    worker._ensure_project_open()
    try:
        assert not _me_registered(project)
    finally:
        worker.release()


def test_a_worker_that_reopens_attached_is_no_longer_a_registered_reader():
    project, worker = _worker_with_mode("detached")
    worker._ensure_project_open()
    assert _me_registered(project)
    worker._close_project()
    worker._backend._turn_mode = "attached_shared"  # the next open could not detach
    worker._ensure_project_open()
    try:
        assert not _me_registered(project), "a leftover entry would let the clear rule trust it"
    finally:
        worker.release()


def test_a_failed_open_registers_nothing():
    project = _name("readerfail")
    sink = _Sink()
    backend = _StubBackend(start_closed=True, open_error="no such project")
    worker = ParseWorker(project, backend=backend, idle_timeout=600, emit=sink,
                         turn=WorkerTurn(project, emit=sink))
    with pytest.raises(RuntimeError):
        worker._ensure_project_open()
    assert not _me_registered(project)


def test_run_module_reads_do_not_register():
    from flextoolsmcp.server import runner_detach

    text = open(runner_detach.__file__, encoding="utf-8").read()
    assert "register_detached_reader" not in text
