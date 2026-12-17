#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The preflight gates, one evaluator each, in run_module's production order.

`GATES` is the canonical gate list: a gate is one evaluator at its place in
that tuple. The names are labels, not positions. The `Gate N` numbers in the
`# --- Gate N: name ---` comments are the historical gate ids that docs and
comments cite; they are NOT tuple positions. Adding a gate means adding one
evaluator at its place (no caller changes).

Each evaluator computes the verdict eagerly and renders its views lazily: the
validate_only check (`check()`) and, for a rejecting gate, run_module's
rejection (`render(op_id, session_summary)`). Nothing here writes: the session
is a read-only view, the index is a plain value, and detectors are pure. The
session writes the real run makes come back as `SessionUpdate` data on the
outcome; only `session_updates.apply_session_updates` applies them.

The write/read severity rule is written once, in `_rejects_on_write_only` and
(for the casting downgrade) `_casting_rejects`; evaluators do not restate it.
"""

import ast
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..kernel import discovery_gate_skip_note, should_skip_discovery_gates
from ..validators import (
    build_deprecated_member_rejection,
    build_partial_module_rejection,
    build_reflection_bypass_rejection,
    build_writeability_payload,
    certify_script_readonly,
    detect_atomic_property_iteration,
    detect_candidate_entities,
    detect_cud_operations,
    detect_deprecated_members,
    detect_getall_unsafe_idiom,
    detect_hvo_literal_args,
    detect_invalid_project_chains,
    detect_missing_operations_imports,
    detect_nested_unit_of_work,
    detect_partial_module_structure,
    detect_raw_addcustomfield_risk,
    detect_reflection_bypass,
    detect_top_level_main_invocation,
    detect_undefined_variables,
    detect_undiscovered_entities,
    detect_unknown_flexicon_imports,
    detect_unknown_operations_methods,
    detect_wrong_library_imports,
    get_unprotected_write_guidance,
)
from . import helpers
from .types import (
    GRANT_AUTO_DISCOVERED,
    GRANT_COVERED_BY_INLINE,
    OP_SIGNAL_SUCCESS,
    RECORD_INLINE_DISCOVERY,
    GateOutcome,
    PreflightEnv,
    PreflightRequest,
    Rejection,
    SessionUpdate,
)

Check = Dict[str, Any]


def _recipes_module():
    from .. import recipes
    return recipes


class _Ctx:
    """Per-run state shared by the evaluators. Private to one preflight call."""

    def __init__(self, request: PreflightRequest, env: PreflightEnv) -> None:
        self.request = request
        self.env = env
        self.code = request.code
        self.write_enabled = request.write_enabled
        self.api = env.api_index
        self.session = env.session
        self.host = env.host
        self.tree: Optional[ast.AST] = None
        # Computed by the unprotected_writes gate; feed the writeability payload.
        self.cud_info: Optional[Dict[str, Any]] = None
        self.cert: Optional[Dict[str, Any]] = None


def _rejects_on_write_only(found: bool, write_enabled: bool) -> bool:
    """THE write/read severity rule for gates that reject on write runs only.

    A finding rejects a write-enabled run; on a read-only run the same finding
    passes with an advisory. (The casting gate has its own downgrade below:
    an error-severity issue rejects either way.)
    """
    return found and write_enabled


def _casting_rejects(has_issues: bool, has_error_severity: bool, write_enabled: bool) -> bool:
    """Issue #40 B-1 / #49 B-5: casting rejects a write run on any issue, and a
    read-only run only on an error-severity issue."""
    return has_issues and (write_enabled or has_error_severity)


def _finding_lines(findings: List[Dict[str, Any]]) -> List[str]:
    # run_module lists every finding, one "  line N: detail" entry each.
    return [f"  line {f['line']}: {f['detail']}" for f in findings]


def _plain_pass(name: str, **kw: Any) -> GateOutcome:
    return GateOutcome(name, True, lambda: {"gate": name, "passed": True}, **kw)


def _plain_fail(name: str, issues: Any, **kw: Any) -> GateOutcome:
    return GateOutcome(
        name, False, lambda: {"gate": name, "passed": False, "issues": issues}, **kw)


#: The order run_module lists the success-path warnings in. It is NOT the gate
#: order (getall runs last; acf runs before hvo). Each name is a gate whose
#: outcome may carry `data["warning_lines"]`.
RM_WARNING_ORDER: Tuple[str, ...] = (
    "getall_unsafe_idiom",
    "hvo_literal_write_risk",
    "raw_addcustomfield_write_risk",
    "reflection_bypass",
    "partial_module_structure",
    "top_level_main_invocation",
    "casting",
)


# --- Gate 1: syntax ---
def _gate_syntax(ctx: _Ctx) -> List[GateOutcome]:
    try:
        ctx.tree = ast.parse(ctx.code)
    except SyntaxError as e:
        lineno, msg = e.lineno, e.msg

        def reject(op_id: str, session_summary: Any) -> Rejection:
            return Rejection(
                "syntax_error",
                f"Invalid Python syntax at line {lineno}: {msg}",
                {
                    "line_number": lineno,
                    "guidance": "Check your Python code for syntax errors (missing colons, unmatched parentheses, etc.)",
                    "op_id": op_id,
                },
                log_detail=f"line {lineno}: {msg}",
            )
        return [_plain_fail("syntax", [{"line": lineno, "message": msg}], reject=reject)]
    return [_plain_pass("syntax")]


# --- Gate 2: server_state ---
def _gate_server_state(ctx: _Ctx) -> List[GateOutcome]:
    health = ctx.host.server_health()
    if health["is_healthy"]:
        return [_plain_pass("server_state")]
    errors = [msg for sev, msg in health["issues"] if sev == "error"]

    def reject(op_id: str, session_summary: Any) -> Rejection:
        details = [f"[{sev.upper()}] {msg}" for sev, msg in health["issues"] if sev == "error"]
        return Rejection(
            "server_state_error",
            "Server initialization incomplete. Cannot execute code:\n" + "\n".join(details),
            {
                "server_state": health,
                "hint": "The server may not have started correctly. Check the server logs and try restarting.",
                "op_id": op_id,
            },
            log_detail="Server initialization incomplete:\n" + "\n".join(details),
        )
    return [_plain_fail("server_state", errors, reject=reject)]


# --- Gate 3: partial_module_structure ---
def _gate_partial_module_structure(ctx: _Ctx) -> List[GateOutcome]:
    name = "partial_module_structure"
    if ctx.request.skip_module_check:
        return [GateOutcome(name, True, lambda: {
            "gate": name, "passed": True, "note": "skipped (skip_module_check=True)"})]
    partial_check = detect_partial_module_structure(ctx.code, ctx.tree)
    if partial_check["is_partial_module"]:
        built: Dict[str, Any] = {}

        def _rejection() -> Dict[str, Any]:
            # Same builder as the live gate (issue #303): combined with the
            # unprotected-writes requirement when both apply.
            if not built:
                built.update(build_partial_module_rejection(
                    partial_check, certify_script_readonly(ctx.code, ctx.api, ctx.tree),
                    ctx.code, ctx.tree,
                ))
            return built

        def render() -> Check:
            rejection = _rejection()
            entry: Check = {
                "gate": name,
                "passed": False,
                "issues": [rejection["message"]],
                "missing_elements": partial_check.get("missing_elements"),
                "suggested_scaffold": partial_check["suggested_scaffold"],
                "also_unprotected_writes": rejection["also_unprotected_writes"],
                "mutations_found": rejection["mutations_found"],
                "next_steps": rejection["next_steps"],
            }
            entry.update(helpers.partial_module_auto_fix_fields(rejection))
            return entry

        def reject(op_id: str, session_summary: Any) -> Rejection:
            rejection = _rejection()
            extras: Dict[str, Any] = {
                "missing_elements": partial_check["missing_elements"],
                "has_main": partial_check["has_main"],
                "has_docs_dict": partial_check["has_docs_dict"],
                "has_flextools_binding": partial_check["has_flextools_binding"],
                "suggested_scaffold": partial_check["suggested_scaffold"],
                "also_unprotected_writes": rejection["also_unprotected_writes"],
                "mutations_found": rejection["mutations_found"],
                "next_steps": rejection["next_steps"],
                "op_id": op_id,
            }
            extras.update(helpers.partial_module_auto_fix_fields(rejection))
            return Rejection(
                "partial_module_structure", rejection["message"], extras,
                log_detail=(
                    f"missing_elements={partial_check.get('missing_elements')} "
                    f"also_unprotected_writes={rejection['also_unprotected_writes']}"),
            )
        return [GateOutcome(name, False, render, reject=reject)]
    if partial_check["is_main_wrapped_snippet"]:
        # Issue #303: runs as a snippet; the live gate warns, not rejects.
        return [GateOutcome(name, True, lambda: {
            "gate": name,
            "passed": True,
            "advisory": partial_check["advisory"],
            "suggested_scaffold": partial_check["suggested_scaffold"],
        }, data={"warning_lines": ["[module scaffold] " + partial_check["advisory"]]})]
    return [_plain_pass(name)]


# --- Gate 3a: top_level_main_invocation (issue #279) ---
def _gate_top_level_main_invocation(ctx: _Ctx) -> List[GateOutcome]:
    name = "top_level_main_invocation"
    check = detect_top_level_main_invocation(ctx.code, ctx.tree)
    found = check["has_top_level_main_call"]
    rejects = _rejects_on_write_only(found, ctx.write_enabled)

    def render() -> Check:
        if rejects:
            return {"gate": name, "passed": False,
                    "issues": [check["message"]], "call_lines": check["call_lines"]}
        if found:
            return {"gate": name, "passed": True,
                    "advisory": check["message"], "call_lines": check["call_lines"]}
        return {"gate": name, "passed": True}

    def reject(op_id: str, session_summary: Any) -> Rejection:
        return Rejection(
            "top_level_main_invocation", check["message"],
            {
                "call_lines": check["call_lines"],
                "next_steps": [
                    "1. Remove the module-level Main(project, report, modifyAllowed) call",
                    "2. Keep only the def Main(...) definition -- flextools_run_module invokes it",
                    "3. Re-run flextools_run_module()",
                ],
                "op_id": op_id,
            },
            log_detail=f"call_lines={check['call_lines']}",
        )
    data: Dict[str, Any] = (
        {"warning_lines": ["[double Main execution] " + check["message"]]}
        if found and not rejects else {}
    )
    return [GateOutcome(name, not rejects, render, reject=reject, data=data)]


# --- Gate 3a2: unknown_import (issue #305) ---
def _gate_unknown_import(ctx: _Ctx) -> List[GateOutcome]:
    name = "unknown_import"
    check = detect_unknown_flexicon_imports(ctx.tree, ctx.api)
    if check["has_unknown"]:
        def reject(op_id: str, session_summary: Any) -> Rejection:
            issues = check["issues"]
            steps = [f"Line {i['lineno']}: {i['suggestion']}" for i in issues]
            steps.append(
                "Re-run flextools_run_module() with the corrected import(s); "
                "flextools_search_by_capability(query='...') finds the right class."
            )
            message = (
                f"{len(issues)} flexicon import(s) would fail with ImportError: "
                + "; ".join(i["statement"] for i in issues[:5])
                + ". " + check["suggestion"]
            )
            return Rejection(
                "unknown_import", message,
                {"issues": issues, "did_you_mean": check["did_you_mean"],
                 "next_steps": steps, "op_id": op_id},
                log_detail=f"imports={[i['statement'] for i in issues[:5]]}",
            )
        return [GateOutcome(name, False, lambda: {
            "gate": name, "passed": False,
            "issues": check["issues"], "did_you_mean": check["did_you_mean"]}, reject=reject)]
    return [_plain_pass(name)]


# --- Gate 3b: deprecated_member (curated_deprecations.py) ---
def _gate_deprecated_member(ctx: _Ctx) -> List[GateOutcome]:
    name = "deprecated_member"
    check = detect_deprecated_members(ctx.code, ctx.tree)
    if check["has_deprecated"]:
        def render() -> Check:
            rejection = build_deprecated_member_rejection(check)
            return {"gate": name, "passed": False, "issues": check["findings"],
                    "message": rejection["message"], "next_steps": rejection["next_steps"]}

        def reject(op_id: str, session_summary: Any) -> Rejection:
            rejection = build_deprecated_member_rejection(check)
            return Rejection(
                "deprecated_member", rejection["message"],
                {
                    "findings": check["findings"],
                    "deprecations": list(check["deprecations"].values()),
                    "replacement_example": rejection["replacement_example"],
                    "next_steps": rejection["next_steps"],
                    "op_id": op_id,
                },
                log_detail=f"findings={[f.get('expr') for f in check['findings'][:5]]}",
            )
        return [GateOutcome(name, False, render, reject=reject)]
    return [_plain_pass(name)]


# --- Gate 3b2: atomic_property_iteration (issue #313) ---
def _gate_atomic_property_iteration(ctx: _Ctx) -> List[GateOutcome]:
    name = "atomic_property_iteration"
    check = detect_atomic_property_iteration(ctx.code, ctx.tree)
    if check["has_atomic_iteration"]:
        def reject(op_id: str, session_summary: Any) -> Rejection:
            return Rejection(
                "atomic_property_iteration", check["message"],
                {"findings": check["findings"], "next_steps": check["next_steps"],
                 "op_id": op_id},
                log_detail=f"findings={[f.get('expr') for f in check['findings'][:5]]}",
            )
        return [GateOutcome(name, False, lambda: {
            "gate": name, "passed": False, "issues": check["findings"],
            "message": check["message"], "next_steps": check["next_steps"]}, reject=reject)]
    return [_plain_pass(name)]


# --- Gate 3c: reflection_bypass (issue #277) ---
def _gate_reflection_bypass(ctx: _Ctx) -> List[GateOutcome]:
    name = "reflection_bypass"
    check = detect_reflection_bypass(ctx.code, ctx.tree)
    found = check["has_reflection_bypass"]
    rejects = _rejects_on_write_only(found, ctx.write_enabled)

    def render() -> Check:
        if rejects:
            rejection = build_reflection_bypass_rejection(check)
            return {"gate": name, "passed": False, "issues": check["findings"],
                    "message": rejection["message"], "next_steps": rejection["next_steps"]}
        if found:
            return {
                "gate": name,
                "passed": True,
                "advisory": (
                    "reflection present, but the live gate refuses reflection "
                    "only on write runs -- a read-only run_module would proceed "
                    "without rejecting"
                ),
                "findings": check["findings"],
            }
        return {"gate": name, "passed": True}

    def reject(op_id: str, session_summary: Any) -> Rejection:
        rejection = build_reflection_bypass_rejection(check)
        return Rejection(
            "reflection_bypass_detected", rejection["message"],
            {
                "findings": check["findings"],
                "reflection_bypass_count": check["reflection_bypass_count"],
                "next_steps": rejection["next_steps"],
                "op_id": op_id,
            },
            log_detail=f"count={check.get('reflection_bypass_count')}",
        )
    # The count is recorded for run_module whenever the gate ran (issue #277).
    data: Dict[str, Any] = {
        "reflection_bypass_count": int(check.get("reflection_bypass_count") or 0)}
    if found and not rejects:
        count = check.get("reflection_bypass_count", 0)
        lines = [
            f"[reflection bypass] {count} reflection access pattern(s) detected "
            "(operator.methodcaller, importlib LCModel import, or "
            "getattr/setattr on PascalCase LCM members). READ-ONLY runs proceed "
            "but write_enabled=True will refuse (issue #277)."
        ]
        for finding in check["findings"][:10]:
            lines.append(
                f"  line {finding['line']}: {finding.get('detail', finding.get('expr', ''))}")
        data["warning_lines"] = lines
    return [GateOutcome(name, not rejects, render, reject=reject, data=data)]


# --- Gate 13: nested_unit_of_work ---
def _gate_nested_unit_of_work(ctx: _Ctx) -> List[GateOutcome]:
    # Write-only, hard reject: a read-only run opens no UnitOfWork, so nothing
    # can nest.
    name = "nested_unit_of_work"
    check = (
        detect_nested_unit_of_work(ctx.code, ctx.tree)
        if ctx.write_enabled else {"has_nested_uow_risk": False}
    )
    if check["has_nested_uow_risk"]:
        constructs = check["constructs"]

        def reject(op_id: str, session_summary: Any) -> Rejection:
            if ctx.host.per_operation_uow():
                message = (
                    "Code opens its own raw liblcm UnitOfWork. flexicon already "
                    "wraps each mutation in its own named unit of work; a raw "
                    "helper call executing while one of those is open nests "
                    "inside it and will discard that operation's writes before "
                    "the error is raised."
                )
                # Issue #310: on these builds the runner opens NO session
                # task, so a raw LCM write outside a flexicon op has no unit
                # of work at all. Name the legal raw path instead of "just
                # write directly" (which raises no_unit_of_work at runtime).
                steps = [
                    "1. Replace the UndoableUnitOfWorkHelper/NonUndoableUnitOfWorkHelper "
                    "wrapper (or the raw BeginUndoTask/BeginNonUndoableTask call) with "
                    f"`{helpers.RAW_UOW_PATH}` -- the supported raw-LCM path. It opens a unit "
                    "of work when none is open and joins the enclosing one otherwise, "
                    "so it never nests.",
                    "2. Better: use the Flexicon operations wrappers (project.POS.*, "
                    "project.LexEntry.*, project.Senses.*); each opens its own unit "
                    "of work and needs no wrapper.",
                    "3. Keep the writes under `if modifyAllowed:`. Do not drop the "
                    "wrapper and write raw LCM bare: the runner opens no session "
                    "task on this build, so that raises no_unit_of_work. "
                    "project.Transaction() opens no unit of work here either.",
                    "4. Re-run flextools_run_module()",
                ]
            else:
                message = (
                    "Code opens its own raw liblcm UnitOfWork, which nests inside "
                    "the runner's already-open non-undoable task and will discard "
                    "this run's writes."
                )
                steps = [
                    "1. Drop the UndoableUnitOfWorkHelper/NonUndoableUnitOfWorkHelper "
                    "wrapper (or the raw BeginUndoTask/BeginNonUndoableTask call) -- "
                    "the runner's session-long task is already open around the "
                    "whole run on this flexicon build.",
                    "2. Just perform the mutation directly (guarded by "
                    "`if modifyAllowed:` as usual); that session task captures it.",
                    "3. project.UndoableOperation() is unavailable in this mode "
                    "(it needs undoable=True); Flexicon operations wrappers "
                    "(project.POS.*, project.LexEntry.*) work as usual.",
                    "4. Re-run flextools_run_module()",
                ]
            return Rejection(
                "nested_unit_of_work", message,
                {"constructs": constructs, "next_steps": steps, "op_id": op_id},
                log_detail=f"constructs={[c.get('construct') for c in constructs[:5]]}",
            )
        return [_plain_fail(name, check.get("constructs") or [], reject=reject)]
    return [_plain_pass(name)]


# --- Gate 4: unprotected_writes (also feeds the writeability payload) ---
def _gate_unprotected_writes(ctx: _Ctx) -> List[GateOutcome]:
    name = "unprotected_writes"
    ctx.cud_info = detect_cud_operations(ctx.code)
    cert = ctx.cert = certify_script_readonly(ctx.code, ctx.api, ctx.tree)
    if not cert["is_certified_readonly"]:
        def render() -> Check:
            guidance = get_unprotected_write_guidance(cert, ctx.code, ctx.tree)
            issues = guidance.get("mutations_found", [])
            if not issues and guidance.get("error_code") == "validator_internal_inconsistency":
                issues = [guidance["message"]]
            return {"gate": name, "passed": False,
                    "issues": issues, "guidance": guidance}

        def reject(op_id: str, session_summary: Any) -> Rejection:
            guidance = get_unprotected_write_guidance(cert, ctx.code, ctx.tree)
            mutating = [m for m in cert.get("mutating_calls", []) if m.get("is_mutating")]
            # Issue #95: the structured TOOL-CONTRACT rejection.
            extras: Dict[str, Any] = {
                "mutations_found": guidance.get("mutations_found"),
                "why": guidance.get("why"),
                "fix_pattern": guidance.get("fix_pattern"),
                "bare_snippet_fix": guidance.get("bare_snippet_fix"),
            }
            if guidance.get("main_wrapper_note"):
                extras["main_wrapper_note"] = guidance["main_wrapper_note"]
            extras["templates_to_review"] = guidance.get("templates_to_review")
            extras["next_steps"] = guidance.get("next_steps")
            extras["mutating_calls"] = mutating[:20]
            extras["op_id"] = op_id
            reject_code = guidance.get("error_code", "unprotected_writes")
            mutation_labels = [
                m.get("label")
                for m in cert.get("unprotected_mutations") or []
            ][:5]
            return Rejection(
                reject_code, guidance["message"], extras,
                log_detail=f"mutations={mutation_labels}",
                writeability=(cert, mutating),
            )
        return [GateOutcome(name, False, render, reject=reject)]
    return [_plain_pass(name)]


# --- raw_addcustomfield_write_risk / hvo_literal_write_risk -------------------------

_ACF_HEAD = (
    "[raw AddCustomField] Raw IFwMetaDataCacheManaged.AddCustomField "
    "bypasses flexicon schema guards (issue #70). WRITE-enabled runs "
    "with this pattern are rejected at preflight."
)

# Issue #103: reaching a read-only success with this risk set is a
# non-blocking advisory (a write-enabled run hard-blocks above).
_HVO_HEAD = (
    "[hvo stability] An integer literal is being passed to an "
    "hvo-accepting parameter. hvos are session-scoped -- liblcm "
    "renumbers them on every cache load, so a literal copied from a "
    "prior call's output may now resolve to a DIFFERENT object. "
    "Carry the GUID instead and re-resolve with "
    "project.Object(guid_str)."
)


def _write_risk_outcome(
    ctx: _Ctx,
    name: str,
    found: bool,
    findings: List[Dict[str, Any]],
    head: str,
    reject_builder: Callable[[str, List[Dict[str, Any]]], Rejection],
) -> List[GateOutcome]:
    if not found:
        return [_plain_pass(name)]
    rejects = _rejects_on_write_only(found, ctx.write_enabled)
    # One paragraph: run_module's head text, then one "  line N: detail" per
    # finding. The read-only validate_only note is the same paragraph.
    lines = [head] + _finding_lines(findings)

    def render() -> Check:
        entry: Check = {"gate": name, "passed": not rejects}
        if rejects:
            entry["issues"] = findings
        else:
            entry["note"] = "\n".join(lines)
        return entry
    return [GateOutcome(
        name, not rejects, render,
        reject=(lambda op_id, summary: reject_builder(op_id, findings)) if rejects else None,
        data={} if rejects else {"warning_lines": lines},
    )]


# --- Gate 15: raw_addcustomfield_write_risk ---
def _gate_raw_addcustomfield_write_risk(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_raw_addcustomfield_risk(ctx.code, ctx.tree)

    def reject(op_id: str, findings: List[Dict[str, Any]]) -> Rejection:
        return Rejection(
            "raw_addcustomfield_write_risk",
            "Raw IFwMetaDataCacheManaged.AddCustomField bypasses flexicon's "
            "schema guards. Fields created this way may never persist correctly "
            "and can corrupt the project on the next FLEx UI open; the "
            "fieldWs=0 + IUndoStackManager.Save() pattern can hang until the "
            "run_module timeout (issue #70).",
            {
                "findings": findings,
                "next_steps": [
                    "1. Create the custom field in FLEx (Tools > Configure > "
                    "Custom Fields) before running population scripts.",
                    "2. Or use project.CustomFields.CreateField(...) when your "
                    "runner transaction mode allows schema mutations.",
                    "3. Do not call raw AddCustomField on IFwMetaDataCacheManaged "
                    "or usm.Save() to flush schema experiments.",
                    "4. Re-run flextools_run_module() with the supported path.",
                ],
                "op_id": op_id,
            },
            log_detail=f"findings={[f.get('detail') for f in findings[:5]]}",
        )
    return _write_risk_outcome(
        ctx, "raw_addcustomfield_write_risk",
        check["has_raw_addcustomfield_risk"], check.get("findings") or [],
        _ACF_HEAD, reject,
    )


# --- Gate 14: hvo_literal_write_risk ---
def _gate_hvo_literal_write_risk(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_hvo_literal_args(ctx.code, ctx.tree, ctx.api)

    def reject(op_id: str, findings: List[Dict[str, Any]]) -> Rejection:
        return Rejection(
            "hvo_literal_write_risk",
            "An integer literal is being passed to an hvo-accepting "
            "parameter in a WRITE-enabled run. hvos are session-scoped "
            "handles -- liblcm renumbers them on every cache load, so a "
            "literal copied from a prior call's output (or typed from "
            "the FLEx UI) may now resolve to a different, real object. "
            "A write against it would silently target the wrong entry.",
            {
                "findings": findings,
                "next_steps": [
                    "1. Replace the integer literal with the GUID string "
                    "captured for that object (e.g. from a prior GetGuid() "
                    "call or report output).",
                    "2. Re-resolve the live object THIS run via "
                    "project.Object(guid_str) -- accepts str/System.Guid, "
                    "not just int/hvo (see FLExProject.Object).",
                    "3. Pass the re-resolved object (or its CURRENT .Hvo, "
                    "read this same run) to the *_or_hvo parameter instead "
                    "of the literal.",
                    "4. Re-run flextools_run_module()",
                ],
                "op_id": op_id,
            },
            log_detail=f"findings={[f.get('detail') for f in findings[:5]]}",
        )
    return _write_risk_outcome(
        ctx, "hvo_literal_write_risk",
        check["has_hvo_literal_risk"], check.get("findings") or [],
        _HVO_HEAD, reject,
    )


# --- casting ----------------------------------------------------------------------------

def _casting_reject(check: Dict[str, Any]) -> Callable[[str, Any], Rejection]:
    shared_issues = check["casting_issues"]

    def reject(op_id: str, session_summary: Any) -> Rejection:
        # Reject payloads enrich each issue; copy so GateOutcome.check() and
        # outcome.data stay independent of render() order (#497 / cycle-22 P2-3).
        issues = [dict(ci) for ci in shared_issues]
        # Issue #21: each issue carries an inline rewrite + imports_needed so
        # the LLM doesn't need to call flextools_resolve_property to recover.
        # Issue #22: retarget the hint at the inlined rewrite, not the tool.
        first_rewrite = next((i for i in issues if i.get("rewrite")), None)
        if first_rewrite is not None:
            how_to_fix = [
                f"1. Apply the inlined rewrite at line {first_rewrite['line']}: "
                f"`{first_rewrite['rewrite']}`",
                "2. Add the imports listed in casting_issues[*].imports_needed",
                "3. Re-run your code",
            ]
            hint_msg = (
                "Each entry in casting_issues carries `rewrite` (the cast-wrapped "
                "or ClassName-guarded expression) and `imports_needed` (the "
                "SIL.LCModel imports to add). "
                "Apply them line-by-line and re-run."
            )
        else:
            # Fall back to the old guidance when the AST-rewrite path didn't
            # produce anything (e.g. chained receivers).
            how_to_fix = [
                "1. Call flextools_resolve_property(property_name='{}', context_entity='{}') to get the exact casting solution".format(
                    issues[0]["property"],
                    issues[0].get("context_entity", "ICmObject"),
                ),
                "2. Apply the suggested cast from the tool response",
                "3. Re-run your code",
            ]
            hint_msg = (
                "No automatic rewrite was emitted (likely because the property "
                "is accessed via a chained or call-rooted receiver). Use "
                "flextools_resolve_property to resolve manually."
            )
        # Issue #54: enrich each casting issue with the #54-spec detail keys.
        for ci in issues:
            if "correct_cast_expression" not in ci:
                ci["correct_cast_expression"] = ci.get("rewrite")
            if "base_type" not in ci:
                missing = ci.get("missing_on")
                ci["base_type"] = missing[0] if isinstance(missing, list) and missing else None
            if "concrete_type" not in ci:
                ci["concrete_type"] = ci.get("cast_interface")
        notes = [("info", f"Preflight casting: issues={len(issues)} (rejected)")]
        for issue in issues[:10]:
            notes.append(("debug", _casting_debug_line("casting", issue)))
        return Rejection(
            "casting_issues_detected",
            f"Found {len(issues)} polymorphic property access issue(s) that require casting.",
            {
                "severity": check["severity"],
                "casting_issues": issues,  # canonical key matching validator output
                "issues": issues,           # back-compat alias
                "general_guidance": {
                    "why": "In C# (LibLCM), base interface types like ICmObject don't expose all properties. You must cast to concrete types (ILexEntry, IMultiString, etc.) to access them.",
                    "applies_to": "All 3 API flavors (flexlibs_stable, flexicon, liblcm) - this is a C# type system issue, not wrapper-specific",
                    "how_to_fix": how_to_fix,
                },
                "hint": hint_msg,
                "next_steps": hint_msg,
                "op_id": op_id,
            },
            log_detail=f"{len(issues)} polymorphic property access issue(s) require casting.",
            log_notes=tuple(notes),
            casting_issues=issues,
        )
    return reject


def _casting_debug_line(tag: str, issue: Dict[str, Any]) -> str:
    return (
        f"  {tag}: line={issue.get('line')} property={issue.get('property')} "
        f"pattern={issue.get('pattern', '')[:80]!r}"
    )


# --- Gate 5: casting ---
def _gate_casting(ctx: _Ctx) -> List[GateOutcome]:
    # Issue #39/#40 P1-2: the SAME shared pipeline run_module uses, not just
    # the same predicate.
    name = "casting"
    casting_index = getattr(ctx.api, "casting_index", None) if ctx.api else None
    check = helpers.compute_casting_decision(ctx.code, casting_index, ctx.tree, ctx.api)
    if not check["has_casting_issues"]:
        return [_plain_pass(name)]
    rejects = _casting_rejects(True, check["has_error_severity"], ctx.write_enabled)
    issues = check["casting_issues"]

    def render() -> Check:
        entry: Check = {
            "gate": name,
            "passed": not rejects,
            "issues": issues,
            "severity": check.get("severity"),
        }
        if not rejects:
            entry["note"] = (
                "read-only run; only warning-tier casting issues -- "
                "run_module would proceed without rejecting (issue #40 B-1)"
            )
        return entry

    # `casting_issues` is what pre-flight found, rejected or not; run_module
    # logs it on the success path too.
    data: Dict[str, Any] = {"casting_issues": issues, "severity": check.get("severity")}
    if rejects:
        return [GateOutcome(name, False, render, reject=_casting_reject(check), data=data)]
    # Issue #40 B-1: a read-only run with only warning-tier issues proceeds, and
    # the issues surface as a non-blocking advisory.
    data["warn_log"] = (
        ("info", f"Preflight casting: issues={len(issues)} severity=warning "
                 "(read-only run) -- proceeding without rejecting (issue #40 B-1)."),
    ) + tuple(("debug", _casting_debug_line("casting[warn]", i)) for i in issues[:10])
    lines = [
        f"[casting] {len(issues)} polymorphic property "
        "access issue(s) were detected but did NOT block this READ-ONLY "
        "run (index-derived guess, not a known casting pattern or "
        "attribute typo). A wrong guess raises a TypeError at runtime -- "
        "it cannot corrupt data. Set write_enabled=True and these WILL "
        "be rejected."
    ]
    for issue in issues[:10]:
        lines.append(
            f"  line {issue.get('line')}: {issue.get('property')} -- "
            f"{issue.get('fix', '')}"
        )
    data["warning_lines"] = lines
    # Issue #28: a run that proceeds is a genuine success; record the signal so
    # the retry-loop detector resets.
    return [GateOutcome(
        name, True, render, data=data, updates=(SessionUpdate(OP_SIGNAL_SUCCESS),))]


# --- api_discovery_required / undiscovered_entity -------------------------------------------

def _discovery_skipped(ctx: _Ctx) -> bool:
    return should_skip_discovery_gates(
        skip_api_check=ctx.request.skip_api_check,
        provenance_existing=ctx.request.provenance_existing,
        stateless=ctx.host.stateless_mode(),
    )


def _discovery_skip_outcome(ctx: _Ctx, name: str) -> GateOutcome:
    note = discovery_gate_skip_note(
        skip_api_check=ctx.request.skip_api_check,
        provenance_existing=ctx.request.provenance_existing,
        stateless=ctx.host.stateless_mode(),
    )
    return GateOutcome(name, True, lambda: {"gate": name, "passed": True, "note": note})


# --- Gate 6: api_discovery_required ---
def _gate_api_discovery_required(ctx: _Ctx) -> List[GateOutcome]:
    name = "api_discovery_required"
    if _discovery_skipped(ctx):
        return [_discovery_skip_outcome(ctx, name)]
    no_prior_discovery = len(ctx.session.get_discovered_apis()) == 0
    if no_prior_discovery and ctx.write_enabled:
        assessment = ctx.request.provenance_assessment
        # Issue #29: the top entities spotted in the submitted code. Their
        # docs are inlined into the rejection and (issue #340) recorded as
        # discovery, so the resubmit it asks for passes. Docs are built
        # lazily, by the session writer and by render().
        candidates = detect_candidate_entities(ctx.tree, ctx.api, limit=3)

        def render() -> Check:
            copy = helpers.api_discovery_required_copy(
                ctx.session, has_inline_discovery=False)
            entry: Check = {"gate": name, "passed": False, "issues": [copy["log_summary"]]}
            if assessment is not None:
                # S-P1-3 revocation diagnostic: name the match and its delta.
                entry["existing_source_revocation"] = assessment
                entry["issues"].append(
                    _recipes_module().existing_source_revocation_summary(assessment))
            return entry

        def reject(op_id: str, session_summary: Any) -> Rejection:
            inline = helpers.inline_discovery_docs(candidates, ctx.api) if candidates else {}
            copy = helpers.api_discovery_required_copy(
                ctx.session,
                has_inline_discovery=bool(inline),
                inlined_entities=list(inline),
            )
            extras: Dict[str, Any] = {
                "hint": copy["hint"],
                "session": session_summary,
                "op_id": op_id,
                "detected_candidates": candidates,
                "auto_discovered_pending_validation": copy[
                    "auto_discovered_pending_validation"],
            }
            if inline:
                extras["_inline_discovery"] = inline
            if assessment is not None:
                extras["existing_source_revocation"] = assessment
            return Rejection(
                "api_discovery_required", copy["message"], extras,
                log_detail=copy["log_summary"],
            )
        updates = (
            (SessionUpdate(RECORD_INLINE_DISCOVERY, tuple(candidates), limit=3),)
            if candidates else ()
        )
        return [GateOutcome(name, False, render, reject=reject, updates=updates)]
    return [_plain_pass(name)]


# --- Gate 7: undiscovered_entity ---
def _gate_undiscovered_entity(ctx: _Ctx) -> List[GateOutcome]:
    name = "undiscovered_entity"
    if _discovery_skipped(ctx):
        return [_discovery_skip_outcome(ctx, name)]
    check = detect_undiscovered_entities(ctx.tree, ctx.session, ctx.api)
    if not check["has_undiscovered"]:
        return [_plain_pass(name)]
    undiscovered = check.get("undiscovered") or []
    if ctx.write_enabled:
        def reject_write(op_id: str, session_summary: Any) -> Rejection:
            # Issue #20: inline get_object_api docs when the undiscovered
            # entity is explicitly imported from flexicon.
            extras: Dict[str, Any] = {
                "undiscovered": undiscovered,
                "imported_undiscovered": check.get("imported_undiscovered", []),
                "hint": "Call flextools_get_object_api for each listed entity, then re-run.",
                "session": session_summary,
                "op_id": op_id,
            }
            inline = helpers.inline_discovery_docs(
                check.get("imported_undiscovered") or [], ctx.api)
            if inline:
                extras["_inline_discovery"] = inline
            return Rejection(
                "undiscovered_entity", check["suggestion"], extras,
                log_detail=f"undiscovered={undiscovered}",
            )
        return [_plain_fail(name, undiscovered, reject=reject_write)]
    # READ-ONLY: predict the real run's outcome (#47, #80) via the shared pure
    # helper -- no discovery recorded here, no inline docs.
    would_grant, would_remain = helpers.plan_read_only_auto_discovery(
        undiscovered, ctx.session, ctx.api)
    grants = (
        (SessionUpdate(GRANT_AUTO_DISCOVERED, tuple(would_grant)),) if would_grant else ()
    )
    if would_remain:
        imported = tuple(check.get("imported_undiscovered") or [])

        def reject_redirect(op_id: str, session_summary: Any) -> Rejection:
            # Issue #80: a GENTLE REDIRECT, not an error. run_module's own
            # redirect builder adds the inline docs and capability hits.
            return Rejection(
                "undiscovered_entity", "", kind="redirect",
                redirect={"reason": "undiscovered_entity",
                          "undiscovered": list(would_remain),
                          "imported_undiscovered": list(imported)},
            )
        updates = grants + (
            SessionUpdate(GRANT_COVERED_BY_INLINE, tuple(would_remain), imported),)
        return [GateOutcome(name, False, lambda: {
            "gate": name,
            "passed": False,
            "issues": would_remain,
            "note": (
                "read-only run; the real run would redirect to discovery "
                f"for {', '.join(would_remain)} rather than run your code "
                "(issue #80)"
            ),
        }, reject=reject_redirect, updates=updates)]

    def render() -> Check:
        entry: Check = {"gate": name, "passed": True}
        if would_grant:
            entry["note"] = (
                "read-only run; the real run would auto-discover "
                f"{', '.join(would_grant)} and run (issue #47) -- "
                "validate-only records nothing"
            )
        return entry
    return [GateOutcome(
        name, True, render, data={"auto_discovered": list(would_grant)}, updates=grants)]


# --- the plain list-of-issues gates ---------------------------------------------------------

# --- Gate 8: undefined_variables ---
def _gate_undefined_variables(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_undefined_variables(ctx.code, ctx.tree)
    if check["has_undefined"]:
        def reject(op_id: str, session_summary: Any) -> Rejection:
            return Rejection(
                "undefined_variables", check["suggestion"],
                {
                    "undefined_vars": check["undefined_vars"],
                    "guidance": "All variables must be either: (1) imported from a module, (2) defined in your code, or (3) provided by FlexTools (project, report, modifyAllowed). Do not use internal MCP variable names.",
                    "op_id": op_id,
                },
                log_detail=f"undefined_vars={check.get('undefined_vars')}",
            )
        return [_plain_fail("undefined_variables", check.get("undefined_vars") or [], reject=reject)]
    return [_plain_pass("undefined_variables")]


# --- Gate 9: missing_imports ---
def _gate_missing_imports(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_missing_operations_imports(ctx.code, ctx.request.api_mode)
    if check["has_missing"]:
        api_mode = ctx.request.api_mode

        def reject(op_id: str, session_summary: Any) -> Rejection:
            return Rejection(
                "missing_imports", check["suggestion"],
                {
                    "missing_imports": check["missing_imports"],
                    "api_mode": api_mode,
                    "guidance": "Add the import statement shown above to the top of your code.",
                    "op_id": op_id,
                },
                log_detail=f"missing_imports={check.get('missing_imports')} api_mode={api_mode}",
            )
        return [_plain_fail("missing_imports", check.get("missing_imports") or [], reject=reject)]
    return [_plain_pass("missing_imports")]


# --- Gate 10: wrong_library_imports ---
def _gate_wrong_library_imports(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_wrong_library_imports(ctx.code, ctx.request.api_mode)
    if check["has_wrong_imports"]:
        api_mode = ctx.request.api_mode

        def reject(op_id: str, session_summary: Any) -> Rejection:
            # Issue #54: affected_symbols -- the names imported from the wrong
            # library module(s), so the LLM sees what to re-import.
            affected: List[str] = []
            if ctx.tree:
                wrong_mods = set(check.get("wrong_imports") or [])
                for node in ast.walk(ctx.tree):
                    if isinstance(node, ast.ImportFrom):
                        mod = node.module or ""
                        if any(mod == wm or mod.startswith(wm + ".") for wm in wrong_mods):
                            affected.extend(alias.name for alias in node.names)
            return Rejection(
                "wrong_library_imports", check["suggestion"],
                {
                    "wrong_imports": check["wrong_imports"],
                    "api_mode": api_mode,
                    "affected_symbols": affected or None,
                    "guidance": f"Ensure all imports match your selected API mode. You selected '{api_mode}' mode.",
                    "op_id": op_id,
                },
                log_detail=f"wrong_imports={check.get('wrong_imports')} api_mode={api_mode}",
            )
        return [_plain_fail("wrong_library_imports", check.get("wrong_imports") or [], reject=reject)]
    return [_plain_pass("wrong_library_imports")]


# --- Gate 11: invalid_api_chain ---
def _gate_invalid_api_chain(ctx: _Ctx) -> List[GateOutcome]:
    raw = detect_invalid_project_chains(ctx.tree, ctx.api)
    check = helpers.defer_chain_method_issues_to_unknown_method(raw, ctx.tree, ctx.api)
    # The typo auto-fix works on the RAW issues (before the #306 deferral):
    # a method typo the unknown_method gate also reports is still fixable.
    data: Dict[str, Any] = {
        "raw_has_invalid": bool(raw.get("has_invalid")),
        "raw_issues": raw.get("issues") or [],
    }
    if check["has_invalid"]:
        def reject(op_id: str, session_summary: Any) -> Rejection:
            return Rejection(
                "invalid_api_chain", check["suggestion"],
                {
                    "issues": check["issues"],
                    "guidance": "Replace each flagged expression with the suggested correct name and re-run.",
                    "op_id": op_id,
                },
                log_detail=f"issues={check.get('issues')}",
            )
        return [_plain_fail("invalid_api_chain", check.get("issues") or [], reject=reject, data=data)]
    return [_plain_pass("invalid_api_chain", data=data)]


# --- Gate 12: unknown_method ---
def _gate_unknown_method(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_unknown_operations_methods(ctx.tree, ctx.api)
    if check["has_unknown"]:
        def reject(op_id: str, session_summary: Any) -> Rejection:
            issues = check["issues"]
            steps = []
            for i in issues:
                if i["did_you_mean"]:
                    steps.append(
                        f"Line {i['lineno']}: replace {i['method']} with one of "
                        f"{', '.join(i['did_you_mean'])} (check the signature with "
                        f"flextools_get_object_api(\"{i['class']}\"))."
                    )
                else:
                    steps.append(
                        f"Line {i['lineno']}: {i['class']} has no {i['method']}; "
                        f"call flextools_get_object_api(\"{i['class']}\") for its methods."
                    )
            steps.append(
                "Do not add an `if modifyAllowed:` guard for this -- the method is "
                "not in the API index, so a guard does not change this rejection."
            )
            steps.append(helpers.UNKNOWN_METHOD_STALE_INDEX_HINT)
            return Rejection(
                "unknown_method",
                check["suggestion"] + " " + helpers.UNKNOWN_METHOD_STALE_INDEX_HINT,
                {
                    "issues": issues,
                    "did_you_mean": issues[0]["did_you_mean"],
                    "next_steps": steps,
                    "op_id": op_id,
                },
                log_detail=f"calls={[i['class'] + '.' + i['method'] for i in issues[:5]]}",
            )
        return [_plain_fail("unknown_method", check.get("issues") or [], reject=reject)]
    return [_plain_pass("unknown_method")]


# --- Gate 16: getall_unsafe_idiom ---
def _gate_getall_unsafe_idiom(ctx: _Ctx) -> List[GateOutcome]:
    # Advisory only, exactly as the real run: never rejects, and emits no
    # outcome at all when the detector is silent (flexicon mode, or no unsafe
    # idiom found). One suggestion per issue, as run_module words it.
    name = "getall_unsafe_idiom"
    check = detect_getall_unsafe_idiom(ctx.tree, ctx.request.api_mode, ctx.api)
    if not check["has_unsafe_idiom"]:
        return []
    return [GateOutcome(name, True, lambda: {
        "gate": name,
        "passed": True,
        "note": " ".join(
            f"[GetAll() container contract] {i['suggestion']}" for i in check["issues"]
        ),
    }, data={"warning_lines": [
        f"[GetAll() container contract] {i['suggestion']}" for i in check["issues"]]})]


#: (name, evaluator) in run_module's production order. The syntax gate must
#: stay first: its failure is the only early stop.
GATES: Tuple[Tuple[str, Callable[[_Ctx], List[GateOutcome]]], ...] = (
    ("syntax", _gate_syntax),
    ("server_state", _gate_server_state),
    ("partial_module_structure", _gate_partial_module_structure),
    ("top_level_main_invocation", _gate_top_level_main_invocation),
    ("unknown_import", _gate_unknown_import),
    ("deprecated_member", _gate_deprecated_member),
    ("atomic_property_iteration", _gate_atomic_property_iteration),
    ("reflection_bypass", _gate_reflection_bypass),
    ("nested_unit_of_work", _gate_nested_unit_of_work),
    ("unprotected_writes", _gate_unprotected_writes),
    ("raw_addcustomfield_write_risk", _gate_raw_addcustomfield_write_risk),
    ("hvo_literal_write_risk", _gate_hvo_literal_write_risk),
    ("casting", _gate_casting),
    ("api_discovery_required", _gate_api_discovery_required),
    ("undiscovered_entity", _gate_undiscovered_entity),
    ("undefined_variables", _gate_undefined_variables),
    ("missing_imports", _gate_missing_imports),
    ("wrong_library_imports", _gate_wrong_library_imports),
    ("invalid_api_chain", _gate_invalid_api_chain),
    ("unknown_method", _gate_unknown_method),
    ("getall_unsafe_idiom", _gate_getall_unsafe_idiom),
)

GATE_ORDER: Tuple[str, ...] = tuple(name for name, _ in GATES)


def writeability_payload(ctx: _Ctx) -> Dict[str, Any]:
    """The #49/#55 writeability block (constant when the syntax gate stopped)."""
    if ctx.tree is None:
        return {
            "is_mutating_script": False,
            "mutations_detected": [],
            "would_require": {"write_enabled": False, "project_lock": False},
        }
    return build_writeability_payload(
        ctx.code, ctx.api, ctx.tree, cud_info=ctx.cud_info, cert=ctx.cert)
