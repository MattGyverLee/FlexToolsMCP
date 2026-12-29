#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
#514 (project-access-queue CP4, T030-T032, T034): filing waits its turn.

Real child processes (the stub workers, told by environment variable how
sharing behaves), one queue directory (conftest sets
FLEXTOOLSMCP_QUEUE_DIR, children inherit it), and this test process playing
the other server where a held turn is needed.

What is proved here:
  * T030: a held turn delays `filing_setup` (the writable open), the holder
    record names the filing run, sharing ON lets the turn go after the open
    and retakes it for the close, sharing OFF keeps it for the whole job;
    the close turn waits at most its limit, then closes anyway (D6.6), and
    a queue failure refuses a write instead of opening without the turn;
  * T031: a confirmed filing takes a short server-held turn for its access
    check and backup, releases it, and repeats the gate on a freshly opened
    project (a short-lived gate worker, released after);
  * T032: `run_module` (a turn holder), `try_word`, `parse_text` (a batch)
    and filing at once on one project, from two servers, in both sharing
    modes, with an overall time limit -- nothing gets stuck;
  * T034: the HermitCrab check is repeated at each filing gate pass.

Live filing on Target and a sandbox (T033) is NOT proved here: no live
FieldWorks from the test environment. That stays a human check.
"""

import asyncio
import threading
import time
import uuid
from types import SimpleNamespace

import pytest

import filing_fakes
from filing_fakes import PROJECT, FakeFilingWorker, FakeReadWorker, analysis, call, filing_args
from flextoolsmcp.server import project_queue as pq
from flextoolsmcp.server.filing.client import FILING_ROLE
from flextoolsmcp.server.handlers.parse import filing as filing_handler
from flextoolsmcp.server.parse.worker_client import WorkerPool
from flextoolsmcp.server.parse.worker_turn import WorkerTurn
from flextoolsmcp.server.parser_probe import ParserEngineMismatchError
from flextoolsmcp.server.project_turn import ProjectBusy

filing_env = filing_fakes.filing_env


def _name(label):
    return f"Filing514-{label}-{uuid.uuid4().hex[:8]}"


async def _until(predicate, timeout=15.0, step=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(step)
    return False


def _holder_thread(project):
    """Take the project's turn on a thread; `release()` gives it up."""
    got = threading.Event()
    stop = threading.Event()

    def _run():
        handle = pq.acquire_turn_sync(project)
        got.set()
        stop.wait(30)
        handle.release()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    assert got.wait(15), "the test could not take the turn"

    def release():
        stop.set()
        thread.join(10)

    return release


async def _filing_worker(pool, project):
    return await pool.get(project, role=FILING_ROLE)


async def _setup(worker, tmp_path, run_id="file1"):
    return await worker.filing_setup(
        request_id=f"setup:{run_id}", run_id=run_id,
        setup={"record_root": str(tmp_path / "runs" / run_id),
               "projection": {}, "overwrites": {}, "gate_reference": {}})


async def _file_word(worker, run_id="file1", index=0, word="kata"):
    return await worker.parse_word(
        request_id=f"{run_id}:{index}", run_id=run_id, wordform=word,
        level="file", index_in_run=index)


async def _commit(worker, run_id="file1"):
    return await worker.filing_commit(request_id=f"commit:{run_id}", run_id=run_id)


# ---------------------------------------------------------------------------
# T030: the filing worker takes the turn
# ---------------------------------------------------------------------------

async def test_a_held_turn_delays_the_filing_open_sharing_on(monkeypatch, tmp_path):
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", "attached_shared")
    project = _name("on")
    pool = WorkerPool(stub=True)
    release = _holder_thread(project)
    try:
        worker = await _filing_worker(pool, project)  # ready first: no wait
        seen = []
        worker.turn_listener = seen.append
        task = asyncio.ensure_future(_setup(worker, tmp_path))
        assert await _until(lambda: any(m["state"] == "queued" for m in seen)), seen
        assert not task.done(), "the writable open waits for its turn"
        release()
        answer = await asyncio.wait_for(task, 20)
        assert answer["type"] == "filing_ready"
        # Sharing ON: the turn was for the open only.
        assert await _until(lambda: not pq.queue_status(project)["held"])
        result = await asyncio.wait_for(_file_word(worker), 20)
        assert result["parse"]["filing"]["outcome"] == "filed"
        committed = await asyncio.wait_for(_commit(worker), 20)
        assert committed["ok"] is True
        assert not pq.queue_status(project)["held"]
    finally:
        release()
        await pool.aclose()


async def test_filing_keeps_the_turn_for_the_whole_job_sharing_off(monkeypatch, tmp_path):
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", "attached_unshared")
    project = _name("off")
    pool = WorkerPool(stub=True)
    try:
        worker = await _filing_worker(pool, project)
        await asyncio.wait_for(_setup(worker, tmp_path), 20)
        status = pq.queue_status(project)
        assert status["held"], "sharing OFF: the turn is kept while writing"
        assert (status["holder"] or {}).get("kind") == "filing"
        assert (status["holder"] or {}).get("op_id") == "file1"
        await asyncio.wait_for(_file_word(worker), 20)
        assert pq.queue_status(project)["held"]
        committed = await asyncio.wait_for(_commit(worker), 20)
        assert committed["ok"] is True
        assert await _until(lambda: not pq.queue_status(project)["held"])
    finally:
        await pool.aclose()


async def test_the_filing_close_retakes_the_turn_sharing_on(monkeypatch, tmp_path):
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", "attached_shared")
    project = _name("close")
    pool = WorkerPool(stub=True)
    release = None
    try:
        worker = await _filing_worker(pool, project)
        await asyncio.wait_for(_setup(worker, tmp_path), 20)
        await asyncio.wait_for(_file_word(worker), 20)
        release = _holder_thread(project)
        task = asyncio.ensure_future(_commit(worker))
        await asyncio.sleep(0.6)
        assert not task.done(), "the close waits for its turn (the save already ran)"
        release()
        release = None
        committed = await asyncio.wait_for(task, 20)
        assert committed["ok"] is True
    finally:
        if release is not None:
            release()
        await pool.aclose()


def test_the_close_turn_waits_at_most_its_limit_then_closes_anyway():
    """D6.6: the last save never depends on a turn."""
    project = _name("close-limit")
    release = _holder_thread(project)
    closed = []
    try:
        turn = WorkerTurn(project, kind="filing", write=True, emit=lambda m: None)
        started = time.monotonic()
        turn.close_after_save(lambda: closed.append(True), max_wait=0.3)
        assert closed == [True], "closed anyway once the limit passed"
        assert time.monotonic() - started < 5.0
    finally:
        release()


def test_a_queue_failure_refuses_a_write_instead_of_opening(monkeypatch):
    """D1: a read goes ahead on QueueError; a filing write must not."""
    opened = []

    class _Backend:
        def open(self):
            opened.append(True)

        def is_open(self):
            return bool(opened)

        def turn_facts(self):
            return {"detached": False, "shared": True}

    def _boom(*args, **kwargs):
        raise pq.QueueError("queue directory unwritable")

    monkeypatch.setattr(pq, "acquire_turn_sync", _boom)
    turn = WorkerTurn(_name("queue-error"), kind="filing", write=True,
                      emit=lambda m: None)
    worker = SimpleNamespace(_backend=_Backend())
    with pytest.raises(ProjectBusy) as info:
        turn.open_project(worker, (("setup1", "file1", False),))
    assert info.value.detail["reason"] == "queue_error"
    assert opened == [], "nothing was opened for writing"


# ---------------------------------------------------------------------------
# T031: the confirmed gate's short turn and fresh-open re-check
# ---------------------------------------------------------------------------

async def test_confirmed_filing_short_turn_then_fresh_gate(filing_env, monkeypatch):
    words = ["w1", "w2"]
    filing_env.install(
        FakeReadWorker(facts={w: [analysis(f"a-{w}")] for w in words}),
        FakeFilingWorker(),
    )
    first = await call(filing_args(scope_value=words))
    assert first["error_code"] == "confirmation_required", first

    backup_turn = {}
    real_backup = filing_handler._take_filing_backup

    def _backup(project_name, decision, send_receive):
        status = pq.queue_status(project_name)
        backup_turn["held"] = status["held"]
        backup_turn["kind"] = (status["holder"] or {}).get("kind")
        return real_backup(project_name, decision, send_receive)

    monkeypatch.setattr(filing_handler, "_take_filing_backup", _backup)

    release = _holder_thread(PROJECT)
    try:
        task = asyncio.ensure_future(call(
            filing_args(scope_value=words, confirmed=True, plan_id=first["plan_id"])))
        await asyncio.sleep(0.6)
        assert not task.done(), "the confirmed call waits for its short turn"
        assert backup_turn == {}, "no backup before the turn is taken"
        release()
        started = await asyncio.wait_for(task, 20)
    finally:
        release()
    assert started["filing"] == "started", started
    assert backup_turn == {"held": True, "kind": "filing"}, backup_turn
    assert started.get("queue", {}).get("waited_seconds", 0) > 0, started
    # The gate ran at preview, at the confirmed recompute, and once more on
    # the fresh open; the short-lived gate worker was released after.
    assert filing_env.read.calls.count("filing_gate") == 3, filing_env.read.calls
    gate_roles = [role for _name_, role in filing_env.pool.released
                  if role and str(role).startswith("filing_gate:")]
    assert len(gate_roles) == 1, filing_env.pool.released
    handle = filing_env.runner.get(started["run_id"])
    await asyncio.wait_for(handle.done.wait(), timeout=10)


# ---------------------------------------------------------------------------
# T032: everything at once, two servers, both sharing modes
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["detached", "detached_unshared"])
async def test_run_module_try_word_parse_text_and_filing_at_once(
        monkeypatch, tmp_path, mode):
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_TURN", mode)
    project = _name("all-" + mode)
    # Two servers: two pools, each spawning its own workers.
    server_a = WorkerPool(stub=True, parse_delay=0.3)
    server_b = WorkerPool(stub=True, parse_delay=0.1)
    try:
        batch_worker = await server_a.get(project)
        filing_worker = await _filing_worker(server_b, project)
        try_worker = await server_b.get(project)

        async def _batch():
            results = []
            for index, word in enumerate(["kata", "kirim", "kosong"]):
                results.append(await batch_worker.parse_word(
                    request_id=f"batch1:{index}", run_id="batch1",
                    wordform=word, level="batch", index_in_run=index))
            return results

        async def _filing():
            await _setup(filing_worker, tmp_path)
            filed = [await _file_word(filing_worker, index=i, word=w)
                     for i, w in enumerate(["kata", "kirim"])]
            committed = await _commit(filing_worker)
            return filed, committed

        async def _try_word():
            return await try_worker.parse_word(
                request_id="try1:0", run_id="try1", wordform="kata",
                level="plain", index_in_run=0)

        def _run_module():
            # A write run: takes the turn, holds it for its run, lets go.
            handle = pq.acquire_turn_sync(project, max_wait=25)
            try:
                handle.write_holder("run_module", "op1")
                time.sleep(0.4)
            finally:
                handle.release()
            return True

        batch, filing, tried, ran = await asyncio.wait_for(
            asyncio.gather(
                _batch(), _filing(), _try_word(),
                asyncio.to_thread(_run_module)),
            timeout=30)
        assert len(batch) == 3
        filed, committed = filing
        assert all(r["parse"]["filing"]["outcome"] == "filed" for r in filed)
        assert committed["ok"] is True
        assert tried["run_id"] == "try1"
        assert ran is True
        assert await _until(lambda: not pq.queue_status(project)["held"], 10)
    finally:
        await server_a.aclose()
        await server_b.aclose()


# ---------------------------------------------------------------------------
# T034: the HermitCrab check at each filing gate pass
# ---------------------------------------------------------------------------

def test_the_gate_pass_repeats_the_hermitcrab_check():
    from flextoolsmcp.server.filing.worker_filing import FilingBackend

    backend = FilingBackend(_name("gate"))
    backend._project = SimpleNamespace(lp=SimpleNamespace(
        MorphologicalDataOA=SimpleNamespace(ActiveParser="XAmple")))
    with pytest.raises(ParserEngineMismatchError) as info:
        backend._check_gate(time.time(), result=object())
    assert info.value.detail["error_code"] == "parser_engine_mismatch"
    assert info.value.detail["configured_engine"] == "XAmple"
