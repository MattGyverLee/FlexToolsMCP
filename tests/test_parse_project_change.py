#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#500: a result says so when the project changed after the worker opened it.

Mock tests only. Covers, in order: the commit-log and `.fwdata` reads (three
values, never "unchanged" by accident), the worker loop (at a word boundary,
before the result, once per run, never breaking a parse), the client and
runner path, and the three response surfaces (a single try_word result, parse
status, the run log summary) plus the batch block.
"""

import asyncio
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from flextoolsmcp.server.handlers import parse as parse_handler  # noqa: E402
from flextoolsmcp.server.models import ParseLogInput  # noqa: E402
from flextoolsmcp.server.parse import lcm_storer, project_change  # noqa: E402
from flextoolsmcp.server.parse import worker_real_backend as wrb  # noqa: E402
from flextoolsmcp.server.parse.lcm_storer import CommitState, SHARED_STORER_NAME  # noqa: E402
from flextoolsmcp.server.parse.priority import Priority  # noqa: E402
from flextoolsmcp.server.parse.project_change import PROJECT_CHANGED_WARNING  # noqa: E402
from flextoolsmcp.server.parse.runner import ParseRunner  # noqa: E402
from flextoolsmcp.server.parse.worker_client import ParseWorkerClient  # noqa: E402
from flextoolsmcp.server.parse.worker_main import ParseWorker, _StubBackend  # noqa: E402

# ---------------------------------------------------------------------------
# lcm_storer.read_commit_state: three values, a torn read is unknown
# ---------------------------------------------------------------------------


def _reads(monkeypatch, *items):
    """Make `_read_commit_state_once` return / raise each item in turn."""
    queue = list(items)

    def once(cache):
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(lcm_storer, "_read_commit_state_once", once)


def test_two_agreeing_reads_are_trusted(monkeypatch):
    _reads(monkeypatch, CommitState(7, 5))
    assert lcm_storer.read_commit_state(object()) == CommitState(7, 5)


def test_a_torn_read_is_unknown(monkeypatch):
    _reads(monkeypatch, CommitState(7, 5), CommitState(8, 5), CommitState(9, 5))
    assert lcm_storer.read_commit_state(object()) is None


def test_a_read_that_settles_is_trusted(monkeypatch):
    _reads(monkeypatch, CommitState(7, 5), CommitState(8, 5), CommitState(8, 5))
    assert lcm_storer.read_commit_state(object()) == CommitState(8, 5)


@pytest.mark.parametrize(
    "item",
    [RuntimeError("fields gone"), CommitState(-1, 0), CommitState(3, 4)],
)
def test_a_failed_or_implausible_read_is_unknown(monkeypatch, item):
    _reads(monkeypatch, item)
    assert lcm_storer.read_commit_state(object()) is None


# ---------------------------------------------------------------------------
# project_changed_since_open
# ---------------------------------------------------------------------------


def _state(monkeypatch, value):
    monkeypatch.setattr(project_change, "read_commit_state", lambda cache: value)


def test_sharing_on_changed_when_the_log_is_ahead_of_our_peer(monkeypatch):
    _state(monkeypatch, CommitState(9, 8))
    assert project_change.project_changed_since_open(
        object(), SHARED_STORER_NAME, "P", None) is True


def test_sharing_on_unchanged_when_our_peer_has_seen_everything(monkeypatch):
    _state(monkeypatch, CommitState(8, 8))
    assert project_change.project_changed_since_open(
        object(), SHARED_STORER_NAME, "P", None) is False


def test_sharing_on_unreadable_log_is_unknown_not_unchanged(monkeypatch):
    _state(monkeypatch, None)
    assert project_change.project_changed_since_open(
        object(), SHARED_STORER_NAME, "P", None) is None


def test_an_unreadable_backend_type_is_unknown():
    assert project_change.project_changed_since_open(object(), None, "P", (1, 2)) is None


def test_sharing_off_compares_size_and_mtime(monkeypatch):
    monkeypatch.setattr(project_change, "stat_fwdata", lambda name: (100, 5))
    check = lambda before: project_change.project_changed_since_open(  # noqa: E731
        object(), "XMLBackendProvider", "P", before)
    assert check((100, 5)) is False
    assert check((101, 5)) is True      # size differs
    assert check((100, 6)) is True      # mtime differs
    assert check(None) is None          # nothing noted before the open


def test_sharing_off_unreadable_file_is_unknown(monkeypatch):
    monkeypatch.setattr(project_change, "stat_fwdata", lambda name: None)
    assert project_change.project_changed_since_open(
        object(), "XMLBackendProvider", "P", (1, 2)) is None


def test_stat_fwdata_reads_a_real_file(monkeypatch, tmp_path):
    from flextoolsmcp.server import project_discovery

    f = tmp_path / "P.fwdata"
    f.write_bytes(b"abc")
    monkeypatch.setattr(project_discovery, "get_project_fwdata_path", lambda name: f)
    assert project_change.stat_fwdata("P")[0] == 3
    monkeypatch.setattr(project_discovery, "get_project_fwdata_path", lambda name: None)
    assert project_change.stat_fwdata("P") is None

    def boom(name):
        raise OSError("gone")

    monkeypatch.setattr(project_discovery, "get_project_fwdata_path", boom)
    assert project_change.stat_fwdata("P") is None


def test_the_check_never_raises(monkeypatch):
    def boom(cache):
        raise RuntimeError("x")

    monkeypatch.setattr(project_change, "read_commit_state", boom)
    assert project_change.project_changed_since_open(
        object(), SHARED_STORER_NAME, "P", None) is None


# ---------------------------------------------------------------------------
# _RealBackend wiring
# ---------------------------------------------------------------------------


def test_the_backend_reports_unknown_before_it_has_opened_anything():
    backend = wrb._RealBackend("P")
    assert backend.project_changed() is None  # no project, no claim
    assert wrb._ParseBackend.project_changed(backend) is None


def test_the_backend_passes_what_open_recorded(monkeypatch):
    seen = {}

    def fake(cache, kind, name, before):
        seen.update(kind=kind, name=name, before=before)
        return True

    monkeypatch.setattr(wrb, "project_changed_since_open", fake)
    backend = wrb._RealBackend("P")
    backend._project = type("Pr", (), {"project": object()})()
    backend._backend_kind = "XMLBackendProvider"
    backend._fwdata_before_open = (10, 20)
    assert backend.project_changed() is True
    assert seen == {"kind": "XMLBackendProvider", "name": "P", "before": (10, 20)}


def test_open_notes_the_file_before_opening_and_the_backend_after(monkeypatch):
    import types

    order = []

    class Proj:
        def OpenProject(self, projectName=None, writeEnabled=False, undoable=True, ui=None):
            order.append("open")
            self.project = object()

        def CloseProject(self):
            pass

    mod = types.ModuleType("flexicon")
    mod.CAPABILITIES = frozenset()
    mod.FLExInitialize = lambda: None
    mod.FLExCleanup = lambda: None
    mod.FLExProject = Proj
    monkeypatch.setitem(sys.modules, "flexicon", mod)
    monkeypatch.setattr(wrb, "_clear_stale_ws_mutex", lambda: None)
    monkeypatch.setattr(wrb, "stat_fwdata", lambda name: order.append("stat") or (1, 2))
    monkeypatch.setattr(wrb, "storer_type_name", lambda cache: "XMLBackendProvider")
    backend = wrb._RealBackend("P")
    backend.open()
    assert order == ["stat", "open"]
    assert backend._fwdata_before_open == (1, 2)
    assert backend._backend_kind == "XMLBackendProvider"


# ---------------------------------------------------------------------------
# The worker loop: at a word boundary, before the result, once per run
# ---------------------------------------------------------------------------


class _Changing(_StubBackend):
    def __init__(self, answers):
        super().__init__()
        self.answers = list(answers)
        self.checks = 0

    def project_changed(self):
        self.checks += 1
        item = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(item, Exception):
            raise item
        return item


def _drive(backend, runs):
    """runs: [(run_id, level, [words], priority, extra)] -> emitted messages."""
    emitted = []
    worker = ParseWorker("P", backend=backend, idle_timeout=5, emit=emitted.append)
    n = 0
    for run_id, level, words, priority, extra in runs:
        for index, word in enumerate(words):
            n += 1
            msg = {"type": "parse", "request_id": f"r{n}", "run_id": run_id,
                   "wordform": word, "level": level, "priority": int(priority),
                   "index_in_run": index}
            msg.update(extra)
            worker.handle_message(msg)
    worker._draining.set()
    worker.run()
    return emitted


def _of(emitted, kind):
    return [m for m in emitted if m.get("type") == kind]


def test_a_single_word_run_is_told_before_its_result():
    emitted = _drive(_Changing([True]), [("w1", "plain", ["a"], Priority.TRY_A_WORD, {})])
    changed = _of(emitted, "project_changed")
    assert [m["run_id"] for m in changed] == ["w1"]
    first_result = next(i for i, m in enumerate(emitted) if m["type"] == "result")
    assert emitted.index(changed[0]) < first_result, (
        "the server drops a run's listener when the run ends; a warning sent "
        "after a one-word run's result would be lost")
    assert len(_of(emitted, "result")) == 1


def test_a_batch_is_told_once_not_per_word():
    backend = _Changing([True])
    emitted = _drive(backend, [("b", "batch", ["a", "b", "c"], Priority.LOW,
                                {"engine_at_submission": "HC"})])
    assert len(_of(emitted, "project_changed")) == 1
    assert len(_of(emitted, "result")) == 3


def test_a_single_word_inside_a_batch_gets_its_own_report():
    emitted = _drive(_Changing([True]), [
        ("b", "batch", ["a", "b", "c"], Priority.LOW, {"engine_at_submission": "HC"}),
        ("w", "plain", ["x"], Priority.TRY_A_WORD, {}),
    ])
    assert sorted(m["run_id"] for m in _of(emitted, "project_changed")) == ["b", "w"]


def test_an_unchanged_project_says_nothing():
    emitted = _drive(_Changing([False]), [("w", "plain", ["a"], Priority.TRY_A_WORD, {})])
    assert _of(emitted, "project_changed") == []
    assert len(_of(emitted, "result")) == 1


def test_a_change_noticed_part_way_is_reported_from_that_word(monkeypatch):
    emitted = _drive(_Changing([False, False, True]), [
        ("b", "batch", ["a", "b", "c", "d"], Priority.LOW, {"engine_at_submission": "HC"})])
    changed = _of(emitted, "project_changed")
    assert len(changed) == 1
    kinds = [m["type"] for m in emitted if m["type"] in ("result", "project_changed")]
    assert kinds == ["result", "result", "project_changed", "result", "result"]


@pytest.mark.parametrize("answer", [None, RuntimeError("torn read")])
def test_an_unknown_or_failing_check_reports_nothing_and_never_breaks_a_parse(answer):
    backend = _Changing([answer])
    emitted = _drive(backend, [("b", "batch", ["a", "b"], Priority.LOW,
                                {"engine_at_submission": "HC"})])
    assert _of(emitted, "project_changed") == []
    assert len(_of(emitted, "result")) == 2
    assert _of(emitted, "error") == []
    assert backend.checks == 2, "unknown is rechecked at the next word, not cached"


def test_the_default_backend_says_nothing():
    emitted = _drive(_StubBackend(), [("w", "plain", ["a"], Priority.TRY_A_WORD, {})])
    assert _of(emitted, "project_changed") == []


# ---------------------------------------------------------------------------
# The client forwards it to the run's listener
# ---------------------------------------------------------------------------


def test_the_client_routes_project_changed_to_the_run_listener():
    client = ParseWorkerClient("P", stub=True)
    heard = []
    client.listen_to_run("r1", heard.append)
    client._dispatch({"type": "project_changed", "run_id": "r1"})
    client._dispatch({"type": "project_changed", "run_id": "other"})
    assert heard == [{"type": "project_changed", "run_id": "r1"}]


# ---------------------------------------------------------------------------
# Runner, meta and the response surfaces
# ---------------------------------------------------------------------------


class _Worker:
    """Fires `project_changed` through the run's listener, then answers."""

    def __init__(self, change_words=()):
        self.change_words = set(change_words)
        self.listeners = {}

    def listen_to_run(self, run_id, listener):
        self.listeners[run_id] = listener

    def stop_listening(self, run_id):
        self.listeners.pop(run_id, None)

    def is_running(self):
        return True

    async def parse_word(self, **kwargs):
        if kwargs["wordform"] in self.change_words:
            self.listeners[kwargs["run_id"]](
                {"type": "project_changed", "run_id": kwargs["run_id"]})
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


@pytest.fixture
def wired(tmp_path, monkeypatch):
    monkeypatch.setattr(parse_handler.common, "_resolve_project",
                        lambda name: (name or "P", None))

    def build(worker):
        runner = ParseRunner(pool=_Pool(worker), record_dir=tmp_path / "runs",
                             grace_window=30.0)
        parse_handler.set_runner(runner)
        return runner

    yield build
    parse_handler.set_runner(None)


async def _try(word):
    r = await parse_handler.handle_flextools_try_word({"word": word, "project_name": "P"})
    return json.loads(r[0].text)


async def _status(run_id):
    r = await parse_handler.handle_flextools_parse_status({"run_id": run_id})
    return json.loads(r[0].text)


async def test_a_single_try_word_result_carries_the_warning(wired):
    wired(_Worker(change_words={"fixed"}))
    payload = await _try("fixed")
    assert payload["status"] == "ok"
    assert payload["project_changed_since_open"] is True
    assert PROJECT_CHANGED_WARNING in payload["warnings"]
    assert payload["parsed"] is True, "the answer itself is unchanged"


async def test_an_unchanged_try_word_result_has_no_new_keys(wired):
    wired(_Worker())
    payload = await _try("plain")
    assert "project_changed_since_open" not in payload
    assert "warnings" not in payload


async def test_status_of_a_single_word_run_carries_the_warning(wired):
    wired(_Worker(change_words={"fixed"}))
    run_id = (await _try("fixed"))["run_id"]
    status = await _status(run_id)
    assert status["project_changed_since_open"] is True
    assert PROJECT_CHANGED_WARNING in status["warnings"]


async def test_the_run_record_and_log_summary_carry_it(wired):
    runner = wired(_Worker(change_words={"fixed"}))
    run_id = (await _try("fixed"))["run_id"]
    assert runner.get(run_id).record.read_meta().project_changed_since_open is True
    r = await parse_handler.handle_flextools_parse_log(
        ParseLogInput(run_id=run_id, section="summary").model_dump())
    content = json.loads(r[0].text)["content"]
    assert content["project_changed_since_open"] is True
    assert PROJECT_CHANGED_WARNING in content["warnings"]


async def test_a_batch_status_keeps_its_engine_warning_and_adds_this_one(wired):
    runner = wired(_Worker(change_words={"b"}))
    handle = await runner.start_run(
        project_name="P", wordforms=["a", "b"], level="batch", priority=Priority.LOW,
        scope_fingerprint={"scope_kind": "words"}, engine_at_submission="HC")
    await asyncio.wait_for(handle.done.wait(), timeout=5)
    handle.engine_changed_midjob = True
    handle.engine_now = "XAmple"
    status = await _status(handle.run_id)
    assert status["project_changed_since_open"] is True
    assert len(status["warnings"]) == 2
    assert PROJECT_CHANGED_WARNING in status["warnings"]
    assert any("active parser changed" in w for w in status["warnings"])


async def test_a_run_with_no_signal_never_stores_or_shows_false(wired):
    """T089: no signal (or a check that was unknown) is None, never False."""
    runner = wired(_Worker())
    run_id = (await _try("plain"))["run_id"]
    handle = runner.get(run_id)
    assert handle.project_changed_since_open is None
    meta = runner.get(run_id).record.read_meta()
    assert meta.project_changed_since_open is None
    assert (handle.record.root / "meta.json").read_text("utf-8").count(
        '"project_changed_since_open": false') == 0
    assert "project_changed_since_open" not in await _status(run_id)
    r = await parse_handler.handle_flextools_parse_log(
        ParseLogInput(run_id=run_id, section="summary").model_dump())
    content = json.loads(r[0].text)["content"]
    assert "project_changed_since_open" not in content
    assert "warnings" not in content or PROJECT_CHANGED_WARNING not in content["warnings"]


def test_the_warning_says_the_result_may_be_out_of_date():
    assert PROJECT_CHANGED_WARNING.startswith("The project was edited after the parser loaded it")
    assert "wait until no parse is running" in PROJECT_CHANGED_WARNING
    assert "flextools_parse_cancel" in PROJECT_CHANGED_WARNING
