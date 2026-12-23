#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_module output follow-up to #498: a COMPLETED write must never be reported
as a plain failure because its report could not be serialized or parsed, and
the response body must never be lost.

Every "finding" test here runs the REAL generated runner script in a
subprocess against a fake ``flexicon`` (no FieldWorks), feeds its REAL stdout
through ``handle_run_module`` and then through the 2.x call adapter, and asserts
what the client sees (including ``is_error``). The fake ``CloseProject()``
appends to a log so ``closes == 1`` proves the write was committed.

Reproductions (before the fix): specs/run-module-output/evidence/repro-before.md
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import pytest

from flextoolsmcp.server.handlers import execution as execution_mod
from flextoolsmcp.server.subprocess_helpers import child_process_env

from test_issue96_teardown_visibility import (  # noqa: E402
    _capture_generated_script,
    _stub_env,
    _FAKE_FLEXICON_HEADLESS,
)
from test_structured_output import (  # noqa: E402
    _client_validate,
    _get_srv,
    _run_adapter,
)

RESULT_MARKER = "===FLEXTOOLS_RESULT_JSON==="
USER_MARKER = "===FLEXTOOLS_USER_RESULT==="
COMMIT_MARKER = "===FLEXTOOLS_COMMIT_STATUS==="

_FAKE_BODY = textwrap.dedent(
    '''
    import os


    def _log(what):
        path = os.environ.get("FAKE_LOG")
        if path:
            with open(path, "a") as f:
                f.write(what + "\\n")


    _count = [int(os.environ.get("FAKE_UNDO_COUNT", "3"))]


    def FLExInitialize():
        pass


    def FLExCleanup():
        _log("cleanup")
        print("CLEANUP_RAN")


    class _Accessor:
        @property
        def UndoableActionCount(self):
            if os.environ.get("FAKE_COUNT_RAISES"):
                raise RuntimeError("count unreadable")
            return _count[0]


    class _Lcm:
        ActionHandlerAccessor = _Accessor()


    class _LexEntry:
        def SetHeadword(self, *a, **k):
            pass


    class FLExProject:
        LexEntry = _LexEntry()

        def OpenProject(self, projectName=None, writeEnabled=False, undoable=True, ui=None):
            if os.environ.get("FAKE_OPEN_RAISES"):
                raise RuntimeError("cannot open")
            self.project = _Lcm()
            _log("open ui=" + type(ui).__name__)

        def RefreshFromDisk(self):
            if os.environ.get("FAKE_REFRESH_DROPS"):
                _count[0] = 0

        def CloseProject(self):
            _log("close")
            if os.environ.get("FAKE_CLOSE_RAISES"):
                raise RuntimeError("simulated ConflictingSave during teardown")
    '''
)

_CAPS_WITH_UI = (
    '\nCAPABILITIES = frozenset({"ui-injection", "refresh-from-disk", "per-operation-uow"})\n'
)
_CAPS_NO_UI = '\nCAPABILITIES = frozenset({"refresh-from-disk", "per-operation-uow"})\n'

# A write the preflight gates accept; the variant lines follow at top level.
WRITE = "if modifyAllowed:\n    project.LexEntry.SetHeadword(None, text='x')\n"
RESULT = "result = getattr(report, 'Result')\n"  # report.Result is mis-rejected on write runs


class _FakeLock:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _write_fake(root, *, with_ui=True):
    pkg = root / "flexicon"
    pkg.mkdir(parents=True, exist_ok=True)
    caps = _CAPS_WITH_UI if with_ui else _CAPS_NO_UI
    (pkg / "__init__.py").write_text(
        _FAKE_BODY + _FAKE_FLEXICON_HEADLESS + caps, encoding="utf-8"
    )


def _child_env(root, log, extra):
    # The environment production spawns the runner with (UTF-8 mode, the
    # parent's sys.path on PYTHONPATH) plus the fake flexicon package.
    env = child_process_env()
    env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
    for key in list(env):
        if key.startswith("FAKE_"):
            del env[key]
    env["FAKE_LOG"] = str(log)
    env.update({k: str(v) for k, v in extra.items()})
    return env


def _closes(log):
    return log.read_text().splitlines().count("close") if log.exists() else 0


def _run_runner(script, tmp_path, *, with_ui=True, env=None):
    """Run a generated runner script for real; return (CompletedProcess, log)."""
    root = tmp_path / "fake_pkgs"
    _write_fake(root, with_ui=with_ui)
    log = tmp_path / "fake.log"
    if log.exists():
        log.unlink()
    path = tmp_path / "runner_direct.py"
    path.write_text(script, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(path)], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
        env=_child_env(root, log, env or {}), timeout=180,
    )
    return proc, log


def _write_script(monkeypatch, tmp_path, code):
    script = _capture_generated_script(monkeypatch, tmp_path, code=code)
    assert "WRITE_ENABLED = False" in script
    return script.replace("WRITE_ENABLED = False", "WRITE_ENABLED = True", 1)


class Run:
    """Everything one handler call produced."""

    def __init__(self, content, payload, result, log, stdout):
        self.content = content
        self.text = content[0].text
        self.payload = payload
        self.result = result  # CallToolResult from the real adapter
        self.log = log
        self.stdout = stdout

    @property
    def closes(self):
        return _closes(self.log)


def _drive(monkeypatch, tmp_path, code, *, env=None, with_ui=True,
           stdout_filter=None, runner_result=None, write_enabled=True):
    """handle_run_module -> real runner subprocess (fake flexicon) -> adapter."""
    _stub_env(monkeypatch, tmp_path)
    monkeypatch.setattr(execution_mod, "get_project_write_lock", lambda name: _FakeLock())
    monkeypatch.setattr(
        execution_mod, "perform_pre_write_backup",
        lambda name, **k: {"path": None, "created": False,
                           "skipped_reason": "backup_before_write=false"},
    )
    root = tmp_path / "fake_pkgs"
    _write_fake(root, with_ui=with_ui)
    log = tmp_path / "fake.log"
    seen = {}

    async def _real_runner(path, timeout_seconds=None):
        with open(path, encoding="utf-8") as f:
            script = f.read()
        script_path = tmp_path / "runner_real.py"
        script_path.write_text(script, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(script_path)], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            env=_child_env(root, log, env or {}), timeout=180,
        )
        out = proc.stdout
        if stdout_filter is not None:
            out = stdout_filter(out)
        seen["stdout"] = out
        return {"stdout": out, "stderr": proc.stderr, "timeout": False,
                "returncode": proc.returncode}

    async def _canned(path, timeout_seconds=None):
        return runner_result

    monkeypatch.setattr(
        execution_mod, "run_script_async",
        _canned if runner_result is not None else _real_runner,
    )
    args = {
        "code": code,
        "project_name": "TestProj_rmo",
        "write_enabled": write_enabled,
        "confirmed": write_enabled,
        "skip_api_check": True,
        "skip_module_check": True,
    }
    content = asyncio.run(execution_mod.handle_run_module(args))
    payload = json.loads(content[0].text)
    result = _run_adapter("flextools_run_module", content)
    return Run(content, payload, result, log, seen.get("stdout"))


def _client_accepts(run):
    """The client keeps the body: schema-valid structured content, or is_error."""
    tools = {t.name: t for t in asyncio.run(_get_srv().list_tools())}
    _client_validate("flextools_run_module", tools["flextools_run_module"].output_schema, run.result)
    assert run.result.content[0].text == run.text


def _assert_committed_success(run):
    assert run.payload["success"] is True, run.payload.get("error")
    assert run.payload["status"] == "ok"
    assert "error_code" not in run.payload
    assert run.closes == 1
    assert not run.result.is_error
    assert run.result.structured_content is not None
    _client_accepts(run)
    # A success payload does not gain the failure-only key.
    assert "writes_committed" not in run.payload


def _assert_failed_after_write(run, committed):
    assert run.payload["success"] is False
    assert run.closes == 1
    assert run.result.is_error  # body kept: clients discard non-error results lacking structure
    assert run.payload["writes_committed"] is committed, run.payload
    steps = run.payload["next_steps"]
    assert isinstance(steps, list) and steps
    if committed is True:
        assert "WERE saved" in steps[0] and "Do NOT re-run" in steps[0]
    elif committed is None:
        assert "MAY have been saved" in steps[0]


# ---------------------------------------------------------------------------
# Findings 1-4 (repro-before.md): a committed write must stay a success
# ---------------------------------------------------------------------------

class TestFindings:
    def test_control_plain_write(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "report.Info('done')\n")
        _assert_committed_success(run)

    def test_1_non_json_ref_does_not_break_the_report(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "report.Info('done', object())\n")
        _assert_committed_success(run)
        msg = [m for m in run.payload["messages"] if m["message"] == "done"][0]
        assert isinstance(msg["ref"], str) and "object object" in msg["ref"]

    def test_1b_failing_repr_and_console_print_never_raise_into_the_script(
            self, monkeypatch, tmp_path):
        code = WRITE + textwrap.dedent(
            """
            class Bad(object):
                def __repr__(self):
                    raise RuntimeError('dead LCM object')
            report.Info(Bad(), Bad())
            report.Warning('still running')
            """
        )
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert any(m["message"] == "still running" for m in run.payload["messages"])

    def test_2a_output_after_the_result(self, monkeypatch, tmp_path):
        code = WRITE + "import atexit\natexit.register(lambda: print('bye from atexit'))\n"
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)

    def test_2b_message_containing_the_marker(self, monkeypatch, tmp_path):
        code = WRITE + "report.Info('x " + RESULT_MARKER + " y')\n"
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert any(RESULT_MARKER in m["message"] for m in run.payload["messages"])

    def test_2c_multiline_message_with_marker_on_its_own_line(self, monkeypatch, tmp_path):
        code = WRITE + "report.Info('a\\n" + RESULT_MARKER + "\\nb')\n"
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)

    def test_3_huge_integer_in_user_result(self, monkeypatch, tmp_path):
        code = WRITE + RESULT + "result({'n': 10 ** 5000})\n"
        run = _drive(monkeypatch, tmp_path, code)
        # Either the runner refuses the value or the server keeps it as a
        # string; never an internal error, and the body always reaches the client.
        assert run.payload.get("error_code") != "internal_error", run.payload
        assert "UnboundLocalError" not in run.text
        assert run.closes == 1
        if run.payload["success"]:
            _assert_committed_success(run)
        else:
            _assert_failed_after_write(run, True)

    def test_3b_huge_integer_in_fake_user_result_payload(self, monkeypatch, tmp_path):
        digits = "9" * 5001

        def inject(out):
            block = USER_MARKER + "\n" + '{"n": ' + digits + "}\n"
            return out.replace(RESULT_MARKER, block + RESULT_MARKER, 1) if USER_MARKER not in out else out

        run = _drive(monkeypatch, tmp_path, WRITE, stdout_filter=inject)
        _assert_committed_success(run)
        assert run.payload["result_data"]["n"] == digits

    @pytest.mark.parametrize("depth", [98, 240])
    def test_4_deeply_nested_user_result(self, monkeypatch, tmp_path, depth):
        code = (WRITE + RESULT +
                "d = 1\nfor _ in range(%d):\n    d = {'a': d}\nresult(d)\n" % depth)
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert any("nesting" in w for w in run.payload["warnings"])
        # the payload is still serializable the way the SDK serializes it
        run.result.model_dump(by_alias=True, mode="json", exclude_none=True)

    def test_nan_and_infinity_become_null_everywhere(self, monkeypatch, tmp_path):
        code = WRITE + RESULT + "result({'a': float('nan'), 'b': float('inf'), 'c': 1.5})\n"
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        for token in ("NaN", "Infinity"):
            assert token not in run.text
        assert run.payload["result_data"] == {"a": None, "b": None, "c": 1.5}
        assert run.result.structured_content["result_data"] == run.payload["result_data"]
        assert any("non-finite" in w for w in run.payload["warnings"])

    def test_lone_surrogate_in_a_message(self, monkeypatch, tmp_path):
        code = WRITE + "report.Info('bad \\ud800 text')\n"
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        run.text.encode("utf-8")  # must be encodable
        assert any("bad" in m["message"] and "\ud800" not in m["message"]
                   for m in run.payload["messages"])

    def test_lone_surrogate_in_a_fake_user_result_payload(self, monkeypatch, tmp_path):
        def inject(out):
            block = USER_MARKER + "\n" + '{"s": "x\\ud800y"}\n'
            return out.replace(RESULT_MARKER, block + RESULT_MARKER, 1)

        run = _drive(monkeypatch, tmp_path, WRITE, stdout_filter=inject)
        _assert_committed_success(run)
        run.text.encode("utf-8")
        assert run.payload["result_data"]["s"].startswith("x")


# ---------------------------------------------------------------------------
# Siblings
# ---------------------------------------------------------------------------

class TestSiblings:
    def test_sys_exit_after_a_write_is_normal_completion(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "import sys\nsys.exit()\n")
        _assert_committed_success(run)

    def test_sys_exit_zero_is_normal_completion(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "import sys\nsys.exit(0)\n")
        _assert_committed_success(run)

    def test_sys_exit_nonzero_is_a_script_error_naming_the_code(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "import sys\nsys.exit(3)\n")
        _assert_failed_after_write(run, True)
        assert "sys.exit(3)" in run.payload["error"]
        assert run.payload.get("error_type") != "NoResultMarker"

    def test_result_then_info_keeps_the_result(self, monkeypatch, tmp_path):
        code = WRITE + RESULT + "result({'k': 1})\nreport.Info('after')\n"
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert run.payload["result_data"] == {"k": 1}

    def test_two_results_last_wins(self, monkeypatch, tmp_path):
        code = WRITE + RESULT + "result({'k': 1})\nresult({'k': 2})\n"
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert run.payload["result_data"] == {"k": 2}

    def test_script_raising_after_writing(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "raise ValueError('boom')\n")
        _assert_failed_after_write(run, True)
        assert "boom" in run.payload["error"]

    def test_script_raising_with_count_zero_is_unknown_not_false(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "raise ValueError('boom')\n",
                     env={"FAKE_UNDO_COUNT": 0})
        _assert_failed_after_write(run, None)

    def test_failed_final_dump_keeps_success_and_messages(self, monkeypatch, tmp_path):
        code = WRITE + (
            "report.Info('before')\n"
            "report.messages.append({'type': 'INFO', 'message': object(), 'ref': None})\n"
            "loop = {}\nloop['self'] = loop\n"
            "report.messages.append({'type': 'INFO', 'message': 'looped', 'ref': loop})\n"
        )
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert any(m["message"] == "before" for m in run.payload["messages"])

    def test_timeout_on_a_write_run(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE, runner_result={
            "stdout": "", "stderr": "", "timeout": True, "returncode": -1})
        assert run.payload["success"] is False
        assert run.payload["error_type"] == "Timeout"
        assert run.payload["writes_committed"] is None
        assert "MAY have been saved" in run.payload["next_steps"][0]
        assert run.result.is_error

    def test_timeout_on_a_read_only_run_has_no_write_status(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, "x = 1\n", write_enabled=False,
                     runner_result={"stdout": "", "stderr": "", "timeout": True, "returncode": -1})
        assert run.payload["success"] is False
        assert "writes_committed" not in run.payload

    def test_server_post_processing_exception_after_a_committed_write(
            self, monkeypatch, tmp_path):
        def boom(*a, **k):
            raise RuntimeError("post-processing exploded")

        monkeypatch.setattr(execution_mod, "_cap_info_messages", boom)
        run = _drive(monkeypatch, tmp_path, WRITE + "report.Info('x')\n")
        assert run.payload["success"] is False
        assert "post-processing exploded" in run.payload["error"]
        assert "UnboundLocalError" not in run.text
        assert run.closes == 1
        assert run.payload["writes_committed"] is True
        assert "WERE saved" in run.payload["next_steps"][0]
        assert run.result.is_error

    def test_no_result_marker_still_reports_commit_status_from_the_status_line(
            self, monkeypatch, tmp_path):
        def drop_result(out):
            return out.split(RESULT_MARKER)[0]

        run = _drive(monkeypatch, tmp_path, WRITE, stdout_filter=drop_result)
        assert run.payload["error_type"] == "NoResultMarker"
        _assert_failed_after_write(run, True)

    def test_no_status_line_is_unknown(self, monkeypatch, tmp_path):
        def drop_status(out):
            return re.sub(r"(?m)^" + COMMIT_MARKER + r".*$", "", out).split(RESULT_MARKER)[0]

        run = _drive(monkeypatch, tmp_path, WRITE, stdout_filter=drop_status)
        _assert_failed_after_write(run, None)

    def test_existing_teardown_values_and_steps_are_kept(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE, env={"FAKE_CLOSE_RAISES": 1})
        assert run.payload["error_type"] == "TeardownError"
        assert run.payload["writes_committed"] is None  # #302 classification, unchanged
        steps = " ".join(run.payload["next_steps"])
        assert "Do NOT blindly re-run" in steps

    def test_no_success_payload_carries_an_error_code(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "report.Info('ok')\n")
        assert run.payload["success"] is True
        assert "error_code" not in run.payload


# ---------------------------------------------------------------------------
# Commit status line (runner side)
# ---------------------------------------------------------------------------

def _status(stdout):
    found = re.findall(r"(?m)^" + COMMIT_MARKER + r" (true|false|null)\s*$", stdout)
    assert found, stdout
    return {"true": True, "false": False, "null": None}[found[-1]]


def _runner(monkeypatch, tmp_path, code=WRITE, **kw):
    script = _write_script(monkeypatch, tmp_path, code)
    return _run_runner(script, tmp_path, **kw)


class TestCommitStatusLine:
    def test_clean_close_with_actions_and_headless_ui_is_true(self, monkeypatch, tmp_path):
        proc, log = _runner(monkeypatch, tmp_path)
        assert _status(proc.stdout) is True
        assert "open ui=HeadlessLcmUI" in log.read_text()

    def test_status_precedes_cleanup_and_the_result(self, monkeypatch, tmp_path):
        proc, _ = _runner(monkeypatch, tmp_path)
        out = proc.stdout
        assert out.index(COMMIT_MARKER) < out.index("CLEANUP_RAN") < out.rindex(RESULT_MARKER)

    def test_zero_actions_is_null_not_false(self, monkeypatch, tmp_path):
        proc, _ = _runner(monkeypatch, tmp_path, env={"FAKE_UNDO_COUNT": 0})
        assert _status(proc.stdout) is None

    def test_unreadable_count_is_null(self, monkeypatch, tmp_path):
        proc, _ = _runner(monkeypatch, tmp_path, env={"FAKE_COUNT_RAISES": 1})
        assert _status(proc.stdout) is None

    def test_no_injected_ui_is_null(self, monkeypatch, tmp_path):
        proc, _ = _runner(monkeypatch, tmp_path, with_ui=False)
        assert _status(proc.stdout) is None

    def test_count_is_read_after_refresh_from_disk(self, monkeypatch, tmp_path):
        """RefreshFromDisk may revert unsaved units; the count must be read after."""
        proc, log = _runner(monkeypatch, tmp_path, env={"FAKE_REFRESH_DROPS": 1})
        assert _status(proc.stdout) is None
        assert _closes(log) == 1

    def test_open_failure_with_clean_close_never_claims_true(self, monkeypatch, tmp_path):
        proc, log = _runner(monkeypatch, tmp_path, env={"FAKE_OPEN_RAISES": 1})
        assert _status(proc.stdout) is False
        assert _closes(log) == 1  # project is truthy; CloseProject returned cleanly

    def test_close_failure_keeps_the_302_classification(self, monkeypatch, tmp_path):
        proc, _ = _runner(monkeypatch, tmp_path, env={"FAKE_CLOSE_RAISES": 1})
        assert _status(proc.stdout) is None
        payload = json.loads(proc.stdout.rsplit(RESULT_MARKER, 1)[1])
        assert payload["writes_committed"] is None
        assert payload["error_type"] == "TeardownError"

    def test_status_line_survives_a_replaced_sys_stdout(self, monkeypatch, tmp_path):
        code = WRITE + "import io, sys\nsys.stdout = io.StringIO()\n"
        proc, _ = _runner(monkeypatch, tmp_path, code=code)
        assert _status(proc.stdout) is True
        assert RESULT_MARKER in proc.stdout

    def test_status_line_survives_sys_exit(self, monkeypatch, tmp_path):
        proc, _ = _runner(monkeypatch, tmp_path, code=WRITE + "import sys\nsys.exit(2)\n")
        assert _status(proc.stdout) is True

    def test_read_only_run_prints_no_status(self, monkeypatch, tmp_path):
        script = _capture_generated_script(monkeypatch, tmp_path, code="report.Info('x')\n")
        proc, _ = _run_runner(script, tmp_path)
        assert COMMIT_MARKER not in proc.stdout


# ---------------------------------------------------------------------------
# Server-side parsing: existing one-line mocks keep working
# ---------------------------------------------------------------------------

def _canned_stdout(monkeypatch, tmp_path, stdout, *, write_enabled=False, code="x = 1\n"):
    return _drive(monkeypatch, tmp_path, code, write_enabled=write_enabled,
                  runner_result={"stdout": stdout, "stderr": "", "timeout": False,
                                 "returncode": 0})


class TestParsing:
    def test_marker_and_json_on_one_line(self, monkeypatch, tmp_path):
        run = _canned_stdout(monkeypatch, tmp_path,
                             RESULT_MARKER + json.dumps({"success": True, "messages": []}))
        assert run.payload["success"] is True

    def test_text_after_json_is_ignored(self, monkeypatch, tmp_path):
        out = RESULT_MARKER + "\n" + json.dumps({"success": True}) + "\ntrailing chatter\n"
        run = _canned_stdout(monkeypatch, tmp_path, out)
        assert run.payload["success"] is True

    def test_mid_line_marker_is_not_a_marker(self, monkeypatch, tmp_path):
        out = ("[INFO] see " + RESULT_MARKER + " {\"success\": false}\n"
               + RESULT_MARKER + "\n" + json.dumps({"success": True}))
        run = _canned_stdout(monkeypatch, tmp_path, out)
        assert run.payload["success"] is True

    def test_last_valid_occurrence_wins_and_needs_a_success_key(self, monkeypatch, tmp_path):
        out = (RESULT_MARKER + "\n" + json.dumps({"success": True, "tag": "first"}) + "\n"
               + RESULT_MARKER + "\n" + json.dumps({"other": 1}) + "\n")
        run = _canned_stdout(monkeypatch, tmp_path, out)
        assert run.payload["tag"] == "first"

    def test_user_result_raw_string_fallback(self, monkeypatch, tmp_path):
        out = (USER_MARKER + "\nnot json at all\n" + RESULT_MARKER + "\n"
               + json.dumps({"success": True}))
        run = _canned_stdout(monkeypatch, tmp_path, out)
        assert run.payload["result_data"] == "not json at all"

    def test_scan_runner_uses_the_same_parser(self):
        from flextoolsmcp.server.handlers import runner_output as ro

        out = ("junk " + RESULT_MARKER + " nope\n" + RESULT_MARKER + "\n"
               + json.dumps({"success": True, "findings": []}) + "\nbye\n")
        assert ro.parse_runner_result(out) == {"success": True, "findings": []}


# ---------------------------------------------------------------------------
# Depth cap and the adapter backstop
# ---------------------------------------------------------------------------

def _nest(n):
    d = 1
    for _ in range(n):
        d = {"a": d}
    return d


def _sdk_serialize(payload):
    """Serialize a real CallToolResult the way the installed mcp SDK does."""
    from mcp.types import CallToolResult, JSONRPCResponse, TextContent

    result = CallToolResult(content=[TextContent(type="text", text="x")],
                            structuredContent=payload)
    dumped = result.model_dump(by_alias=True, mode="json", exclude_none=True)
    JSONRPCResponse(jsonrpc="2.0", id=1, result=dumped).model_dump_json(
        by_alias=True, exclude_none=True)
    return dumped


#: Deep enough to fail on every platform: the SDK's serializer gives up at
#: about 98 levels on Windows but allows about 255 on Linux.
TOO_DEEP_EVERYWHERE = 300


class TestDepthCap:
    def test_sdk_really_fails_beyond_the_cap_without_normalising(self):
        _sdk_serialize({"result_data": _nest(90)})
        with pytest.raises(ValueError):
            _sdk_serialize({"result_data": _nest(TOO_DEEP_EVERYWHERE)})

    def test_boundary(self):
        from flextoolsmcp.server.handlers import runner_output as ro

        cap = ro.MAX_PAYLOAD_DEPTH
        assert cap + 20 < 98  # margin for the JSON-RPC wrapper
        # container depth exactly `cap` is kept as structure ...
        at_cap = {}
        node = at_cap
        for _ in range(cap - 1):
            node["a"] = {}
            node = node["a"]
        out, changes = ro.normalise_payload(at_cap)
        assert changes == [] and out is at_cap
        _sdk_serialize(out)
        # ... one deeper becomes JSON text, and everything stays serializable.
        node["a"] = {"deeper": [1, 2]}
        out, changes = ro.normalise_payload(at_cap)
        assert changes
        _sdk_serialize(out)
        leaf = out
        while isinstance(leaf, dict) and "a" in leaf:
            leaf = leaf["a"]
        assert isinstance(leaf, str) and json.loads(leaf) == {"deeper": [1, 2]}

    def test_untouched_payload_is_the_same_object(self):
        from flextoolsmcp.server.handlers import runner_output as ro

        payload = {"a": [1, 2, {"b": "c"}], "d": 1.5}
        out, changes = ro.normalise_payload(payload)
        assert out is payload and changes == []

    def test_very_deep_input_does_not_recurse_out(self):
        from flextoolsmcp.server.handlers import runner_output as ro

        out, changes = ro.normalise_payload({"k": _nest(900)})
        assert changes
        _sdk_serialize(out)


class TestAdapterBackstop:
    def _content(self, payload):
        from mcp.types import TextContent

        return [TextContent(type="text", text=json.dumps(payload, indent=2, ensure_ascii=False))]

    def test_unserializable_result_sends_text_only_flagged_and_logged(self, monkeypatch):
        warnings = []
        monkeypatch.setattr(_get_srv(), "get_operations_logger",
                            lambda: SimpleNamespace(warning=warnings.append))
        payload = {"status": "ok", "_contract": "tool-responses/1.0", "success": True,
                   "result_data": _nest(TOO_DEEP_EVERYWHERE)}
        content = self._content(payload)
        result = _run_adapter("flextools_run_module", content)
        assert result.is_error
        assert result.structured_content is None
        assert result.content[0].text == content[0].text
        assert len(warnings) == 1 and "serializ" in warnings[0]

    def test_text_with_lone_surrogate_is_replaced_not_lost(self, monkeypatch):
        warnings = []
        monkeypatch.setattr(_get_srv(), "get_operations_logger",
                            lambda: SimpleNamespace(warning=warnings.append))
        payload = {"status": "ok", "_contract": "tool-responses/1.0", "success": True,
                   "note": "a\ud800b"}
        result = _run_adapter("flextools_run_module", self._content(payload))
        assert result.is_error
        text = result.content[0].text
        text.encode("utf-8")
        assert "a" in text and "b" in text and "\ud800" not in text
        assert warnings

    def test_normal_result_is_untouched_by_the_backstop(self, monkeypatch):
        payload = {"status": "ok", "_contract": "tool-responses/1.0", "success": True}
        content = self._content(payload)
        result = _run_adapter("flextools_run_module", content)
        assert not result.is_error
        assert result.content[0].text == content[0].text
        assert result.structured_content == payload


# ---------------------------------------------------------------------------
# Cheap extras: success payloads carrying the optional blocks keep the body
# (shapes follow the producing code; update_notice is representative).
# ---------------------------------------------------------------------------

_EXTRA_BLOCKS = {
    "discovery_redirect": {"executed": False, "discovery_redirect": {"needs_resubmit": True}},
    "auto_fixes": {"auto_fixes_applied": [{"kind": "casting", "line": 3}],
                   "auto_fix_note": "[AUTO-FIX] 1 rewrite applied."},
    "auto_discovery": {"auto_discovered": ["ILexEntry"],
                       "inline_discovery": {"ILexEntry": {"properties": []}},
                       "discovery_note": "Auto-discovered on a read-only run."},
    "diagnostic_report": {"diagnostic_report": {
        "signature": "sig", "title": "t", "summary": "s", "report_path": "C:/r.md",
        "transports": {}, "likely_contains_lexical_data": False, "error_code": None}},
    "update_notice": {"update_notice": {"latest": "9.9.9", "message": "update available"}},
    "assistance": {"_assistance": {"pattern_detected": "retry_loop", "message": "m",
                                   "error_code": "x", "occurrences": 3}},
}


@pytest.mark.parametrize("block", sorted(_EXTRA_BLOCKS))
def test_success_with_optional_block_reaches_the_client(block):
    from test_structured_output import _success_payloads
    from flextoolsmcp.response_utils import json_response

    payload = {**_success_payloads()["flextools_run_module"], **_EXTRA_BLOCKS[block]}
    content = json_response(payload)
    result = _run_adapter("flextools_run_module", content)
    assert not result.is_error
    assert result.structured_content == payload
    tools = {t.name: t for t in asyncio.run(_get_srv().list_tools())}
    _client_validate("flextools_run_module", tools["flextools_run_module"].output_schema, result)
    assert result.content[0].text == content[0].text


# ---------------------------------------------------------------------------
# Embedded source, size-cap meaning, scan runner parsing
# ---------------------------------------------------------------------------

def test_embedded_runner_source_is_server_free():
    import ast

    from flextoolsmcp.server.handlers import runner_output as ro

    src = ro.RUNNER_HELPER_SOURCE
    assert "def _ro_emit_commit_status" in src
    assert "def _ro_dump_result" in src
    assert "def parse_runner_result" not in src
    assert "def normalise_payload" not in src
    assert "RUNNER_HELPER_SOURCE" not in src.split('"""', 2)[2]
    ast.parse(src)


def test_cjk_payload_under_one_megabyte_of_utf8_still_passes(monkeypatch, tmp_path):
    # 250k CJK characters are ~750 KB as UTF-8 (under the 1 MB cap) but would be
    # 1.5 MB if the cap were measured on the ASCII-escaped text.
    code = WRITE + RESULT + "result({'text': '\\u4e2d' * 250000})\n"
    run = _drive(monkeypatch, tmp_path, code)
    _assert_committed_success(run)
    assert len(run.payload["result_data"]["text"]) == 250000


def test_payload_over_one_megabyte_of_utf8_is_still_refused(monkeypatch, tmp_path):
    code = WRITE + RESULT + "result({'text': '\\u4e2d' * 400000})\n"
    run = _drive(monkeypatch, tmp_path, code)
    _assert_failed_after_write(run, True)
    assert "1 MB" in run.payload["error"]


class TestScanRunnerParsing:
    def _scan(self, monkeypatch, stdout):
        async def fake(path, timeout_seconds=None):
            return {"stdout": stdout, "stderr": "", "timeout": False, "returncode": 0}

        monkeypatch.setattr(execution_mod, "run_script_async", fake)
        return asyncio.run(execution_mod.run_scan_module(
            module_import_path="x.y", function_name="scan",
            project_name="P", write_enabled=False,
        ))

    def test_findings_and_envelope_with_noise(self, monkeypatch):
        out = ("noise " + RESULT_MARKER + " {\"success\": false}\n"
               + USER_MARKER + "\n[{\"rule\": 1}]\n[INFO] after\n"
               + RESULT_MARKER + "\n" + json.dumps({"success": True, "messages": []})
               + "\ntrailing\n")
        res = self._scan(monkeypatch, out)
        assert res["ran"] is True and res["success"] is True
        assert res["findings"] == [{"rule": 1}]

    def test_envelope_without_findings_is_missing_payload(self, monkeypatch):
        res = self._scan(monkeypatch, RESULT_MARKER + "\n" + json.dumps({"success": True}))
        assert res["ran"] is True and res["success"] is False
        assert res["error_type"] == "MissingFindingsPayload"

    def test_no_marker_is_not_ran(self, monkeypatch):
        res = self._scan(monkeypatch, "nothing here")
        assert res["ran"] is False and res["error_type"] == "NoResultMarker"

    def test_marker_without_valid_json_is_a_decode_error(self, monkeypatch):
        res = self._scan(monkeypatch, RESULT_MARKER + "\nnot json")
        assert res["ran"] is False and res["error_type"] == "JSONDecodeError"

    def test_raw_findings_fallback(self, monkeypatch):
        out = (USER_MARKER + "\nnot json\n" + RESULT_MARKER + "\n"
               + json.dumps({"success": True}))
        res = self._scan(monkeypatch, out)
        assert res["ran"] is True
        assert res["success"] is True or res["error_type"] != "NoResultMarker"

    def test_non_json_serializable_envelope_still_parses(self, monkeypatch):
        # Issue #503: scan runner uses _ro_dump_result fallbacks like run_module.
        body = {"success": True, "messages": [], "bad": object()}
        out = (
            USER_MARKER + "\n[]\n"
            + RESULT_MARKER + "\n"
            + json.dumps(body, default=lambda o: repr(o))
        )
        res = self._scan(monkeypatch, out)
        assert res["ran"] is True and res["success"] is True


def test_scan_runner_embeds_runner_output_helpers():
    script = execution_mod._build_scan_script("pkg.mod", "scan", "P", False)
    assert "def _ro_init_private_stdout" in script
    assert "_ro_emit_result(_result)" in script
    assert "json.dumps(_result" not in script.split("if __name__")[1]


# ===========================================================================
# Cycle 2 (follow-up review of cycle 1)
# ===========================================================================

def _msg(run, text):
    return [m for m in run.payload["messages"] if m["message"] == text][0]


class TestCycle2Refs:
    """Item 1: a JSON ref stays structured (as at c74a89a); only a ref that
    cannot be serialized becomes its repr."""

    def test_json_ref_stays_structured(self, monkeypatch, tmp_path):
        code = WRITE + (
            "report.Info('x', {'a': 1, 'b': [1, 2, {'c': None}]})\n"
            "report.Warning('w', [1, 'two'])\n"
        )
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert _msg(run, "x")["ref"] == {"a": 1, "b": [1, 2, {"c": None}]}
        assert _msg(run, "w")["ref"] == [1, "two"]

    def test_ref_is_a_copy_later_mutation_does_not_leak(self, monkeypatch, tmp_path):
        code = WRITE + (
            "d = {'a': 1}\n"
            "report.Info('x', d)\n"
            "d['a'] = 2\n"
            "d['late'] = True\n"
        )
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert _msg(run, "x")["ref"] == {"a": 1}

    def test_unserializable_ref_inside_a_container_becomes_repr(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE + "report.Info('x', {'a': object()})\n")
        _assert_committed_success(run)
        ref = _msg(run, "x")["ref"]
        assert isinstance(ref, str) and "object object" in ref


class TestCycle2Messages:
    """Item 2: messages are not truncated."""

    def test_long_non_string_message_is_whole(self, monkeypatch, tmp_path):
        code = WRITE + (
            "report.Info(['a' * 3000])\n"
            "report.Debug(['b' * 3000])\n"
        )
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        info = [m for m in run.payload["messages"] if m["type"] == "INFO"][0]
        assert len(info["message"]) > 3000 and not info["message"].endswith("...")
        debug = [m for m in run.payload["messages"] if m["type"] == "DEBUG"][0]
        assert len(debug["message"]) > 3000 and not debug["message"].endswith("...")

    def test_long_non_json_ref_repr_is_whole(self, monkeypatch, tmp_path):
        code = WRITE + (
            "class Big(object):\n"
            "    def __repr__(self):\n"
            "        return 'B' * 5000\n"
            "report.Info('x', Big())\n"
        )
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert len(_msg(run, "x")["ref"]) == 5000


class TestCycle2ClosedStdout:
    """Item 3: the status line and the result survive a closed or replaced stdout."""

    CLOSE = "import sys\nsys.stdout.close()\n"
    WRAP = (
        "import io, sys\n"
        "_old = sys.stdout\n"
        "sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')\n"
        "sys.stdout = _old\n"
    )

    @pytest.mark.parametrize("tail", ["CLOSE", "WRAP"])
    def test_runner_keeps_status_and_result(self, monkeypatch, tmp_path, tail):
        proc, log = _runner(monkeypatch, tmp_path, code=WRITE + getattr(self, tail))
        assert _closes(log) == 1
        assert _status(proc.stdout) is True, (proc.stdout, proc.stderr)
        assert RESULT_MARKER in proc.stdout

    @pytest.mark.parametrize("tail", ["CLOSE", "WRAP"])
    def test_handler_reports_a_committed_success(self, monkeypatch, tmp_path, tail):
        run = _drive(monkeypatch, tmp_path, WRITE + getattr(self, tail))
        _assert_committed_success(run)

    def test_order_is_kept_with_buffered_user_output(self, monkeypatch, tmp_path):
        code = WRITE + "import sys\nsys.stdout.write('USER_TEXT_FIRST')\n"
        proc, _ = _runner(monkeypatch, tmp_path, code=code)
        out = proc.stdout
        assert out.index("USER_TEXT_FIRST") < out.index(COMMIT_MARKER) < out.rindex(RESULT_MARKER)

    def test_user_result_survives_a_closed_stdout(self, monkeypatch, tmp_path):
        code = WRITE + RESULT + "import sys\nsys.stdout.close()\nresult({'k': 7})\n"
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert run.payload["result_data"] == {"k": 7}

    def test_importing_the_module_never_touches_fd_1(self):
        """The server imports runner_output; its stdout is the MCP channel."""
        probe = (
            "import os, sys\n"
            "real_dup = os.dup\n"
            "def boom(*a, **k):\n"
            "    raise AssertionError('os.dup called at import')\n"
            "os.dup = boom\n"
            "import flextoolsmcp.server.handlers.runner_output as ro\n"
            "assert getattr(ro, '_ro_private_fd', None) is None\n"
            "print('IMPORT_OK')\n"
        )
        proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                              env=child_process_env(), timeout=120)
        assert "IMPORT_OK" in proc.stdout, proc.stderr

    def test_falls_back_when_duplication_fails(self, monkeypatch, tmp_path):
        script = _write_script(monkeypatch, tmp_path, WRITE)
        script = script.replace("\nif __name__ == \"__main__\":\n",
                                "\nimport os as _o\n_o.dup = None\nif __name__ == \"__main__\":\n", 1)
        assert "_o.dup = None" in script
        proc, _ = _run_runner(script, tmp_path)
        assert _status(proc.stdout) is True
        assert RESULT_MARKER in proc.stdout


class TestCycle2NormaliseEarly:
    """Item 4: normalise once, right after warnings/code are attached."""

    def test_committed_write_with_a_very_deep_ref_stays_a_success(self, monkeypatch, tmp_path):
        code = WRITE + (
            "deep = []\n"
            "for _ in range(300):\n"
            "    deep = [deep]\n"
            "report.Warning('deep', deep)\n"
        )
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        assert any(m["message"] == "deep" for m in run.payload["messages"])

    def test_deep_ref_is_normalised_before_the_logging_and_tracking_steps(
            self, monkeypatch, tmp_path):
        seen = []
        orig = execution_mod._log_operation_end_success

        def spy(**kw):
            seen.append(kw["messages"])
            return orig(**kw)

        monkeypatch.setattr(execution_mod, "_log_operation_end_success", spy)
        code = WRITE + (
            "deep = []\n"
            "for _ in range(300):\n"
            "    deep = [deep]\n"
            "report.Warning('deep', deep)\n"
        )
        run = _drive(monkeypatch, tmp_path, code)
        _assert_committed_success(run)
        ref = [m for m in seen[0] if m["message"] == "deep"][0]["ref"]
        depth = 0
        while isinstance(ref, list) and ref:  # no longer a 300-deep list
            ref, depth = ref[0], depth + 1
        assert depth < 100 and isinstance(ref, str)  # deep part became JSON text

    def test_lone_surrogate_in_an_error_keeps_the_patterns_file_valid(
            self, monkeypatch, tmp_path):
        from flextoolsmcp.server import kernel

        patterns = tmp_path / "patterns_rmo.json"
        tracker = kernel.PatternTracker(patterns_file=patterns)
        monkeypatch.setattr(kernel, "pattern_tracker", tracker)
        code = WRITE + "raise ValueError('bad \\ud800 text')\n"
        run = _drive(monkeypatch, tmp_path, code)
        assert run.payload["success"] is False
        assert patterns.exists()
        data = json.loads(patterns.read_text(encoding="utf-8"))  # valid JSON
        assert data["error_patterns"]


class TestCycle2ProductionEnv:
    """Item 7: the fake-flexicon tests use the environment production uses."""

    def test_child_env_is_the_production_env(self, tmp_path):
        env = _child_env(tmp_path, tmp_path / "l.log", {})
        assert env["PYTHONUTF8"] == "1" and env["PYTHONIOENCODING"] == "utf-8"
        assert env["PYTHONPATH"].split(os.pathsep)[0] == str(tmp_path)

    def test_child_resolves_the_package_from_this_checkout(self, tmp_path):
        import flextoolsmcp

        env = _child_env(tmp_path, tmp_path / "l.log", {})
        proc = subprocess.run(
            [sys.executable, "-c", "import flextoolsmcp; print(flextoolsmcp.__file__)"],
            capture_output=True, text=True, env=env, timeout=120,
        )
        assert os.path.samefile(proc.stdout.strip(), flextoolsmcp.__file__), proc.stderr

    def test_lone_surrogate_in_an_info_message_under_the_production_env(
            self, monkeypatch, tmp_path):
        """What really happens: the JSON result keeps the escaped surrogate and the
        server turns it into U+FFFD; only the console echo shows '?'."""
        run = _drive(monkeypatch, tmp_path, WRITE + "report.Info('bad \\ud800 text')\n")
        _assert_committed_success(run)
        msgs = [m["message"] for m in run.payload["messages"] if m["message"].startswith("bad")]
        assert msgs and "\ud800" not in msgs[0]
        assert msgs[0] == "bad \ufffd text"  # written as an escape, not the raw char
        assert "[INFO] bad ? text" in run.stdout  # the console echo, not the message


class TestCycle2TeardownSteps:
    """Item 6: a TeardownError carries ONE commit step, the teardown one."""

    @pytest.mark.parametrize("env,marker", [
        ({"FAKE_CLOSE_RAISES": 1}, "Do NOT blindly re-run"),
    ])
    def test_teardown_error_has_a_single_leading_commit_step(
            self, monkeypatch, tmp_path, env, marker):
        run = _drive(monkeypatch, tmp_path, WRITE, env=env)
        assert run.payload["error_type"] == "TeardownError"
        steps = run.payload["next_steps"]
        assert marker in steps[0]
        assert not any("MAY have been saved" in s for s in steps)
        assert sum("re-run" in s for s in steps) == 1, steps


# ===========================================================================
# Cycle 3 (follow-up review of cycle 2)
# ===========================================================================

FULL = (
    WRITE + RESULT
    + "result({'k': 1})\nreport.Info('kept message')\n"
)


def _boom(*a, **k):
    raise RuntimeError("post-processing exploded")


def _assert_body_kept(run):
    p = run.payload
    assert p["success"] is False
    assert p["result_data"] == {"k": 1}
    assert any(m["message"] == "kept message" for m in p["messages"])
    assert "summary" in p
    assert p["exit_code"] == 0
    assert p["lcm_undoable_action_count"] == 3
    assert p["writes_committed"] is True
    assert "WERE saved" in p["next_steps"][0]
    assert "error_code" not in p
    assert run.result.is_error
    assert run.closes == 1


class TestCycle3BodySalvage:
    """Item 1: an exception after a committed write keeps the runner's body."""

    def test_control_body_has_the_keys_we_assert(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, FULL)
        _assert_committed_success(run)
        for key in ("result_data", "messages", "summary", "exit_code",
                    "lcm_undoable_action_count"):
            assert key in run.payload, key

    def test_exception_after_a_committed_write_keeps_the_body(self, monkeypatch, tmp_path):
        monkeypatch.setattr(execution_mod, "_cap_info_messages", _boom)
        run = _drive(monkeypatch, tmp_path, FULL)
        _assert_body_kept(run)
        assert "post-processing exploded" in run.payload["error"]
        assert "completed" in run.payload["error"]
        assert "server failed" in run.payload["error"]

    def test_same_when_the_failure_logger_raises(self, monkeypatch, tmp_path):
        monkeypatch.setattr(execution_mod, "_cap_info_messages", _boom)
        monkeypatch.setattr(execution_mod, "_log_operation_failure", _boom)
        run = _drive(monkeypatch, tmp_path, FULL)
        _assert_body_kept(run)

    def test_same_when_normalising_raises(self, monkeypatch, tmp_path):
        monkeypatch.setattr(execution_mod, "normalise_execution_result", _boom)
        run = _drive(monkeypatch, tmp_path, FULL)
        _assert_body_kept(run)

    @pytest.mark.parametrize("broken", [
        "_attach_assistance_if_loop", "_finalize_run_module_response"])
    def test_same_when_building_the_response_raises(self, monkeypatch, tmp_path, broken):
        monkeypatch.setattr(execution_mod, "_cap_info_messages", _boom)
        monkeypatch.setattr(execution_mod, broken, _boom)
        run = _drive(monkeypatch, tmp_path, FULL)
        _assert_body_kept(run)
        assert run.payload["status"] == "error"

    def test_ultimate_fallback_when_every_response_builder_raises(
            self, monkeypatch, tmp_path):
        """Issue #517: plain json.dumps path must still warn about saved writes."""
        monkeypatch.setattr(execution_mod, "_cap_info_messages", _boom)
        monkeypatch.setattr(execution_mod, "_attach_assistance_if_loop", _boom)
        monkeypatch.setattr(execution_mod, "_finalize_run_module_response", _boom)
        monkeypatch.setattr(execution_mod, "json_response", _boom)
        run = _drive(monkeypatch, tmp_path, FULL)
        p = run.payload
        assert p["success"] is False and p["status"] == "error"
        assert p.get("op_id")
        assert p["writes_committed"] is True
        assert any("WERE saved" in s for s in p.get("next_steps", []))

    def test_degraded_subprocess_launch_error_attaches_retry_assistance(
            self, monkeypatch, tmp_path):
        """Issue #729: minimal subprocess-error bodies still get _assistance."""
        _stub_env(monkeypatch, tmp_path)
        monkeypatch.setattr(
            execution_mod, "get_project_write_lock", lambda name: _FakeLock(),
        )
        monkeypatch.setattr(execution_mod, "_finalize_run_module_response", _boom)

        async def _launch_boom(path, timeout_seconds=None):
            raise RuntimeError("launch failed")

        monkeypatch.setattr(execution_mod, "run_script_async", _launch_boom)
        args = {
            "code": "report.Info('x')\n",
            "project_name": "TestProj_rmo",
            "write_enabled": False,
            "skip_api_check": True,
            "skip_module_check": True,
        }
        payload = None
        for _ in range(5):
            content = asyncio.run(execution_mod.handle_run_module(args))
            payload = json.loads(content[0].text)
        assert payload["success"] is False
        assert payload["_assistance"]["pattern_detected"] == "same_error_retry_loop"
        assert payload["_assistance"]["error_code"] == "subprocess_execution_error"

    def test_failed_script_keeps_its_own_error_as_raw_error(self, monkeypatch, tmp_path):
        monkeypatch.setattr(execution_mod, "_cap_info_messages", _boom)
        run = _drive(monkeypatch, tmp_path, WRITE + "raise ValueError('script boom')\n")
        assert run.payload["success"] is False
        assert "script boom" in run.payload["raw_error"]
        assert "post-processing exploded" in run.payload["error"]
        assert "completed" not in run.payload["error"]
        assert run.payload["writes_committed"] is True
        assert "error_code" not in run.payload

    def test_an_unsalvageable_key_is_left_out_and_named_in_one_warning(
            self, monkeypatch, tmp_path):
        # result_data that cannot be serialized: salvage drops it, keeps the rest.
        class Bad:
            pass

        from flextoolsmcp.server.handlers import runner_output as ro

        payload = {"success": False, "warnings": ["w0"]}
        ro.salvage_execution_result(
            {"success": True, "messages": [{"m": 1}], "result_data": {"x": Bad()},
             "summary": {"a": 1}}, payload)
        assert "result_data" not in payload
        assert payload["messages"] == [{"m": 1}] and payload["summary"] == {"a": 1}
        named = [w for w in payload["warnings"] if "result_data" in w]
        assert len(named) == 1 and payload["warnings"][0] == "w0"

    def test_salvage_never_raises_on_hostile_input(self):
        from flextoolsmcp.server.handlers import runner_output as ro

        class Evil(dict):
            def get(self, *a, **k):
                raise RuntimeError("no")

            def __contains__(self, k):
                raise RuntimeError("no")

        payload = {"success": False}
        assert ro.salvage_execution_result(Evil(), payload) is payload
        assert ro.salvage_execution_result(None, payload) is payload


class _RaisingCtx:
    async def __aenter__(self):
        raise RuntimeError("heartbeat exploded")

    async def __aexit__(self, *exc):
        return False


class TestCycle3LaunchFlag:
    """Item 2: an exception between launch and the commit line stays 'unknown'."""

    def test_exception_from_the_heartbeat_on_a_write_run(self, monkeypatch, tmp_path):
        monkeypatch.setattr(execution_mod, "progress_heartbeat", lambda *a, **k: _RaisingCtx())
        run = _drive(monkeypatch, tmp_path, WRITE)
        assert run.payload["success"] is False
        assert "heartbeat exploded" in run.payload["error"]
        assert run.payload["writes_committed"] is None
        assert "MAY have been saved" in run.payload["next_steps"][0]

    def test_exception_inside_the_timeout_branch_on_a_write_run(self, monkeypatch, tmp_path):
        monkeypatch.setattr(execution_mod, "_log_operation_failure", _boom)
        run = _drive(monkeypatch, tmp_path, WRITE, runner_result={
            "stdout": "", "stderr": "", "timeout": True, "returncode": -1})
        assert run.payload["success"] is False
        assert run.payload["writes_committed"] is None
        assert "MAY have been saved" in run.payload["next_steps"][0]

    def test_a_backup_that_raises_before_launch_carries_no_write_status(
            self, monkeypatch, tmp_path):
        monkeypatch.setattr(execution_mod.write_ladder, "take_backup", _boom)
        run = _drive(monkeypatch, tmp_path, WRITE)
        assert run.payload["success"] is False
        assert "post-processing exploded" in run.payload["error"]
        assert "writes_committed" not in run.payload
        assert "next_steps" not in run.payload
        assert run.closes == 0


FAKE_FALSE = COMMIT_MARKER + " false"


class TestCycle3FakeFalse:
    """Item 3: a script cannot fake `false` (safe to re-run)."""

    def test_fake_line_then_hard_exit_is_unknown(self, monkeypatch, tmp_path):
        code = WRITE + "print(%r, flush=True)\nimport os\nos._exit(0)\n" % FAKE_FALSE
        run = _drive(monkeypatch, tmp_path, code)
        assert run.payload["success"] is False
        assert run.payload["writes_committed"] is None
        assert "MAY have been saved" in run.payload["next_steps"][0]

    def test_fake_line_before_a_normal_finish_gives_the_real_value(self, monkeypatch, tmp_path):
        code = WRITE + "print(%r, flush=True)\nraise ValueError('boom')\n" % FAKE_FALSE
        run = _drive(monkeypatch, tmp_path, code)
        _assert_failed_after_write(run, True)

    def test_a_genuine_open_failure_is_still_false(self, monkeypatch, tmp_path):
        run = _drive(monkeypatch, tmp_path, WRITE, env={"FAKE_OPEN_RAISES": 1})
        assert run.payload["success"] is False
        assert run.payload["writes_committed"] is False

    def test_parser_trusts_false_only_with_one_line_and_a_result_block(self):
        from flextoolsmcp.server.handlers import runner_output as ro

        block = RESULT_MARKER + "\n" + json.dumps({"success": False}) + "\n"
        line = FAKE_FALSE + "\n"
        assert ro.parse_commit_status(line + block) == (True, False)
        assert ro.parse_commit_status(line) == (True, None)
        assert ro.parse_commit_status(line + line + block) == (True, None)
        assert ro.parse_commit_status(line + COMMIT_MARKER + " true\n" + block) == (True, True)
        assert ro.parse_commit_status(COMMIT_MARKER + " null\n") == (True, None)
        assert ro.parse_commit_status(COMMIT_MARKER + " true\n") == (True, True)


class TestCycle3MarkerRule:
    """Item 4: JSONDecodeError vs NoResultMarker uses the start-of-line rule."""

    MID = "[INFO] see " + RESULT_MARKER + " {\"success\": true}\n"

    def test_mid_line_marker_is_no_result_marker(self, monkeypatch, tmp_path):
        run = _canned_stdout(monkeypatch, tmp_path, self.MID)
        assert run.payload["error_type"] == "NoResultMarker"

    def test_start_of_line_marker_without_json_is_a_decode_error(self, monkeypatch, tmp_path):
        run = _canned_stdout(monkeypatch, tmp_path, RESULT_MARKER + "\nnot json")
        assert run.payload["error_type"] == "JSONDecodeError"

    def test_scan_runner_mid_line_marker_is_no_result_marker(self, monkeypatch):
        res = TestScanRunnerParsing()._scan(monkeypatch, self.MID)
        assert res["ran"] is False and res["error_type"] == "NoResultMarker"
