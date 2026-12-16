#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#500: the read worker detaches from a SHARED project right after opening it.

Mock tests only: every .NET touch sits behind a module-level seam in
`worker_real_backend` (`storer_type_name`, `_undo_stack_manager`,
`_unlock_current_project`) and `flexicon` is a fake module. No project is
opened.
"""

import sys
import types

import pytest

from flextoolsmcp.server.parse import worker_real_backend as wrb
from flextoolsmcp.server.parse.lcm_storer import SHARED_STORER_NAME


class _Manager:
    def __init__(self, unsaved=False, unsaved_error=None, stop_error=None, calls=None):
        self._unsaved = unsaved
        self._unsaved_error = unsaved_error
        self._stop_error = stop_error
        self.calls = calls if calls is not None else []

    @property
    def HasUnsavedChanges(self):
        self.calls.append("has_unsaved")
        if self._unsaved_error:
            raise self._unsaved_error
        return self._unsaved

    def StopSaveTimer(self):
        self.calls.append("stop_timer")
        if self._stop_error:
            raise self._stop_error


@pytest.fixture
def seams(monkeypatch):
    """Replace the three .NET seams; return the recorder."""
    state = types.SimpleNamespace(
        calls=[], kind=SHARED_STORER_NAME, manager=None, unlock_error=None, logs=[]
    )
    state.manager = _Manager(calls=state.calls)

    def kind(cache):
        state.calls.append("type")
        return state.kind

    def unlock(cache):
        state.calls.append("unlock")
        if state.unlock_error:
            raise state.unlock_error

    monkeypatch.setattr(wrb, "storer_type_name", kind)
    monkeypatch.setattr(wrb, "_undo_stack_manager", lambda cache: state.manager)
    monkeypatch.setattr(wrb, "_unlock_current_project", unlock)
    return state


def _detach(state):
    return wrb.detach_from_shared_project(object(), state.logs.append)


# -- the helper, branch by branch ---------------------------------------------


def test_shared_project_is_detached_in_order(seams):
    assert _detach(seams) == wrb.DETACH_DETACHED
    assert seams.calls == ["type", "has_unsaved", "stop_timer", "unlock"]
    assert any("detached" in m for m in seams.logs)


def test_unsaved_changes_mean_no_detach_and_a_log(seams):
    seams.manager = _Manager(unsaved=True, calls=seams.calls)
    assert _detach(seams) == wrb.DETACH_UNSAVED_CHANGES
    assert "stop_timer" not in seams.calls and "unlock" not in seams.calls
    assert any("unsaved" in m for m in seams.logs)


def test_unreadable_unsaved_flag_means_no_detach_and_a_log(seams):
    seams.manager = _Manager(unsaved_error=RuntimeError("x"), calls=seams.calls)
    assert _detach(seams) == wrb.DETACH_UNSAVED_UNKNOWN
    assert "stop_timer" not in seams.calls and "unlock" not in seams.calls
    assert seams.logs


def test_plain_backend_is_not_touched_at_all(seams):
    seams.kind = "XMLBackendProvider"
    assert _detach(seams) == wrb.DETACH_NOT_SHARED
    assert seams.calls == ["type"]  # not even the unsaved-changes read
    assert seams.logs == []


def test_unreadable_backend_type_means_no_detach_and_a_log(seams):
    seams.kind = None
    assert _detach(seams) == wrb.DETACH_UNKNOWN_BACKEND
    assert seams.calls == ["type"]
    assert seams.logs


def test_a_failing_timer_stop_does_not_unlock(seams):
    seams.manager = _Manager(stop_error=RuntimeError("boom"), calls=seams.calls)
    assert _detach(seams) == wrb.DETACH_TIMER_FAILED
    assert "unlock" not in seams.calls
    assert seams.logs


def test_unlock_failure_after_the_timer_stopped_is_reported(seams):
    seams.unlock_error = RuntimeError("locked")
    assert _detach(seams) == wrb.DETACH_UNLOCK_FAILED
    assert seams.calls[-2:] == ["stop_timer", "unlock"]
    assert any("reopened without detaching" in m for m in seams.logs)


def test_the_helper_never_raises_on_a_broken_log_free_path(seams):
    seams.kind = None
    assert _detach(seams)  # returns an outcome, no exception


# -- open(): where the helper is called, and the fallback ----------------------


class _FakeProject:
    """Stands in for flexicon's FLExProject."""

    opened = []
    closed = []

    def OpenProject(self, projectName=None, writeEnabled=False, undoable=True, ui=None):
        _FakeProject.opened.append((projectName, writeEnabled))
        self.project = object()

    def CloseProject(self):
        _FakeProject.closed.append(True)


@pytest.fixture
def fake_flexicon(monkeypatch):
    _FakeProject.opened = []
    _FakeProject.closed = []
    mod = types.ModuleType("flexicon")
    mod.CAPABILITIES = frozenset()
    mod.FLExInitialize = lambda: None
    mod.FLExCleanup = lambda: None
    mod.FLExProject = _FakeProject
    monkeypatch.setitem(sys.modules, "flexicon", mod)
    monkeypatch.setattr(wrb, "_clear_stale_ws_mutex", lambda: None)
    monkeypatch.setattr(wrb, "stat_fwdata", lambda name: None)
    return mod


def test_open_detaches_once_after_the_open(fake_flexicon, monkeypatch):
    seen = []
    monkeypatch.setattr(
        wrb, "detach_from_shared_project",
        lambda cache, log=None: seen.append(len(_FakeProject.opened)) or wrb.DETACH_DETACHED,
    )
    backend = wrb._RealBackend("P")
    backend.open()
    assert seen == [1]  # called once, after OpenProject returned
    assert backend._detached is True
    assert backend.is_open()


def test_open_on_a_plain_project_is_unchanged(fake_flexicon, seams):
    seams.kind = "XMLBackendProvider"
    backend = wrb._RealBackend("P")
    backend.open()
    assert _FakeProject.opened == [("P", False)]
    assert _FakeProject.closed == []
    assert backend._detached is False
    # Only the two backend-type reads (one noted by open(), one by the helper):
    # no unsaved-changes read, no timer stop, no unlock.
    assert seams.calls == ["type", "type"]


def test_unlock_failure_closes_and_reopens_without_detaching(fake_flexicon, seams):
    seams.unlock_error = RuntimeError("locked")
    backend = wrb._RealBackend("P")
    backend.open()
    assert _FakeProject.opened == [("P", False), ("P", False)]
    assert _FakeProject.closed == [True]
    assert seams.calls.count("unlock") == 1  # never a second detach, never a loop
    assert seams.calls.count("stop_timer") == 1
    assert backend._detached is False
    assert backend.is_open()


def test_open_with_detach_false_skips_the_helper(fake_flexicon, seams):
    backend = wrb._RealBackend("P")
    backend.open(detach=False)
    assert seams.calls == ["type"]  # the type is noted for the change check only
    assert backend._detached is False


def test_release_after_detach_closes_normally(fake_flexicon, seams):
    backend = wrb._RealBackend("P")
    backend.open()
    assert backend._detached is True
    backend.release()
    assert _FakeProject.closed == [True]
    assert backend._detached is False
    assert not backend.is_open()


def test_filing_backend_never_detaches(monkeypatch):
    """The writable filing worker overrides open() and must not inherit detach."""
    from flextoolsmcp.server.filing.worker_filing import FilingBackend

    src = FilingBackend.open
    assert src is not wrb._RealBackend.open
    assert "detach" not in (src.__code__.co_names + src.__code__.co_varnames)


def test_the_hung_close_docstring_says_when_nothing_is_lost():
    doc = wrb._exit_hung_close.__doc__
    assert "Nothing can be lost: this backend only" not in doc
    assert "ONLY ONCE" in doc and "detached" in doc
