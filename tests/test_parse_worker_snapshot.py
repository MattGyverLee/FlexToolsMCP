#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
#499 T023: a worker that detaches (both sharing modes) reads a SNAPSHOT, so an
old one is reopened before a new run or a control request, unless the project
is known to be unchanged, and never while another run is using it.

In-process worker, stub backend with a settable `project_changed()`.

Run with:
    .venv\\Scripts\\python -m pytest -q -m "not requires_flex" tests/test_parse_worker_snapshot.py
"""

import sys
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from flextoolsmcp.server.parse.priority import Priority  # noqa: E402
from flextoolsmcp.server.parse.worker_loop import ParseWorker  # noqa: E402
from flextoolsmcp.server.parse.worker_backend import _StubBackend  # noqa: E402
from flextoolsmcp.server.parse.worker_turn import WorkerTurn  # noqa: E402


class _Backend(_StubBackend):
    def __init__(self, changed):
        super().__init__(start_closed=True, turn_mode="detached")
        self.changed = changed
        self.change_checks = 0

    def project_changed(self):
        self.change_checks += 1
        return self.changed


class _Sink:
    def __init__(self):
        self.messages = []

    def __call__(self, message):
        self.messages.append(message)

    def of(self, kind):
        return [m for m in self.messages if m.get("type") == kind]


def _worker(changed, with_turn=True):
    sink = _Sink()
    backend = _Backend(changed)
    name = f"Snap499-{uuid.uuid4().hex[:8]}"
    turn = WorkerTurn(name, emit=sink) if with_turn else None
    worker = ParseWorker(name, backend=backend, idle_timeout=600, emit=sink, turn=turn)
    return worker, backend, sink


def _word(worker, run_id, index=0):
    worker.handle_message({
        "type": "parse", "request_id": f"{run_id}:{index}", "run_id": run_id, "wordform": "kata",
        "level": "plain", "restricted_to": None, "priority": int(Priority.TRY_A_WORD),
        "index_in_run": index})


def _serve_one(worker):
    worker._pass_opened = False  # a later pass of the main loop
    worker._parse_one(worker._queue.dequeue())


def _open_old_snapshot(worker):
    """The project open from an earlier request, with no run open now."""
    worker._ensure_project_open()
    worker._index = object()
    worker._load_baseline = {"old": True}


def test_a_new_run_keeps_the_snapshot_when_the_project_is_known_unchanged():
    worker, backend, sink = _worker(False)
    _open_old_snapshot(worker)
    _word(worker, "runB")
    _serve_one(worker)
    assert backend.release_count == 0 and backend.open_count == 1
    assert sink.of("result")


@pytest.mark.parametrize("changed", [True, None], ids=["changed", "unknown"])
def test_a_new_run_reopens_an_old_snapshot_unless_it_is_exactly_unchanged(changed):
    worker, backend, sink = _worker(changed)
    _open_old_snapshot(worker)
    _word(worker, "runB")
    _serve_one(worker)
    assert backend.release_count == 1 and backend.open_count == 2
    assert worker._index is None and worker._load_baseline != {"old": True}  # a reopen drops both
    assert backend.load_count == 1 and sink.of("result"), "the word was parsed on the fresh open"


def test_a_run_never_changes_grammar_part_way():
    worker, backend, sink = _worker(True)
    _open_old_snapshot(worker)
    _word(worker, "runB", 0)
    _word(worker, "runB", 1)
    _serve_one(worker)
    _serve_one(worker)
    assert backend.release_count == 1, "reopened once, at the run's first word"
    assert len(sink.of("result")) == 2


def test_another_open_run_keeps_the_snapshot_even_if_the_project_changed():
    worker, backend, sink = _worker(True)
    _open_old_snapshot(worker)
    _word(worker, "runA", 0)  # runA is open on the wire
    _serve_one(worker)
    assert backend.release_count == 1  # nothing else was open for runA's own first word
    _word(worker, "runB", 0)
    _serve_one(worker)
    assert backend.release_count == 1, "runB joins runA's snapshot"
    assert backend.open_count == 2
    assert len(sink.of("result")) == 2


def test_a_snapshot_opened_for_this_very_request_is_not_checked():
    worker, backend, sink = _worker(True)
    _word(worker, "runB")
    worker._pass_opened = False
    word = worker._queue.dequeue()
    worker._parse_one(word)  # closed: opened inside this pass
    assert backend.open_count == 1 and backend.release_count == 0


def test_a_control_request_reopens_an_old_snapshot_when_no_run_is_open():
    worker, backend, sink = _worker(True)
    _open_old_snapshot(worker)
    worker._pass_opened = False
    worker.handle_message({"type": "engine_check", "request_id": "c1"})
    worker._drain_controls()
    assert backend.release_count == 1 and backend.open_count == 2
    assert sink.of("engine")


def test_a_control_request_keeps_the_snapshot_while_a_run_is_open():
    worker, backend, sink = _worker(True)
    _open_old_snapshot(worker)
    worker._open_runs.add("runA")
    worker._pass_opened = False
    worker.handle_message({"type": "engine_check", "request_id": "c1"})
    worker._drain_controls()
    assert backend.release_count == 0 and sink.of("engine")


def test_a_resolve_settles_its_runs_snapshot_so_the_words_object_numbers_stay_valid():
    worker, backend, sink = _worker(True)
    _open_old_snapshot(worker)
    worker._pass_opened = False
    worker.handle_message({"type": "resolve", "request_id": "q1", "run_id": "runB", "morphs": []})
    worker._drain_resolves()
    assert backend.release_count == 1
    _word(worker, "runB")
    _serve_one(worker)
    assert backend.release_count == 1, "the run's word does not reopen after its own resolve"


def test_a_worker_without_a_turn_never_reopens():
    worker, backend, sink = _worker(True, with_turn=False)
    _open_old_snapshot(worker)
    _word(worker, "runB")
    _serve_one(worker)
    assert backend.release_count == 0 and backend.open_count == 1
