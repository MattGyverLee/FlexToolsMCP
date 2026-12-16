#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ruff: noqa: F811 -- pytest fixtures imported by name, then used as arguments
"""Live checks for the run_module output follow-up to #498.

A COMPLETED write must never be reported as a plain failure, and a failed run
must never invite a duplicate write. Each test sets a unique gloss on the
seeded sense (``seeded_entry`` from the #92 e2e file), runs one odd ending, and
reads the gloss back BY GUID in a SEPARATE run.

Needs real FieldWorks and a scratch project (``FLEXTOOLSMCP_E2E_SCRATCH_PROJECT``).
Marked ``requires_flex``; the autosave test also needs a project whose name
starts with ``CP4-Scratch-``. Not run in the normal suite.
"""

import os
import uuid

import pytest

# Fixtures and helpers are reused as they are, not copied.
from test_issue92_write_path_e2e import (  # noqa: F401  (fixtures are used by name)
    _find_marker,
    residue_sweep,
    run_with_contention_retry,
    seeded_entry,
)

pytestmark = pytest.mark.requires_flex

#: Seconds allowed for each run (a write run opens and closes the project).
RUN_TIMEOUT_SECONDS = 600
#: The autosave test only runs against a project named like this.
AUTOSAVE_PROJECT_PREFIX = "CP4-Scratch-"
#: Seconds the autosave script waits before it dies (liblcm saves idle units).
AUTOSAVE_SLEEP_SECONDS = 20


def new_gloss():
    return "cp2-" + uuid.uuid4().hex[:10]


def _indent(lines, prefix="    "):
    return "".join(prefix + ln + "\n" for ln in lines)


def write_script(seeded, gloss, tail_lines):
    """Set ``gloss`` on the seeded sense, then run ``tail_lines`` (guarded)."""
    return (
        "if modifyAllowed:\n"
        + _indent(seeded.lookup_lines)
        + f"    project.Senses.SetGloss(s, {gloss!r}, ws_handle)\n"
        + _indent(tail_lines)
        + "else:\n"
        "    report.Error('modifyAllowed is False -- write_enabled did not propagate')\n"
    )


def read_script(seeded):
    return (
        "\n".join(seeded.lookup_lines) + "\n"
        "report.Info('persisted_gloss=' + (project.Senses.GetGloss(s, ws_handle) or ''))\n"
    )


def script_a(seeded, gloss):
    return write_script(seeded, gloss, [
        "report.Info('done', object())",
        "report.Info('entry', e)",
    ])


def script_b(seeded, gloss):
    return write_script(seeded, gloss, [
        "report.Info('written')",
        "raise RuntimeError('boom after the write')",
    ])


def script_c(seeded, gloss):
    return write_script(seeded, gloss, [
        "import sys",
        "report.Info('written')",
        "sys.exit(0)",
    ])


def script_d(seeded, gloss):
    return write_script(seeded, gloss, [
        "project.SaveChanges()",
        "raise RuntimeError('boom after SaveChanges')",
    ])


def script_e(seeded, gloss):
    return write_script(seeded, gloss, [
        "import os, time",
        f"time.sleep({AUTOSAVE_SLEEP_SECONDS})",
        "os._exit(3)",
    ])


def script_f(seeded, gloss):
    return write_script(seeded, gloss, [
        "import sys",
        "report.Info('written')",
        "sys.stdout.close()",
    ])


def script_g(seeded, gloss):
    return write_script(seeded, gloss, [
        "import io, sys",
        "report.Info('written')",
        "_old = sys.stdout",
        "_wrapper = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')",
        "sys.stdout = _old",
        "del _wrapper",
    ])


def _write(seeded, code):
    return run_with_contention_retry(
        seeded.run, code, write_enabled=True, confirmed=True,
        backup_before_write=False, timeout_seconds=RUN_TIMEOUT_SECONDS,
    )


def _read_back(seeded):
    """The gloss on the seeded sense, read BY GUID in a separate run."""
    result = run_with_contention_retry(
        seeded.run, read_script(seeded), write_enabled=False,
        timeout_seconds=RUN_TIMEOUT_SECONDS,
    )
    assert result.get("success") is True, f"read-back failed: {result}"
    return _find_marker(result.get("messages"), "persisted_gloss=")


def run_case(name, seeded, builder):
    """Pre-read by GUID, write, post-read by GUID; print one EVIDENCE line.

    Returns ``(result, gloss, post)``. The pre-write gloss must equal the
    seeded gloss, so a pass cannot come from a stale value.
    """
    gloss = new_gloss()
    pre = _read_back(seeded)
    assert pre == seeded.seed_gloss, (
        f"pre-write gloss {pre!r} != seeded gloss {seeded.seed_gloss!r}"
    )
    result = _write(seeded, builder(seeded, gloss))
    post = _read_back(seeded)
    print(
        f"EVIDENCE test={name} sense_guid={seeded.sense_guid} pre={pre} "
        f"written={gloss} post={post} success={result.get('success')} "
        f"writes_committed={result.get('writes_committed')}"
    )
    return result, gloss, post


def _assert_failed_after_write(result):
    assert result.get("success") is False, result
    assert result.get("writes_committed") is True, result
    steps = result.get("next_steps") or []
    assert steps, result
    assert "WERE saved" in steps[0] and "Do NOT re-run" in steps[0], steps


def test_a_non_json_refs_keep_the_write_a_success(seeded_entry):
    result, gloss, post = run_case("a", seeded_entry, script_a)
    assert result.get("success") is True, result
    assert result.get("status") == "ok", result
    refs = {m["message"]: m["ref"] for m in result["messages"] if m.get("message") in ("done", "entry")}
    assert isinstance(refs.get("done"), str) and isinstance(refs.get("entry"), str), refs
    assert post == gloss


def test_b_write_then_raise_says_the_write_was_saved(seeded_entry):
    result, gloss, post = run_case("b", seeded_entry, script_b)
    _assert_failed_after_write(result)
    assert "boom after the write" in str(result.get("error")), result
    assert post == gloss


def test_c_sys_exit_zero_is_a_success(seeded_entry):
    result, gloss, post = run_case("c", seeded_entry, script_c)
    assert result.get("success") is True, result
    assert post == gloss


def test_d_savechanges_then_raise_says_the_write_was_saved(seeded_entry):
    result, gloss, post = run_case("d", seeded_entry, script_d)
    _assert_failed_after_write(result)
    assert post == gloss


@pytest.fixture
def autosave_gate():
    """Skip before anything is seeded unless the project is a CP4 scratch one."""
    from conftest import SCRATCH_PROJECT_ENV

    name = os.environ.get(SCRATCH_PROJECT_ENV, "")
    if not name.startswith(AUTOSAVE_PROJECT_PREFIX):
        pytest.skip(
            f"the autosave test kills the runner mid-write; it only runs against "
            f"a project named {AUTOSAVE_PROJECT_PREFIX}*"
        )


def test_e_autosave_after_a_hard_exit_is_unknown(autosave_gate, seeded_entry):
    """No CloseProject runs, so the status is unknown (null). Whether liblcm's
    autosave persisted the write is PRINTED, not asserted: it is the open
    question this test exists to answer."""
    assert seeded_entry.project_name.startswith(AUTOSAVE_PROJECT_PREFIX), seeded_entry.project_name
    result, gloss, post = run_case("e", seeded_entry, script_e)
    assert result.get("success") is False, result
    assert "writes_committed" in result and result["writes_committed"] is None, result
    steps = result.get("next_steps") or []
    assert steps and "MAY have been saved" in steps[0], steps
    print(f"AUTOSAVE_PERSISTED={post == gloss}")


def _assert_written_success(result):
    assert result.get("success") is True, result
    assert any(m.get("message") == "written" for m in result.get("messages") or []), result


def test_f_closed_stdout_keeps_the_write_a_success(seeded_entry):
    result, gloss, post = run_case("f", seeded_entry, script_f)
    _assert_written_success(result)
    assert post == gloss


def test_g_wrapped_then_restored_stdout_keeps_the_write_a_success(seeded_entry):
    result, gloss, post = run_case("g", seeded_entry, script_g)
    _assert_written_success(result)
    assert post == gloss
