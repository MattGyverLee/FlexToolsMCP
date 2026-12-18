#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Issue #512 (T100): restricted try_word must parse on the open that resolved it.

The worker can close the project between the resolve request and the parse
request. HVOs are renumbered on every open; without a re-resolve the parse
would trace the wrong morphs.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from flextoolsmcp.server.parse.priority import Priority  # noqa: E402
from flextoolsmcp.server.parse.worker_loop import ParseWorker  # noqa: E402
from flextoolsmcp.server.parse.worker_backend import _StubBackend  # noqa: E402


def _resolve_message(request_id="r1"):
    return {
        "type": "resolve",
        "request_id": request_id,
        "run_id": "resolve",
        "morphs": [{"headword": "pukul", "position": 0}],
    }


def _restricted_parse(open_id, hvos, request_id="p1"):
    return {
        "type": "parse",
        "request_id": request_id,
        "run_id": "word1",
        "wordform": "memukul",
        "level": "restricted",
        "restricted_to": list(hvos),
        "restricted_open_id": open_id,
        "restriction_morphs": [{"headword": "pukul", "position": 0}],
        "priority": int(Priority.TRY_A_WORD),
        "index_in_run": 0,
    }


class _Collector:
    def __init__(self):
        self.messages = []

    def __call__(self, message):
        self.messages.append(message)


def test_resolve_reports_project_open_id():
    backend = _StubBackend()
    collector = _Collector()
    worker = ParseWorker("T100", backend=backend, idle_timeout=0.5, emit=collector)

    worker.handle_message(_resolve_message())
    worker.run()

    resolved = [m for m in collector.messages if m.get("type") == "resolved"]
    assert len(resolved) == 1
    assert resolved[0]["project_open_id"] == 1
    assert resolved[0]["resolutions"][0]["msa_hvos"] == [5001]


def test_restricted_parse_reresolves_after_reopen():
    """Stale HVOs from the resolve open are replaced on the current open."""
    backend = _StubBackend()
    collector = _Collector()
    worker = ParseWorker("T100", backend=backend, idle_timeout=0.5, emit=collector)

    worker.handle_message(_resolve_message())
    worker.handle_message({"type": "shutdown"})
    worker.run()

    assert backend.is_open() is False
    resolve_open_id = 1

    collector = _Collector()
    worker = ParseWorker("T100", backend=backend, idle_timeout=0.5, emit=collector)
    worker.handle_message(
        _restricted_parse(resolve_open_id, [5001], request_id="parse-after-reopen")
    )
    worker.handle_message({"type": "run_end", "run_id": "word1"})
    worker.handle_message({"type": "shutdown"})
    worker.run()

    results = [m for m in collector.messages if m.get("type") == "result"]
    errors = [m for m in collector.messages if m.get("type") == "error"]
    assert not errors, errors
    assert len(results) == 1
    assert results[0]["restricted_to"] == [5101]
    assert backend.restricted_last == (5101,)
    assert backend.open_count >= 1