#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
T027 (#500): the commit-log guard of a detached reader on a shared project.

While a detached reader is attached, LCM cannot trim the shared commit log;
when it is full, other processes' saves fail. At each word boundary a detached
worker on a shared project therefore reads LogLength and the log size; over
`lcm_storer.COMMIT_LOG_LIMIT` the word is not parsed and the run fails with
`runtime_error` / `CommitLogFilling` (an uncoded error would be one bad word).
Mock only: no FieldWorks.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from flextoolsmcp.server.parse import lcm_storer  # noqa: E402
from flextoolsmcp.server.parse import worker_real_backend as wrb  # noqa: E402
from flextoolsmcp.server.parse.lcm_storer import CommitState, SHARED_STORER_NAME  # noqa: E402
from flextoolsmcp.server.parse.priority import Priority  # noqa: E402
from flextoolsmcp.server.parse.runner import ParseRunner  # noqa: E402
from flextoolsmcp.server.parse.worker_client import WorkerError  # noqa: E402
from flextoolsmcp.server.parse.worker_main import ParseWorker, _StubBackend  # noqa: E402


def _state(length, size):
    return CommitState(5, 5, length, size)


@pytest.fixture
def reads(monkeypatch):
    def set_state(state):
        monkeypatch.setattr(lcm_storer, "read_commit_state", lambda cache, attempts=3: state)
    return set_state


def test_the_limit_is_half_and_is_a_module_constant(reads):
    assert lcm_storer.COMMIT_LOG_LIMIT == 0.5
    reads(_state(40, 100))
    assert lcm_storer.commit_log_filling(object()) is False
    reads(_state(60, 100))
    assert lcm_storer.commit_log_filling(object()) is True


def test_a_test_can_lower_the_limit(reads, monkeypatch):
    reads(_state(10, 100))
    monkeypatch.setattr(lcm_storer, "COMMIT_LOG_LIMIT", 0.05)
    assert lcm_storer.commit_log_filling(object()) is True


@pytest.mark.parametrize("state", [None, _state(None, 100), _state(60, None), _state(60, 0)])
def test_an_unreadable_value_means_carry_on(reads, state):
    reads(state)
    assert lcm_storer.commit_log_filling(object()) is False


def test_an_unreadable_value_is_logged_once_per_worker(monkeypatch):
    """T028: "cannot tell" is False for the run, but it is said, once, in the worker's log."""
    logs = []
    monkeypatch.setattr(wrb, "_log", logs.append)
    monkeypatch.setattr(lcm_storer, "read_commit_state", lambda cache, attempts=3: None)
    backend = wrb._RealBackend("P")
    backend._project = type("Pr", (), {"project": object()})()
    backend._backend_kind = SHARED_STORER_NAME
    backend._detached = True
    for _ in range(5):
        assert backend.commit_log_filling() is False
    assert len([m for m in logs if "commit-log guard" in m]) == 1
    backend._close_project()  # a reopen is still the same worker: still once
    backend._project = type("Pr", (), {"CloseProject": lambda self: None, "project": object()})()
    backend._detached = True
    assert backend.commit_log_filling() is False
    assert len([m for m in logs if "commit-log guard" in m]) == 1


def test_a_readable_value_is_not_logged(monkeypatch):
    logs = []
    monkeypatch.setattr(wrb, "_log", logs.append)
    monkeypatch.setattr(lcm_storer, "read_commit_state", lambda cache, attempts=3: _state(10, 100))
    backend = wrb._RealBackend("P")
    backend._project = type("Pr", (), {"project": object()})()
    backend._backend_kind = SHARED_STORER_NAME
    backend._detached = True
    assert backend.commit_log_filling() is False
    assert logs == []


def test_the_message_says_saved_only_when_words_were_saved():
    from flextoolsmcp.server.parse.worker_loop import CommitLogFilling

    none = CommitLogFilling(0).detail["message"]
    assert "No result was recorded." in none and "saved" not in none
    some = CommitLogFilling(3).detail["message"]
    assert "The 3 word(s) checked before this point are saved." in some
    assert "No result was recorded" not in some
    assert "Wait a minute" not in some and "edited too heavily" in some


def test_a_run_that_finished_words_says_they_are_saved():
    backend = _Filling()
    backend.filling = False
    emitted = []
    worker = ParseWorker("P", backend=backend, idle_timeout=5, emit=emitted.append)
    _send(worker, "A", ["a1", "a2", "a3"])
    worker._parse_one(worker._queue.dequeue())  # a1 is parsed
    backend.filling = True
    worker._parse_one(worker._queue.dequeue())  # a2 trips the guard
    error = [m for m in emitted if m["type"] == "error"][0]
    assert "The 1 word(s) checked before this point are saved." in error["message"]


def test_the_check_never_raises(monkeypatch):
    def boom(cache, attempts=3):
        raise RuntimeError("x")
    monkeypatch.setattr(lcm_storer, "read_commit_state", boom)
    assert lcm_storer.commit_log_filling(object()) is False


@pytest.mark.parametrize("kind,detached,expect_read", [
    (SHARED_STORER_NAME, True, True),
    (SHARED_STORER_NAME, False, False),
    ("XMLBackendProvider", True, False),
    (None, True, False),
])
def test_only_a_detached_reader_on_a_shared_backend_reads_the_log(
        monkeypatch, kind, detached, expect_read):
    calls = []
    monkeypatch.setattr(lcm_storer, "commit_log_filling_state",
                        lambda cache: calls.append(1) or True)
    backend = wrb._RealBackend("P")
    backend._project = type("Pr", (), {"project": object()})()
    backend._backend_kind = kind
    backend._detached = detached
    assert backend.commit_log_filling() is expect_read
    assert bool(calls) is expect_read


# ---------------------------------------------------------------------------
# The worker loop: every word, two runs sharing the worker
# ---------------------------------------------------------------------------


class _Filling(_StubBackend):
    def __init__(self):
        super().__init__()
        self.filling = True
        self.parsed = []

    def commit_log_filling(self):
        return self.filling

    def parse(self, wordform, level, restricted_to=None, *, vernacular_ws=None):
        self.parsed.append(wordform)
        return super().parse(wordform, level, restricted_to, vernacular_ws=vernacular_ws)

    def release(self):
        self._project_open = False
        self.release_count += 1


def _send(worker, run_id, words, n0=0):
    for i, w in enumerate(words):
        worker.handle_message({"type": "parse", "request_id": f"{run_id}{i}", "run_id": run_id,
                               "wordform": w, "level": "plain", "priority": int(Priority.LOW),
                               "index_in_run": i})


def _run_once(worker):
    worker._draining.set()
    worker.run()


def test_two_runs_trip_on_their_own_and_the_project_closes_only_when_none_is_open():
    backend = _Filling()
    emitted = []
    worker = ParseWorker("P", backend=backend, idle_timeout=5, emit=emitted.append)
    _send(worker, "A", ["a1", "a2"])
    _send(worker, "B", ["b1"])
    _run_once(worker)

    errors = [m for m in emitted if m["type"] == "error"]
    assert [m["run_id"] for m in errors] == ["A", "A", "B"], "every word is checked"
    assert {m["error_code"] for m in errors} == {"runtime_error"}
    assert errors[0]["detail"]["error_type"] == "CommitLogFilling"
    assert errors[0]["detail"]["message"].endswith(
        "No result was recorded. Start the run again; it will read the project as it is now. "
        "If it stops again, wait until the large edit has finished."), errors[0]["detail"]["message"]
    assert not [m for m in emitted if m["type"] == "result"]
    assert backend.parsed == [], "no word was parsed"
    assert backend.is_open() and backend.release_count == 0, (
        "never closed under an open run: it must trip on its own")

    worker.handle_message({"type": "run_end", "run_id": "A"})
    worker._release_if_idle()
    assert backend.is_open(), "B is still open"
    worker.handle_message({"type": "run_end", "run_id": "B"})
    worker._release_if_idle()
    assert not backend.is_open() and backend.release_count == 1

    backend.filling = False
    opens = backend.open_count
    emitted.clear()
    _send(worker, "C", ["c1"])
    _run_once(worker)
    assert backend.open_count == opens + 1, "a later run reopens the project"
    assert [m["wordform"] for m in emitted if m["type"] == "result"] == ["c1"]
    assert backend.parsed == ["c1"]


def test_the_check_runs_on_every_word_even_when_the_change_check_returns_early():
    backend = _Filling()
    backend.filling = False
    backend.project_changed = lambda: True      # reported once, then _observe returns early
    seen = []
    backend.commit_log_filling = lambda: seen.append(1) or False
    emitted = []
    worker = ParseWorker("P", backend=backend, idle_timeout=5, emit=emitted.append)
    _send(worker, "A", ["a1", "a2", "a3"])
    _run_once(worker)
    assert len(seen) == 3
    assert len([m for m in emitted if m["type"] == "result"]) == 3


def test_the_default_backend_never_reports_a_full_log():
    assert _StubBackend().commit_log_filling() is False


# ---------------------------------------------------------------------------
# The server: a coded worker error ends the run failed, results so far kept
# ---------------------------------------------------------------------------


class _FillsAfterOne:
    def __init__(self):
        self.n = 0

    def listen_to_run(self, run_id, listener):
        pass

    def stop_listening(self, run_id):
        pass

    def is_running(self):
        return True

    async def parse_word(self, **kwargs):
        self.n += 1
        if self.n > 1:
            err = WorkerError("too much changed")
            err.error_code = "runtime_error"
            err.detail = {"error_code": "runtime_error", "error_type": "CommitLogFilling"}
            raise err
        return {"parse": {"parsed": True, "analysis_count": 1}, "trace_xml": None}

    async def cancel_run(self, run_id):
        pass


class _Pool:
    def __init__(self, worker):
        self.worker = worker

    async def get(self, name):
        return self.worker

    def peek(self, name):
        return self.worker

    async def aclose(self):
        pass


async def test_a_coded_error_ends_the_run_failed_and_keeps_earlier_results(tmp_path):
    runner = ParseRunner(pool=_Pool(_FillsAfterOne()), record_dir=tmp_path / "runs",
                         grace_window=0.01)
    handle = await runner.start_run(project_name="P", wordforms=["a", "b", "c"], level="batch",
                                    engine_at_submission="HC")
    await handle.done.wait()
    assert handle.stage.value == "failed"
    assert len(handle.results) == 1, "the word parsed before the guard tripped is kept"
    assert handle.failure is not None
    assert "runtime_error" in json.dumps(handle.failure.to_dict()), handle.failure.to_dict()
