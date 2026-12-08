#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CP1 / issue #92 end-to-end regression: the write path that was never
actually covered by a test.

Issue #92 found that ``undoable=True`` (the default whenever
``write_enabled=True``, per issue #55 Rung 1) made flexicon's
``OpenProject`` skip ``BeginNonUndoableTask()``, so every mutating call
either raised ``TypeError`` (multi-mutation methods going through
``_begin_undo_fn``) or ``InvalidOperationException`` (simple setters like
``SetGloss``) -- and the module's own ``except Exception`` block then
reported ``result["success"] = True`` anyway. Every unit test in this repo
stubs ``run_script_async``, so nothing ever caught this: 27
``write_enabled: true`` records in operations.jsonl, zero with
``undoable: true``.

CP1 fixed this by hardcoding ``undoable=False`` at the generated
``OpenProject`` call and by demoting ``success`` whenever the run reported
any ``report.Error()``. Issue #144 re-derived CP1's premise: it does not
hold on flexicon builds that advertise the "per-operation-uow" capability
(``getattr(flexicon, "CAPABILITIES", frozenset())``), where ``undoable=True``
opens no session envelope but persists writes correctly because each
mutation opens its own named task instead. The generated runner now probes
that capability rather than hardcoding ``False``, so this test exercises
whichever mode the installed flexicon actually chooses -- it is the one
that would have caught the original regression either way: it drives the
REAL ``flextools_run_module`` handler (not a stub) against a real
FieldWorks project, sets a gloss, closes the project, reopens it, and
asserts the write actually reached disk.

This is a live, mutating test. It SKIPS when no scratch project is
configured, and FAILS in that case under FLEXLIBS_REQUIRE_LIVE=1 (so the live
gate cannot pass with zero tests run). Per constitution Principle II, live
writes to Target, Sena 3 or a sandbox run unattended. To run it:

  1. Point FLEXTOOLSMCP_E2E_SCRATCH_PROJECT at a real FieldWorks project name
     (Target, Sena 3 or a sandbox; FLEx closed, or opened in shared mode). It
     may be shared and non-empty: each test seeds its own TEST_seed_ entry.
  2. Run: pytest tests/test_issue92_write_path_e2e.py -m requires_flex -v

Never point it at a project other than Target, Sena 3 or a disposable sandbox.
"""

import asyncio
import json
import re
import time
import uuid

import pytest

from conftest import require_live_flexicon, require_scratch_project

pytestmark = pytest.mark.requires_flex


def _parse(resp_list):
    item = resp_list[0]
    text = item["text"] if isinstance(item, dict) else item.text
    return json.loads(text)


def _find_marker(messages, prefix):
    """Pull `prefix<value>` back out of a run_module response's messages."""
    for m in messages or []:
        text = m.get("message", "") if isinstance(m, dict) else ""
        match = re.match(re.escape(prefix) + r"(.+)$", text)
        if match:
            return match.group(1)
    return None


class _Seeded:
    """Handle to the disposable TEST_ entry+sense seeded by ``seeded_entry``."""

    def __init__(self, project_name, run, entry_guid, sense_guid, seed_gloss):
        self.project_name = project_name
        self.run = run
        self.entry_guid = entry_guid
        self.sense_guid = sense_guid
        self.seed_gloss = seed_gloss
        # Lines that bind ``e`` (entry), ``s`` (sense) and ``ws_handle`` BY GUID
        # (Hvo is not stable across reopen; project.Object resolves a GUID and
        # raises if it is gone). Usable at module level or indented.
        self.lookup_lines = [
            "from SIL.LCModel import ILexEntry, ILexSense",
            f"e = ILexEntry(project.Object({entry_guid!r}))",
            f"s = ILexSense(project.Object({sense_guid!r}))",
            "ws_handle = project.GetDefaultAnalysisWSHandle()",
        ]


SEED_PREFIX = "TEST_seed_"
# Generous: seed lifetime is minutes; 240 absorbs DST and cross-timezone stamps.
SWEEP_MIN_AGE_MINUTES = 240
# Backoff between retries when Target is held by another session (contention).
CONTENTION_BACKOFF_SECONDS = (15, 30, 60)
_CONTENTION_CODES = frozenset({"held_by_other", "project_locked"})


def is_contention(result):
    """True when a run_module result shows CONTENTION (wait and retry).

    Contention is ``project_locked`` / ``held_by_other``: another session holds
    the project. Any other failure is NOT contention and must fail at once.
    """
    if not isinstance(result, dict) or result.get("success") is True:
        return False
    if result.get("error_code") in _CONTENTION_CODES:
        return True
    err = result.get("error")
    if isinstance(err, dict) and err.get("code") in _CONTENTION_CODES:
        return True
    refusal_text = json.dumps(
        {k: result.get(k) for k in ("verdict", "project_lock", "holder_pid")},
        default=str,
    )
    return "held_by_other" in refusal_text


def run_with_contention_retry(run, code, delays=CONTENTION_BACKOFF_SECONDS,
                              sleep=time.sleep, **extra):
    """Run ``code``; retry after each delay ONLY while the result is contention.

    Returns the last result (success, a non-contention failure, or the final
    contention result once the delays are exhausted). Never kills a process.
    """
    result = run(code, **extra)
    for delay in delays:
        if not is_contention(result):
            return result
        print(f"[E2E] Target contended ({result.get('error_code')}); retry in {delay}s")
        sleep(delay)
        result = run(code, **extra)
    return result


def select_sweep_deletions(entries, prefix=SEED_PREFIX,
                           min_age_minutes=SWEEP_MIN_AGE_MINUTES):
    """Pure selection rule: headword starts with ``prefix`` AND age >= minimum.

    ``entries`` is a list of ``{"guid", "headword", "age_minutes"}`` dicts.
    The age guard keeps the sweep off a concurrent run's in-flight seed.
    """
    return [
        e for e in entries
        if str(e.get("headword") or "").startswith(prefix)
        and e.get("age_minutes") is not None
        and e["age_minutes"] >= min_age_minutes
    ]


_SWEEP_SCAN_CODE = (
    # READ-ONLY. Age is computed here from DateCreated (ILexEntry.DateCreated,
    # a .NET DateTime) and this run's clock, so no DateTime crosses the boundary.
    "import json\n"
    "from System import DateTime\n"
    "now = DateTime.Now\n"
    "found = []\n"
    "for x in list(project.LexEntry.GetAll()):\n"
    "    hw = project.LexEntry.GetHeadword(x) or ''\n"
    f"    if hw.startswith({SEED_PREFIX!r}):\n"
    "        age = (now - x.DateCreated).TotalMinutes\n"
    "        if age < 0:\n"
    "            continue\n"
    f"        if age < {SWEEP_MIN_AGE_MINUTES}:\n"
    "            continue\n"
    "        found.append({'guid': str(x.Guid), 'headword': hw, 'age_minutes': age})\n"
    "report.Info('seed_residue=' + json.dumps(found))\n"
)


def _delete_by_guid_code(guids):
    return (
        "if modifyAllowed:\n"
        f"    wanted = set({sorted(guids)!r})\n"
        "    for x in list(project.LexEntry.GetAll()):\n"
        "        if str(x.Guid) in wanted:\n"
        "            hw = project.LexEntry.GetHeadword(x) or ''\n"
        f"            if not hw.startswith({SEED_PREFIX!r}):\n"
        "                continue\n"
        "            project.LexEntry.Delete(x)\n"
        "            report.Info('swept ' + str(x.Guid) + ' ' + hw)\n"
    )


_runner_cache = {}


def _get_runner():
    """Initialise the kernel once and return ``(project_name, _run)``."""
    if "runner" in _runner_cache:
        return _runner_cache["runner"]
    require_live_flexicon()
    project_name = require_scratch_project()

    from flextoolsmcp.server import APIIndex, kernel, project_discovery
    from flextoolsmcp.server.handlers import execution as execution_mod

    kernel.initialize_kernel()
    kernel.set_api_index(APIIndex.load(kernel.get_index_dir()))
    if kernel.get_operations_logger() is None:
        kernel.init_operations_logger()

    # Real project resolution (no monkeypatching) -- this must be a real,
    # on-disk FieldWorks project the caller has already picked.
    resolved, err = project_discovery.resolve_or_explain(project_name)
    assert err is None, f"could not resolve scratch project {project_name!r}: {err}"
    project_name = resolved or project_name

    def _run(code, **extra):
        args = {
            "code": code,
            "project_name": project_name,
            "skip_api_check": True,
            "skip_module_check": True,
            "user_intent": "#92/#474 e2e: seeded TEST_ entry write-persistence check.",
        }
        args.update(extra)
        return _parse(asyncio.run(execution_mod.handle_run_module(args)))

    _runner_cache["runner"] = (project_name, _run)
    return _runner_cache["runner"]


def run_residue_sweep(run):
    """Scan for stale ``TEST_seed_`` residue and delete only the eligible GUIDs.

    Read-only scan first; a write run starts ONLY when the selection helper
    finds candidates (prefix match AND age >= SWEEP_MIN_AGE_MINUTES, so a
    concurrent run's in-flight seed is left alone). Contention gets the same
    bounded retry as cleanup. If the sweep cannot run, warn and return; never
    fail the session. ``run`` is the call boundary (mocked in helper tests).
    """
    try:
        scan = run_with_contention_retry(run, _SWEEP_SCAN_CODE, write_enabled=False)
        raw = _find_marker(scan.get("messages"), "seed_residue=")
        if scan.get("success") is not True or raw is None:
            print(f"[E2E-SWEEP] WARN scan could not run; continuing: {scan}")
            return
        seen = json.loads(raw)
        candidates = select_sweep_deletions(seen)
        if not candidates:
            print(f"[E2E-SWEEP] nothing eligible ({len(seen)} {SEED_PREFIX} entries "
                  f"seen, none >= {SWEEP_MIN_AGE_MINUTES} min old)")
            return
        res = run_with_contention_retry(
            run, _delete_by_guid_code([c["guid"] for c in candidates]),
            write_enabled=True, confirmed=True, backup_before_write=False,
        )
        if res.get("success") is not True:
            print(f"[E2E-SWEEP] WARN delete could not run; continuing: {res}")
            return
        for m in res.get("messages") or []:
            if isinstance(m, dict) and str(m.get("message", "")).startswith("swept "):
                print(f"[E2E-SWEEP] deleted {m['message'][len('swept '):]}")
    except Exception as exc:  # sweep is best-effort; never fail the session
        print(f"[E2E-SWEEP] WARN sweep failed; continuing: {exc!r}")


@pytest.fixture(scope="session")
def residue_sweep():
    """Once per session, before any seeding: remove stale ``TEST_seed_`` residue."""
    _, run = _get_runner()  # skip/fail semantics of the live gate stay intact
    run_residue_sweep(run)


@pytest.fixture
def seeded_entry(residue_sweep):
    """Seed ONE disposable TEST_ entry+sense, track it by GUID, delete it after.

    The scratch project (Target) is shared and non-empty, so each live test
    seeds its own entry through the same ``handle_run_module`` write path the
    tests exercise, picks it by GUID (never ``entries[0]``), and deletes it in
    teardown. Cleanup retries on contention (``held_by_other`` /
    ``project_locked``) and the teardown asserts ABSENCE (the GUID no longer
    resolves; no headword with this run's marker remains), never a count.
    """
    project_name, _run = _get_runner()

    seed_gloss = f"{SEED_PREFIX}{uuid.uuid4().hex[:8]}"
    count_code = "report.Info('entry_count=' + str(len(list(project.LexEntry.GetAll()))))\n"
    before = run_with_contention_retry(_run, count_code, write_enabled=False)
    assert before.get("success") is True, f"entry-count (before) failed: {before}"
    count_before = _find_marker(before.get("messages"), "entry_count=")
    assert count_before is not None, f"no entry_count marker: {before}"
    seed_code = (
        "if modifyAllowed:\n"
        "    ws_handle = project.GetDefaultAnalysisWSHandle()\n"
        f"    entry = project.LexEntry.Create({seed_gloss!r})\n"
        "    sense = list(project.LexEntry.GetAllSenses(entry))[0]\n"
        f"    project.Senses.SetGloss(sense, {seed_gloss!r}, ws_handle)\n"
        "    report.Info('entry_guid=' + str(entry.Guid))\n"
        "    report.Info('sense_guid=' + str(sense.Guid))\n"
        "else:\n"
        "    report.Error('modifyAllowed is False')\n"
    )
    seed = run_with_contention_retry(
        _run, seed_code, write_enabled=True, confirmed=True, backup_before_write=False
    )
    entry_guid = _find_marker(seed.get("messages"), "entry_guid=")
    sense_guid = _find_marker(seed.get("messages"), "sense_guid=")

    try:
        # Asserts are INSIDE the try so a seed that landed but cannot be parsed
        # still reaches the finally's marker-based delete (no orphan window).
        assert seed.get("success") is True, f"could not seed TEST_ entry: {seed}"
        assert entry_guid and sense_guid, f"could not recover seeded guids: {seed}"
        yield _Seeded(project_name, _run, entry_guid, sense_guid, seed_gloss)
    finally:
        if entry_guid:
            match_expr = f"str(x.Guid) == {entry_guid!r}"
        else:
            # GUID unknown: delete by this run's unique, exact seed headword.
            match_expr = f"(project.LexEntry.GetHeadword(x) or '') == {seed_gloss!r}"
        cleanup = run_with_contention_retry(
            _run,
            "if modifyAllowed:\n"
            "    for x in list(project.LexEntry.GetAll()):\n"
            f"        if {match_expr}:\n"
            "            project.LexEntry.Delete(x)\n"
            "            report.Info('deleted TEST_ entry')\n",
            write_enabled=True,
            confirmed=True,
            backup_before_write=False,
        )
        absence = run_with_contention_retry(
            _run,
            count_code
            + "guid_hits = 0\n"
            "marker_hits = []\n"
            "for x in list(project.LexEntry.GetAll()):\n"
            f"    if str(x.Guid) == {entry_guid!r}:\n"
            "        guid_hits += 1\n"
            "    hw = project.LexEntry.GetHeadword(x) or ''\n"
            f"    if {seed_gloss!r} in hw:\n"
            "        marker_hits.append(hw)\n"
            "report.Info('guid_hits=' + str(guid_hits))\n"
            "report.Info('marker_hits=' + str(len(marker_hits)))\n",
            write_enabled=False,
        )
    # Teardown asserts live OUTSIDE ``finally`` so they cannot mask a test
    # failure's own exception; the cleanup run itself still always executes.
    assert cleanup.get("success") is True, f"TEST_ cleanup failed: {cleanup}"
    assert absence.get("success") is True, f"absence check failed to run: {absence}"
    count_after = _find_marker(absence.get("messages"), "entry_count=")
    # Counts are INFORMATIONAL only: Target is shared, others may change it.
    print(f"[E2E] entry_count before={count_before} after={count_after} (informational)")
    assert _find_marker(absence.get("messages"), "guid_hits=") == "0", (
        f"seeded entry {entry_guid} still resolves after cleanup: {absence}"
    )
    assert _find_marker(absence.get("messages"), "marker_hits=") == "0", (
        f"headword with marker {seed_gloss} remains after cleanup: {absence}"
    )


def test_setgloss_persists_across_close_and_reopen(seeded_entry):
    """flextools_run_module: SetGloss -> CloseProject -> reopen -> persisted.

    This is the exact scenario CP1 fixed: a write (SetGloss) made under the
    real generated-script OpenProject/CloseProject cycle, verified by
    re-opening the project in a SEPARATE subprocess (a second
    flextools_run_module call) and reading the value back.
    """
    project_name = seeded_entry.project_name
    from flextoolsmcp.server.handlers import execution as execution_mod

    marker = f"cp1-e2e-{uuid.uuid4().hex[:8]}"

    write_code = (
        "if modifyAllowed:\n"
        + "".join("    " + ln + "\n" for ln in seeded_entry.lookup_lines)
        + f"    project.Senses.SetGloss(s, {marker!r}, ws_handle)\n"
        "    report.Info('wrote gloss')\n"
        "else:\n"
        "    report.Error('modifyAllowed is False -- write_enabled did not propagate')\n"
    )

    write_args = {
        "code": write_code,
        "project_name": project_name,
        "write_enabled": True,
        "confirmed": True,
        "skip_api_check": True,
        "skip_module_check": True,
        "backup_before_write": False,
        "user_intent": "CP1/#92 e2e regression: SetGloss must persist across reopen.",
    }
    write_result = asyncio.run(execution_mod.handle_run_module(write_args))
    write_data = _parse(write_result)

    assert write_data.get("success") is True, (
        "write run_module call did not report success -- this is exactly the "
        f"CP1/#92 regression this test guards against. Response: {write_data}"
    )

    # Re-query the seeded sense BY GUID after the reopen.
    read_code = (
        "\n".join(seeded_entry.lookup_lines) + "\n"
        "gloss = project.Senses.GetGloss(s, ws_handle)\n"
        "report.Info('persisted_gloss=' + gloss)\n"
    )

    read_args = {
        "code": read_code,
        "project_name": project_name,
        "write_enabled": False,
        "skip_api_check": True,
        "skip_module_check": True,
        "user_intent": "CP1/#92 e2e regression: read back the gloss set by the prior call.",
    }
    read_result = asyncio.run(execution_mod.handle_run_module(read_args))
    read_data = _parse(read_result)

    assert read_data.get("success") is True, (
        f"read-back run_module call failed: {read_data}"
    )
    persisted_gloss = _find_marker(read_data.get("messages"), "persisted_gloss=")
    assert persisted_gloss == marker, (
        f"SetGloss did not persist across CloseProject/reopen: "
        f"expected {marker!r}, got {persisted_gloss!r}"
    )


def test_applysyncableproperties_persists_across_close_and_reopen(seeded_entry):
    """flextools_run_module: ApplySyncableProperties -> reopen -> persisted.

    The second half of SPEC Verification step 1. ``SetGloss`` (above) is a
    *simple setter*: under the pre-CP1 ``undoable=True`` default it failed
    inside ``UnitOfWorkService.RegisterCommon`` with
    ``InvalidOperationException``. ``ApplySyncableProperties`` is a
    *multi-mutation* method, which failed a different way -- through
    flexicon's one-argument ``_begin_undo_fn`` against LCM's two-argument
    ``BeginUndoTask(bstrUndo, bstrRedo)`` -> ``TypeError``. Both legs have
    to be proven or CP1 is only half verified.

    Writes two differently-shaped fields in one call: ``Definition`` (a
    multistring, serialized as a ``{ws_id: text}`` dict) and
    ``ScientificName`` (a plain ``str``).
    """
    project_name = seeded_entry.project_name
    from flextoolsmcp.server.handlers import execution as execution_mod

    marker = f"cp1-asp-{uuid.uuid4().hex[:8]}"

    # Pick a writing system id off a populated multistring rather than
    # hardcoding 'en', so this runs against any scratch project.
    _ws_pick = (
        "    ws_id = None\n"
        "    for _k in ('Gloss', 'Definition'):\n"
        "        if props.get(_k):\n"
        "            ws_id = sorted(props[_k].keys())[0]\n"
        "            break\n"
        "    if ws_id is None:\n"
        "        ws_id = 'en'\n"
    )

    write_code = (
        "if modifyAllowed:\n"
        + "".join("    " + ln + "\n" for ln in seeded_entry.lookup_lines)
        + "    sense = s\n"
        "    props = project.Senses.GetSyncableProperties(sense)\n"
        + _ws_pick
        + "    report.Info('ws_id=' + str(ws_id))\n"
        f"    props['Definition'] = {{ws_id: {marker!r}}}\n"
        f"    props['ScientificName'] = {marker!r}\n"
        "    project.Senses.ApplySyncableProperties(sense, props)\n"
        "    report.Info('applied syncable properties')\n"
        "else:\n"
        "    report.Error('modifyAllowed is False -- write_enabled did not propagate')\n"
    )

    write_args = {
        "code": write_code,
        "project_name": project_name,
        "write_enabled": True,
        "confirmed": True,
        "skip_api_check": True,
        "skip_module_check": True,
        "backup_before_write": False,
        "user_intent": (
            "CP1/#92 e2e regression: the multi-mutation write path "
            "(ApplySyncableProperties) must persist across reopen."
        ),
    }
    write_result = asyncio.run(execution_mod.handle_run_module(write_args))
    write_data = _parse(write_result)

    assert write_data.get("success") is True, (
        "ApplySyncableProperties run_module call did not report success -- this "
        "is the multi-mutation half of the CP1/#92 regression (the "
        f"_begin_undo_fn/BeginUndoTask arity failure). Response: {write_data}"
    )

    ws_id = _find_marker(write_data.get("messages"), "ws_id=")
    assert ws_id, f"could not recover ws_id marker from write response: {write_data}"

    # Re-query the seeded sense BY GUID after the reopen.
    read_code = (
        "\n".join(seeded_entry.lookup_lines) + "\n"
        "props = project.Senses.GetSyncableProperties(s)\n"
        f"report.Info('persisted_definition=' + str(props.get('Definition', {{}}).get({ws_id!r}, '')))\n"
        "report.Info('persisted_scientificname=' + str(props.get('ScientificName', '')))\n"
    )

    read_args = {
        "code": read_code,
        "project_name": project_name,
        "write_enabled": False,
        "skip_api_check": True,
        "skip_module_check": True,
        "user_intent": (
            "CP1/#92 e2e regression: read back the fields set by "
            "ApplySyncableProperties in the prior call."
        ),
    }
    read_result = asyncio.run(execution_mod.handle_run_module(read_args))
    read_data = _parse(read_result)

    assert read_data.get("success") is True, (
        f"read-back run_module call failed: {read_data}"
    )

    persisted_definition = _find_marker(read_data.get("messages"), "persisted_definition=")
    persisted_sciname = _find_marker(read_data.get("messages"), "persisted_scientificname=")
    assert persisted_definition == marker, (
        f"ApplySyncableProperties did not persist the multistring field: "
        f"expected {marker!r}, got {persisted_definition!r}"
    )
    assert persisted_sciname == marker, (
        f"ApplySyncableProperties did not persist the plain-string field: "
        f"expected {marker!r}, got {persisted_sciname!r}"
    )


def test_validate_only_write_module_leaves_lcm_unchanged_across_reopen(seeded_entry):
    """#474 / P-A2: validate_only on a WRITING module must not touch the LCM.

    Reads a sense's gloss (pre-state), runs ``handle_run_module`` with
    ``validate_only=True`` and ``write_enabled=True`` on a module that would
    ``SetGloss`` that sense, then re-reads the gloss in a fresh
    ``flextools_run_module`` call (a separate OpenProject/CloseProject cycle,
    i.e. a reopen) and asserts it is unchanged. Fails -- never skips -- under
    FLEXLIBS_REQUIRE_LIVE=1 when the scratch project is unavailable.
    """
    _run = seeded_entry.run
    lookup_lines = seeded_entry.lookup_lines
    seed_gloss = seeded_entry.seed_gloss

    read_code = "\n".join(
        lookup_lines + ["report.Info('gloss=' + project.Senses.GetGloss(s, ws_handle))"]
    ) + "\n"
    # 1. Pre-state read from the LCM.
    pre = _run(read_code, write_enabled=False)
    assert pre.get("success") is True, f"pre-state read failed: {pre}"
    pre_gloss = _find_marker(pre.get("messages"), "gloss=") or ""
    assert pre_gloss == seed_gloss, f"seed not readable: {pre_gloss!r}"

    # 2. validate_only + write_enabled on a module that WRITES that field.
    marker = f"TEST_validate-only-{uuid.uuid4().hex[:8]}"
    write_code = (
        "if modifyAllowed:\n"
        + "".join("    " + ln + "\n" for ln in lookup_lines)
        + f"    project.Senses.SetGloss(s, {marker!r}, ws_handle)\n"
        "    report.Info('wrote gloss')\n"
    )
    vo = _run(
        write_code,
        write_enabled=True,
        confirmed=True,
        validate_only=True,
        backup_before_write=False,
    )
    assert vo.get("validate_only") is True, f"validate_only not honoured: {vo}"
    # run_mode: live. The response has no ``run_mode`` field; "live" is shown by
    # the validate_only verdict coming from a real LCM-backed preflight: the
    # project-lock probe actually ran against the on-disk project.
    assert vo.get("status") == "validated", f"expected validated: {vo}"
    assert (vo.get("project_lock") or {}).get("probed") is True, (
        f"validate_only did not probe the live project: {vo}"
    )
    print("[E2E-474] run_mode=live (project_lock probed against the real project)")

    # 3+4. Reopen (fresh call) and re-query: must be unchanged.
    post = _run(read_code, write_enabled=False)
    assert post.get("success") is True, f"post-state read failed: {post}"
    post_gloss = _find_marker(post.get("messages"), "gloss=") or ""
    print(f"[E2E-474] pre_gloss={pre_gloss!r} post_gloss={post_gloss!r}")
    assert post_gloss == pre_gloss, (
        f"validate_only mutated the LCM: pre={pre_gloss!r} post={post_gloss!r}"
    )
    assert marker not in post_gloss


def test_unguarded_write_is_rejected_and_leaves_lcm_unchanged(seeded_entry):
    """P-A3: a raw write OUTSIDE ``if modifyAllowed:`` is rejected pre-flight.

    The module calls ``SetGloss`` on the seeded entry's sense with no
    ``modifyAllowed`` guard (the unprotected_writes gate). The rejected run
    must (a) return the gate's error_code and (b) leave the LCM untouched:
    a SEPARATE reopen reads the seeded gloss by GUID (not empty, not the
    attempted value). A control then writes the same value through the guarded
    path and the reopen read-back must see it, proving the read-back can
    detect a write.
    """
    _run = seeded_entry.run
    lookup_lines = seeded_entry.lookup_lines
    seed_gloss = seeded_entry.seed_gloss
    new_value = f"TEST_unguarded-{uuid.uuid4().hex[:8]}"
    assert new_value != seed_gloss

    read_code = "\n".join(
        lookup_lines + ["report.Info('gloss=' + project.Senses.GetGloss(s, ws_handle))"]
    ) + "\n"

    def _read_gloss():
        r = _run(read_code, write_enabled=False)
        assert r.get("success") is True, f"read-back failed: {r}"
        return _find_marker(r.get("messages"), "gloss=") or ""

    pre = _read_gloss()
    assert pre == seed_gloss, f"seed not readable: {pre!r}"

    # Raw write with NO `if modifyAllowed:` guard.
    unguarded = (
        "\n".join(lookup_lines) + "\n"
        f"project.Senses.SetGloss(s, {new_value!r}, ws_handle)\n"
        "report.Info('wrote gloss')\n"
    )
    rejected = _run(unguarded, write_enabled=True, confirmed=True, backup_before_write=False)
    print(f"[E2E-P-A3] rejected response: {json.dumps(rejected)[:1500]}")
    assert rejected.get("success") is not True, f"unguarded write was accepted: {rejected}"
    # Gate 4 (unprotected_writes) in execution.py; empirically this exact code.
    assert rejected.get("error_code") == "unprotected_writes", rejected

    # Separate close-and-reopen: value unchanged.
    post = _read_gloss()
    print(f"[E2E-P-A3] before={pre!r} after_rejected={post!r} attempted={new_value!r}")
    assert post, "read-back returned empty: seeded value lost"
    assert post != new_value, "rejected write reached the LCM"
    assert post == seed_gloss, f"LCM changed: {seed_gloss!r} -> {post!r}"

    # Control: same value through the guarded path must be visible.
    guarded = (
        "if modifyAllowed:\n"
        + "".join("    " + ln + "\n" for ln in lookup_lines)
        + f"    project.Senses.SetGloss(s, {new_value!r}, ws_handle)\n"
        "    report.Info('wrote gloss')\n"
    )
    ctl = _run(guarded, write_enabled=True, confirmed=True, backup_before_write=False)
    assert ctl.get("success") is True, f"control guarded write failed: {ctl}"
    control = _read_gloss()
    print(f"[E2E-P-A3] control_after_guarded_write={control!r}")
    assert control == new_value, f"read-back cannot see a real write: {control!r}"
