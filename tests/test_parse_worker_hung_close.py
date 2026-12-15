#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A parse worker whose CloseProject() hangs must exit, not block the machine.

LcmCache.Dispose holds SIL's machine-wide writing-system mutex, so one hung
close stops every other project open or close on the computer.
"""

import subprocess
import sys
import time
from pathlib import Path

from flextoolsmcp.server.parse import worker_real_backend as wrb

SRC = Path(__file__).parent.parent / "src"

_HUNG_CLOSE = """
import sys, time
sys.path.insert(0, {src!r})
from flextoolsmcp.server.parse import worker_real_backend as wrb
wrb.CLOSE_TIMEOUT_SECONDS = 0.5
class Hung:
    def CloseProject(self):
        time.sleep(60)
backend = wrb._RealBackend("P")
backend._project = Hung()
backend.release()
"""


def test_a_hung_close_ends_the_process():
    start = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-c", _HUNG_CLOSE.format(src=str(SRC))],
        capture_output=True, text=True, timeout=50,
    )
    assert proc.returncode == wrb.CLOSE_TIMEOUT_EXIT_CODE, proc.stderr
    assert "CloseProject did not return" in proc.stderr
    assert time.monotonic() - start < 50


def _release_with(monkeypatch, close):
    fired = []
    monkeypatch.setattr(wrb, "CLOSE_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(wrb, "_exit_hung_close", lambda: fired.append(True))
    backend = wrb._RealBackend("P")
    backend._project = type("P", (), {"CloseProject": lambda self: close()})()
    backend.release()
    time.sleep(0.5)
    assert not backend.is_open()
    return fired


def test_a_normal_close_cancels_the_watchdog(monkeypatch):
    assert _release_with(monkeypatch, lambda: None) == []


def test_a_failing_close_cancels_the_watchdog(monkeypatch):
    def boom():
        raise RuntimeError("boom")

    assert _release_with(monkeypatch, boom) == []
