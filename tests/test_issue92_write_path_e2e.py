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

  1. Point FLEXTOOLSMCP_E2E_SCRATCH_PROJECT at a real, disposable FieldWorks
     project name (already open with FLEx closed, or opened in shared mode)
     that has at least one lexical entry with at least one sense.
  2. Run: pytest tests/test_issue92_write_path_e2e.py -m requires_flex -v

Never point it at a project other than Target, Sena 3 or a disposable sandbox.
"""

import asyncio
import json
import os
import re
import uuid

import pytest

from conftest import require_live_flexicon

pytestmark = pytest.mark.requires_flex

_SCRATCH_PROJECT_ENV = "FLEXTOOLSMCP_E2E_SCRATCH_PROJECT"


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


def _missing(reason):
    """Skip -- or, under `FLEXLIBS_REQUIRE_LIVE=1`, fail -- a live prerequisite."""
    if os.environ.get("FLEXLIBS_REQUIRE_LIVE") == "1":
        pytest.fail(f"live prerequisite missing (FLEXLIBS_REQUIRE_LIVE=1): {reason}")
    pytest.skip(reason)


def _scratch_project_name():
    name = os.environ.get(_SCRATCH_PROJECT_ENV)
    if not name:
        _missing(
            f"set {_SCRATCH_PROJECT_ENV} to a disposable FieldWorks project "
            "name (Target, Sena 3 or a sandbox) to run this live "
            "write-persistence check. Under FLEXLIBS_REQUIRE_LIVE=1 a missing "
            "project is a failure, not a skip."
        )
    return name


def test_setgloss_persists_across_close_and_reopen():
    """flextools_run_module: SetGloss -> CloseProject -> reopen -> persisted.

    This is the exact scenario CP1 fixed: a write (SetGloss) made under the
    real generated-script OpenProject/CloseProject cycle, verified by
    re-opening the project in a SEPARATE subprocess (a second
    flextools_run_module call) and reading the value back.
    """
    require_live_flexicon()
    project_name = _scratch_project_name()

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

    marker = f"cp1-e2e-{uuid.uuid4().hex[:8]}"

    write_code = (
        "if modifyAllowed:\n"
        "    entries = list(project.LexEntry.GetAll())\n"
        "    entry = entries[0]\n"
        "    senses = list(project.LexEntry.GetAllSenses(entry))\n"
        "    sense = senses[0]\n"
        "    ws_handle = project.GetDefaultAnalysisWSHandle()\n"
        "    report.Info('entry_hvo=' + str(entry.Hvo))\n"
        "    report.Info('sense_hvo=' + str(sense.Hvo))\n"
        f"    project.Senses.SetGloss(sense, {marker!r}, ws_handle)\n"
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

    entry_hvo = _find_marker(write_data.get("messages"), "entry_hvo=")
    sense_hvo = _find_marker(write_data.get("messages"), "sense_hvo=")
    assert entry_hvo is not None and sense_hvo is not None, (
        f"could not recover entry/sense hvo from write response: {write_data}"
    )

    read_code = (
        "entries = [e for e in project.LexEntry.GetAll() if str(e.Hvo) == "
        f"{entry_hvo!r}]\n"
        "assert entries, 'entry vanished across CloseProject/reopen'\n"
        "senses = [s for s in project.LexEntry.GetAllSenses(entries[0]) if str(s.Hvo) == "
        f"{sense_hvo!r}]\n"
        "assert senses, 'sense vanished across CloseProject/reopen'\n"
        "ws_handle = project.GetDefaultAnalysisWSHandle()\n"
        "gloss = project.Senses.GetGloss(senses[0], ws_handle)\n"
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


def test_applysyncableproperties_persists_across_close_and_reopen():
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
    require_live_flexicon()
    project_name = _scratch_project_name()

    from flextoolsmcp.server import APIIndex, kernel, project_discovery
    from flextoolsmcp.server.handlers import execution as execution_mod

    kernel.initialize_kernel()
    kernel.set_api_index(APIIndex.load(kernel.get_index_dir()))
    if kernel.get_operations_logger() is None:
        kernel.init_operations_logger()

    resolved, err = project_discovery.resolve_or_explain(project_name)
    assert err is None, f"could not resolve scratch project {project_name!r}: {err}"
    project_name = resolved or project_name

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
        "    entries = list(project.LexEntry.GetAll())\n"
        "    entry = entries[0]\n"
        "    sense = list(project.LexEntry.GetAllSenses(entry))[0]\n"
        "    props = project.Senses.GetSyncableProperties(sense)\n"
        + _ws_pick
        + "    report.Info('entry_hvo=' + str(entry.Hvo))\n"
        "    report.Info('sense_hvo=' + str(sense.Hvo))\n"
        "    report.Info('ws_id=' + str(ws_id))\n"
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

    entry_hvo = _find_marker(write_data.get("messages"), "entry_hvo=")
    sense_hvo = _find_marker(write_data.get("messages"), "sense_hvo=")
    ws_id = _find_marker(write_data.get("messages"), "ws_id=")
    assert entry_hvo and sense_hvo and ws_id, (
        f"could not recover entry/sense/ws markers from write response: {write_data}"
    )

    read_code = (
        "entries = [e for e in project.LexEntry.GetAll() if str(e.Hvo) == "
        f"{entry_hvo!r}]\n"
        "assert entries, 'entry vanished across CloseProject/reopen'\n"
        "senses = [s for s in project.LexEntry.GetAllSenses(entries[0]) if str(s.Hvo) == "
        f"{sense_hvo!r}]\n"
        "assert senses, 'sense vanished across CloseProject/reopen'\n"
        "props = project.Senses.GetSyncableProperties(senses[0])\n"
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


def test_validate_only_write_module_leaves_lcm_unchanged_across_reopen():
    """#474 / P-A2: validate_only on a WRITING module must not touch the LCM.

    Reads a sense's gloss (pre-state), runs ``handle_run_module`` with
    ``validate_only=True`` and ``write_enabled=True`` on a module that would
    ``SetGloss`` that sense, then re-reads the gloss in a fresh
    ``flextools_run_module`` call (a separate OpenProject/CloseProject cycle,
    i.e. a reopen) and asserts it is unchanged. Fails -- never skips -- under
    FLEXLIBS_REQUIRE_LIVE=1 when the scratch project is unavailable.
    """
    require_live_flexicon()
    project_name = _scratch_project_name()

    from flextoolsmcp.server import APIIndex, kernel, project_discovery
    from flextoolsmcp.server.handlers import execution as execution_mod

    kernel.initialize_kernel()
    kernel.set_api_index(APIIndex.load(kernel.get_index_dir()))
    if kernel.get_operations_logger() is None:
        kernel.init_operations_logger()

    resolved, err = project_discovery.resolve_or_explain(project_name)
    assert err is None, f"could not resolve scratch project {project_name!r}: {err}"
    project_name = resolved or project_name

    def _run(code, **extra):
        args = {
            "code": code,
            "project_name": project_name,
            "skip_api_check": True,
            "skip_module_check": True,
            "user_intent": "#474 e2e: validate_only must leave the LCM unchanged.",
        }
        args.update(extra)
        return _parse(asyncio.run(execution_mod.handle_run_module(args)))

    # 0. Seed a disposable TEST_ entry+sense (Target may hold no entries) so
    #    the project is left as found: the entry is deleted in `finally`.
    seed_gloss = f"TEST_474_pre_{uuid.uuid4().hex[:8]}"
    seed_code = (
        "if modifyAllowed:\n"
        "    ws_handle = project.GetDefaultAnalysisWSHandle()\n"
        f"    entry = project.LexEntry.Create({('TEST_474_' + seed_gloss)!r})\n"
        "    sense = list(project.LexEntry.GetAllSenses(entry))[0]\n"
        f"    project.Senses.SetGloss(sense, {seed_gloss!r}, ws_handle)\n"
        "    report.Info('entry_guid=' + str(entry.Guid))\n"
        "    report.Info('sense_guid=' + str(sense.Guid))\n"
        "else:\n"
        "    report.Error('modifyAllowed is False')\n"
    )
    seed = _run(
        seed_code, write_enabled=True, confirmed=True, backup_before_write=False
    )
    assert seed.get("success") is True, f"could not seed TEST_ entry: {seed}"
    entry_guid = _find_marker(seed.get("messages"), "entry_guid=")
    sense_guid = _find_marker(seed.get("messages"), "sense_guid=")
    assert entry_guid and sense_guid, f"could not recover seeded guids: {seed}"

    lookup_lines = [
        "e = [x for x in project.LexEntry.GetAll() if str(x.Guid) == "
        f"{entry_guid!r}]",
        "assert e, 'entry vanished'",
        "s = [x for x in project.LexEntry.GetAllSenses(e[0]) if str(x.Guid) == "
        f"{sense_guid!r}]",
        "assert s, 'sense vanished'",
        "ws_handle = project.GetDefaultAnalysisWSHandle()",
    ]
    read_code = "\n".join(
        lookup_lines + ["report.Info('gloss=' + project.Senses.GetGloss(s[0], ws_handle))"]
    ) + "\n"
    try:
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
            + f"    project.Senses.SetGloss(s[0], {marker!r}, ws_handle)\n"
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

        # 3+4. Reopen (fresh call) and re-query: must be unchanged.
        post = _run(read_code, write_enabled=False)
        assert post.get("success") is True, f"post-state read failed: {post}"
        post_gloss = _find_marker(post.get("messages"), "gloss=") or ""
        print(f"[E2E-474] pre_gloss={pre_gloss!r} post_gloss={post_gloss!r}")
        assert post_gloss == pre_gloss, (
            f"validate_only mutated the LCM: pre={pre_gloss!r} post={post_gloss!r}"
        )
        assert marker not in post_gloss
    finally:
        cleanup = _run(
            "if modifyAllowed:\n"
            "    for x in list(project.LexEntry.GetAll()):\n"
            f"        if str(x.Guid) == {entry_guid!r}:\n"
            "            project.LexEntry.Delete(x)\n"
            "            report.Info('deleted TEST_ entry')\n",
            write_enabled=True,
            confirmed=True,
            backup_before_write=False,
        )
        assert cleanup.get("success") is True, f"TEST_ cleanup failed: {cleanup}"
