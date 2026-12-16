#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
#499 T020: the parse worker says `ready` first and opens its project on the
first request, so a failure to open is answered per request.

Before: the worker opened the project before `ready` (inside
`WorkerPool._lock`, which covers every project) and a failure there ended the
process. Now: `_parse_one`, `_drain_resolves` and `_drain_controls` all used
to call `_ensure_project_open` outside their `try`, so a failure killed the
worker loop. Every waiting request gets the error, the worker stays alive and
closed, and the next request tries again. The caller still reads "Failed to
open project ...", and a batch ends at once instead of recording one bad word
per word.

Run with:
    .venv\\Scripts\\python -m pytest -q -m "not requires_flex" tests/test_parse_worker_open_failure.py
"""

import io
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from flextoolsmcp.server.parse import worker_main  # noqa: E402
from flextoolsmcp.server.parse.priority import Priority  # noqa: E402
from flextoolsmcp.server.parse.runner import ParseRunner  # noqa: E402
from flextoolsmcp.server.parse.stages import RunStage  # noqa: E402
from flextoolsmcp.server.parse.worker_client import (  # noqa: E402
    WorkerError,
    WorkerPool,
    WorkerStartupError,
)
from flextoolsmcp.server.parse.worker_main import ParseWorker, _StubBackend  # noqa: E402

PROJECT = "OpenFailure499"
OPEN_ERROR = "stub project would not open"


class _Collector:
    def __init__(self):
        self.messages = []

    def __call__(self, message):
        self.messages.append(message)

    def of_type(self, kind):
        return [m for m in self.messages if m.get("type") == kind]

    def by_request(self):
        return {m["request_id"]: m for m in self.messages if m.get("request_id")}


def _parse(run_id, word, index, **extra):
    message = {
        "type": "parse", "request_id": f"{run_id}:{index}", "run_id": run_id,
        "wordform": word, "level": "plain", "restricted_to": None,
        "priority": int(Priority.TRY_A_WORD), "index_in_run": index,
    }
    message.update(extra)
    return message


def _closed_failing_worker():
    backend = _StubBackend(start_closed=True, open_error=OPEN_ERROR)
    sink = _Collector()
    worker = ParseWorker(PROJECT, backend=backend, idle_timeout=600, emit=sink)
    return worker, backend, sink


# ---------------------------------------------------------------------------
# main(): `ready` comes first; nothing is opened before it
# ---------------------------------------------------------------------------


def test_main_sends_ready_without_opening_the_real_backend(monkeypatch, capsys):
    opened = []

    class _Fake(_StubBackend):
        def __init__(self, project_name):
            super().__init__(start_closed=True)
            opened.append(("new", project_name))

        def open(self):
            opened.append(("open", None))
            super().open()

    monkeypatch.setattr(worker_main, "_RealBackend", _Fake)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # EOF: the worker exits at once
    assert worker_main.main(["--project", PROJECT]) == 0

    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert '"type": "ready"' in lines[0], lines
    assert ("new", PROJECT) in opened
    assert ("open", None) not in opened, "nothing was waiting, so nothing is opened"


# ---------------------------------------------------------------------------
# Every request kind is answered, none kills the loop
# ---------------------------------------------------------------------------

_CONTROLS = [
    {"type": "engine_check", "request_id": "c-engine"},
    {"type": "resolve_scope", "request_id": "c-scope", "scope": {"kind": "words", "value": ["a"]}},
    {"type": "parser_parameters", "request_id": "c-params"},
    {"type": "agent_probe", "request_id": "c-agent"},
    {"type": "filing_gate", "request_id": "c-gate", "probe_word": "a"},
    {"type": "filing_preview", "request_id": "c-preview", "words": ["a"]},
    {"type": "resolve", "request_id": "c-resolve", "run_id": "r", "morphs": []},
]


@pytest.mark.parametrize("message", _CONTROLS, ids=lambda m: m["type"])
def test_each_read_request_gets_the_open_failure_and_the_worker_lives(message):
    worker, backend, sink = _closed_failing_worker()
    worker.handle_message(dict(message))
    worker.handle_message({"type": "shutdown"})
    assert worker.run() == "shutdown"  # the loop was not killed

    answer = sink.by_request()[message["request_id"]]
    assert answer["type"] == "error"
    assert answer["message"].startswith(f"Failed to open project '{PROJECT}'"), answer
    assert OPEN_ERROR in answer["message"]
    assert answer["open_failed"] is True and answer["fatal"] is True
    assert len(sink.by_request()) == 1, "exactly one answer"


def test_a_word_gets_the_open_failure_and_the_worker_lives():
    worker, backend, sink = _closed_failing_worker()
    worker.handle_message(_parse("one", "kata", 0))
    worker.handle_message({"type": "shutdown"})
    assert worker.run() == "shutdown"
    answer = sink.by_request()["one:0"]
    assert answer["type"] == "error" and answer["open_failed"] is True
    assert answer["message"].startswith("Failed to open project")


def test_every_pending_request_is_answered_at_once_not_one_open_each():
    worker, backend, sink = _closed_failing_worker()
    attempts = []
    real_open = backend.open

    def _counting_open():
        attempts.append(1)
        real_open()

    backend.open = _counting_open
    for index in range(5):
        worker.handle_message(_parse("batch", f"w{index}", index, level="batch",
                                     engine_at_submission="HC"))
    worker.handle_message({"type": "engine_check", "request_id": "c-engine"})
    worker.handle_message({"type": "shutdown"})
    worker.run()

    answers = sink.by_request()
    assert set(answers) == {f"batch:{i}" for i in range(5)} | {"c-engine"}
    assert all(a["type"] == "error" for a in answers.values())
    assert len(attempts) == 1, "one failed open answered everything that was waiting"


def test_the_worker_stays_closed_and_a_later_request_tries_again():
    worker, backend, sink = _closed_failing_worker()
    worker.handle_message(_parse("first", "kata", 0))
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert backend.is_open() is False

    backend._open_error = None  # the project can be opened now
    worker.handle_message(_parse("second", "kata", 0))
    worker.run()

    assert sink.by_request()["first:0"]["type"] == "error"
    assert sink.by_request()["second:0"]["type"] == "result"


def test_a_cancelled_run_is_not_opened_for():
    worker, backend, sink = _closed_failing_worker()
    attempts = []
    backend.open = lambda: attempts.append(1)
    worker.handle_message(_parse("gone", "kata", 0))
    worker.handle_message({"type": "cancel", "run_id": "gone"})
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert attempts == []
    assert sink.by_request()["gone:0"]["error_code"] == "parse_job_cancelled"


def test_the_open_failure_does_not_touch_the_filing_workers_behaviour():
    """A worker whose backend is open from the start never opens: unchanged."""
    backend = _StubBackend()  # open at construction, like the filing backends
    sink = _Collector()
    worker = ParseWorker(PROJECT, backend=backend, idle_timeout=600, emit=sink)
    worker.handle_message(_parse("one", "kata", 0))
    worker.handle_message({"type": "shutdown"})
    worker.run()
    assert sink.by_request()["one:0"]["type"] == "result"
    assert backend.open_count == 0


# ---------------------------------------------------------------------------
# Through real child processes: the caller still reads "Failed to open project"
# ---------------------------------------------------------------------------


@pytest.fixture
def failing_stub_env(monkeypatch):
    monkeypatch.setenv("FLEXTOOLSMCP_STUB_OPEN_ERROR", OPEN_ERROR)


async def test_a_real_worker_starts_ready_and_each_read_fails_with_the_open_error(failing_stub_env):
    pool = WorkerPool(stub=True)
    try:
        worker = await pool.get(PROJECT)  # `ready` came first: no startup error
        assert worker.is_running()

        with pytest.raises(WorkerStartupError) as info:
            await worker.check_engine(request_id="e1")
        assert "Failed to open project" in str(info.value)
        assert OPEN_ERROR in str(info.value)

        # the worker is alive and closed: every kind of read gets the same answer
        with pytest.raises(WorkerError, match="Failed to open project"):
            await worker.resolve_scope(request_id="s1", scope={"kind": "words", "value": ["a"]})
        with pytest.raises(WorkerError, match="Failed to open project"):
            await worker.parser_parameters(request_id="p1")
        with pytest.raises(WorkerError, match="Failed to open project"):
            await worker.parse_word(request_id="w1", run_id="r1", wordform="kata")
        with pytest.raises(WorkerError, match="Failed to open project"):
            await worker.resolve_morphs(request_id="m1", run_id="r1", morphs=[])
        assert worker.is_running()
    finally:
        await pool.aclose()


async def test_a_batch_ends_at_once_on_an_open_failure(failing_stub_env, tmp_path):
    pool = WorkerPool(stub=True)
    runner = ParseRunner(pool=pool, record_dir=tmp_path / "runs", grace_window=30.0)
    try:
        words = [f"w{i}" for i in range(6)]
        handle = await runner.start_run(
            project_name=PROJECT, wordforms=words, level="batch", priority=Priority.LOW,
            scope_fingerprint={"scope_kind": "words"}, engine_at_submission="HC",
        )
        assert handle.stage is RunStage.FAILED
        assert handle.words_completed == 0, "not one bad word per word"
        assert handle.results == []
        assert "Failed to open project" in handle.failure.message
    finally:
        await pool.aclose()
