"""Issue #499 gaps beyond project-access-queue (#500): open diagnosis and health."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

import pytest


class TestIssue499AbandonedProjectMutexOpenDiag(unittest.TestCase):
    def test_startup_abandoned_mutex_returns_structured_payload(self):
        from server.handlers.execution import _diagnose_project_open_error

        exec_result = {
            "error": (
                "Failed to open project 'Sena 3': "
                "System.Threading.AbandonedMutexException: "
                "The wait completed due to an abandoned mutex.\\n"
                "   at SIL.LCModel.Infrastructure.Impl.SharedXMLBackendProvider"
                ".StartupInternal"
            ),
        }
        diag = _diagnose_project_open_error(exec_result, "Sena 3")
        self.assertIsNotNone(diag)
        assert diag is not None
        self.assertEqual(diag["error_code"], "abandoned_project_mutex")
        self.assertIn("Sena 3", diag["message"])
        self.assertIn("restart", diag["hint"].lower())
        self.assertIn("flextools_health", diag["hint"])

    def test_startup_internal_in_stack_without_abandoned_is_not_mutex_diag(self):
        """Issue #513: StartupInternal alone must not imply abandoned mutex."""
        from server.handlers.execution import _diagnose_project_open_error

        exec_result = {
            "error": (
                "Failed to open project 'Sena 3': LcmFileLockedException: "
                "This project is in use by another program.\\n"
                "   at SIL.LCModel.Infrastructure.Impl.SharedXMLBackendProvider"
                ".StartupInternal"
            ),
        }
        diag = _diagnose_project_open_error(exec_result, "Sena 3")
        self.assertIsNotNone(diag)
        assert diag is not None
        self.assertEqual(diag["error_code"], "project_locked")
        self.assertNotEqual(diag.get("error_code"), "abandoned_project_mutex")


class TestIssue499LcmMutexHealthSnapshot(unittest.TestCase):
    def test_snapshot_reports_mutex_states_without_clearing(self):
        from flextoolsmcp.server import project_queue as pq

        fake_checked = [
            {"name": pq.MACHINE_WS_MUTEX, "state": pq.STATE_FREE, "cleared": False},
            {"name": "Sena 3_Mutex", "state": pq.STATE_ABANDONED, "cleared": False},
        ]
        fake_decision = {
            "may_clear": False,
            "blockers": ["commit_log_section_present"],
            "attached_pids": [1234],
        }
        with patch.object(pq, "check_mutexes", return_value=fake_checked) as chk:
            with patch.object(
                pq, "project_mutex_clear_decision", return_value=fake_decision
            ):
                with patch.object(pq, "on_disk_project_stem", return_value="Sena 3"):
                    snap = pq.lcm_mutex_health_snapshot("Sena 3")
        chk.assert_called_once()
        _args, kwargs = chk.call_args
        self.assertFalse(kwargs.get("allow_clear", _args[1] if len(_args) > 1 else True))
        self.assertEqual(snap["open_name"], "Sena 3")
        self.assertEqual(snap["mutexes"], fake_checked)
        self.assertFalse(snap["project_mutex_may_clear"])
        self.assertIn("commit_log_section_present", snap["project_mutex_blockers"])


@pytest.mark.asyncio
async def test_health_verbose_includes_lcm_mutex_block(monkeypatch):
    from flextoolsmcp.server.handlers import diagnostic_health

    fake_snap = {
        "open_name": "ProbeProj",
        "mutexes": [],
        "project_mutex_may_clear": True,
        "project_mutex_blockers": [],
        "project_queue_enabled": True,
    }
    monkeypatch.setattr(
        diagnostic_health, "lcm_mutex_health_snapshot", lambda _p: fake_snap
    )
    monkeypatch.setattr(diagnostic_health.session_state, "project_name", "ProbeProj")

    payload = json.loads(
        (await diagnostic_health.handle_flextools_health({"verbose": True}))[0].text
    )
    assert payload["verbose"]["lcm_mutexes"] == fake_snap


class TestIssue499ClearedMutexWarning(unittest.TestCase):
    def test_acquire_warns_when_project_mutex_was_cleared(self):
        import asyncio
        from flextoolsmcp.server import project_queue as pq
        from flextoolsmcp.server import project_turn as pt

        cleared = [pq.MACHINE_WS_MUTEX, "X_Mutex"]

        async def _fake_wait(*_a, **_k):
            return {
                "waited_seconds": 1.0,
                "cleared": cleared,
                "warnings": [],
                "reason": pq.REASON_LCM_MUTEX,
            }

        class _Handle:
            held = True
            token = "test-turn-token"
            degraded = False
            warning = None
            waited = 0.0

            def write_holder(self, *_a, **_k):
                return None

            def release(self):
                return None

        async def _fake_acquire(*_a, **_k):
            return _Handle()

        with patch.object(pq, "queue_enabled", return_value=True):
            with patch.object(pq, "acquire_turn", side_effect=_fake_acquire):
                with patch.object(pq, "wait_for_lcm_mutexes", side_effect=_fake_wait):
                    turn = asyncio.run(
                        pt.acquire_project_turn(
                            "X",
                            open_name="X",
                            kind="run_module",
                            op_id="op",
                            write=False,
                            max_wait=60.0,
                        )
                    )
        joined = " ".join(turn.warnings)
        self.assertIn("X_Mutex", joined)
        self.assertIn("#499", joined)