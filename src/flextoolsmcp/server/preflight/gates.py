#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The preflight gates, one evaluator each, in run_module's production order.

`GATES` is the canonical gate list: a gate is one evaluator at its place in
that tuple. The names are labels, not positions: nothing here is numbered,
and adding a gate means adding one evaluator at its place (no caller changes).

Each evaluator computes the verdict eagerly and renders its validate_only
check lazily. Nothing here writes: the session is a read-only view, the index
is a plain value, and detectors are pure.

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
from .types import GateOutcome, PreflightEnv, PreflightRequest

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


def _findings_note(findings: List[Dict[str, Any]]) -> str:
    # run_module lists every finding: no cap.
    return "; ".join(f"line {f['line']}: {f['detail']}" for f in findings)


def _plain_pass(name: str) -> GateOutcome:
    return GateOutcome(name, True, lambda: {"gate": name, "passed": True})


def _plain_fail(name: str, issues: Any) -> GateOutcome:
    return GateOutcome(name, False, lambda: {"gate": name, "passed": False, "issues": issues})


# --- syntax -----------------------------------------------------------------

def _gate_syntax(ctx: _Ctx) -> List[GateOutcome]:
    try:
        ctx.tree = ast.parse(ctx.code)
    except SyntaxError as e:
        return [_plain_fail("syntax", [{"line": e.lineno, "message": e.msg}])]
    return [_plain_pass("syntax")]


# --- server_state -----------------------------------------------------------

def _gate_server_state(ctx: _Ctx) -> List[GateOutcome]:
    health = ctx.host.server_health()
    if health["is_healthy"]:
        return [_plain_pass("server_state")]
    errors = [msg for sev, msg in health["issues"] if sev == "error"]
    return [_plain_fail("server_state", errors)]


# --- partial_module_structure ------------------------------------------------

def _gate_partial_module_structure(ctx: _Ctx) -> List[GateOutcome]:
    name = "partial_module_structure"
    if ctx.request.skip_module_check:
        return [GateOutcome(name, True, lambda: {
            "gate": name, "passed": True, "note": "skipped (skip_module_check=True)"})]
    partial_check = detect_partial_module_structure(ctx.code, ctx.tree)
    if partial_check["is_partial_module"]:
        def render() -> Check:
            # Same builder as the live gate (issue #303): combined with the
            # unprotected-writes requirement when both apply.
            rejection = build_partial_module_rejection(
                partial_check, certify_script_readonly(ctx.code, ctx.api, ctx.tree),
                ctx.code, ctx.tree,
            )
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
        return [GateOutcome(name, False, render)]
    if partial_check["is_main_wrapped_snippet"]:
        # Issue #303: runs as a snippet; the live gate warns, not rejects.
        return [GateOutcome(name, True, lambda: {
            "gate": name,
            "passed": True,
            "advisory": partial_check["advisory"],
            "suggested_scaffold": partial_check["suggested_scaffold"],
        })]
    return [_plain_pass(name)]


# --- top_level_main_invocation (issue #279) -----------------------------------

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
    return [GateOutcome(name, not rejects, render)]


# --- unknown_import (issue #305) ----------------------------------------------

def _gate_unknown_import(ctx: _Ctx) -> List[GateOutcome]:
    name = "unknown_import"
    check = detect_unknown_flexicon_imports(ctx.tree, ctx.api)
    if check["has_unknown"]:
        return [GateOutcome(name, False, lambda: {
            "gate": name, "passed": False,
            "issues": check["issues"], "did_you_mean": check["did_you_mean"]})]
    return [_plain_pass(name)]


# --- deprecated_member (curated_deprecations.py) -------------------------------

def _gate_deprecated_member(ctx: _Ctx) -> List[GateOutcome]:
    name = "deprecated_member"
    check = detect_deprecated_members(ctx.code, ctx.tree)
    if check["has_deprecated"]:
        def render() -> Check:
            rejection = build_deprecated_member_rejection(check)
            return {"gate": name, "passed": False, "issues": check["findings"],
                    "message": rejection["message"], "next_steps": rejection["next_steps"]}
        return [GateOutcome(name, False, render)]
    return [_plain_pass(name)]


# --- atomic_property_iteration (issue #313) -------------------------------------

def _gate_atomic_property_iteration(ctx: _Ctx) -> List[GateOutcome]:
    name = "atomic_property_iteration"
    check = detect_atomic_property_iteration(ctx.code, ctx.tree)
    if check["has_atomic_iteration"]:
        return [GateOutcome(name, False, lambda: {
            "gate": name, "passed": False, "issues": check["findings"],
            "message": check["message"], "next_steps": check["next_steps"]})]
    return [_plain_pass(name)]


# --- reflection_bypass (issue #277) ----------------------------------------------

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
    return [GateOutcome(name, not rejects, render)]


# --- nested_unit_of_work ------------------------------------------------------------

def _gate_nested_unit_of_work(ctx: _Ctx) -> List[GateOutcome]:
    # Write-only, hard reject: a read-only run opens no UnitOfWork, so nothing
    # can nest.
    name = "nested_unit_of_work"
    check = (
        detect_nested_unit_of_work(ctx.code, ctx.tree)
        if ctx.write_enabled else {"has_nested_uow_risk": False}
    )
    if check["has_nested_uow_risk"]:
        return [_plain_fail(name, check.get("constructs") or [])]
    return [_plain_pass(name)]


# --- unprotected_writes (also feeds the writeability payload) -----------------------

def _gate_unprotected_writes(ctx: _Ctx) -> List[GateOutcome]:
    name = "unprotected_writes"
    ctx.cud_info = detect_cud_operations(ctx.code)
    cert = ctx.cert = certify_script_readonly(ctx.code, ctx.api, ctx.tree)
    if not cert["is_certified_readonly"]:
        def render() -> Check:
            guidance = get_unprotected_write_guidance(cert, ctx.code, ctx.tree)
            return {"gate": name, "passed": False,
                    "issues": guidance.get("mutations_found", []), "guidance": guidance}
        return [GateOutcome(name, False, render)]
    return [_plain_pass(name)]


# --- raw_addcustomfield_write_risk / hvo_literal_write_risk -------------------------

def _write_risk_outcome(
    ctx: _Ctx, name: str, found: bool, findings: List[Dict[str, Any]], note_head: str
) -> List[GateOutcome]:
    if not found:
        return [_plain_pass(name)]
    rejects = _rejects_on_write_only(found, ctx.write_enabled)

    def render() -> Check:
        entry: Check = {"gate": name, "passed": not rejects}
        if rejects:
            entry["issues"] = findings
        else:
            entry["note"] = note_head + _findings_note(findings)
        return entry
    return [GateOutcome(name, not rejects, render)]


def _gate_raw_addcustomfield_write_risk(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_raw_addcustomfield_risk(ctx.code, ctx.tree)
    return _write_risk_outcome(
        ctx, "raw_addcustomfield_write_risk",
        check["has_raw_addcustomfield_risk"], check.get("findings") or [],
        "[raw AddCustomField] raw IFwMetaDataCacheManaged.AddCustomField "
        "bypasses flexicon schema guards (issue #70); a write-enabled "
        "run would be rejected. ",
    )


def _gate_hvo_literal_write_risk(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_hvo_literal_args(ctx.code, ctx.tree, ctx.api)
    return _write_risk_outcome(
        ctx, "hvo_literal_write_risk",
        check["has_hvo_literal_risk"], check.get("findings") or [],
        "[hvo stability] integer literal passed to an hvo-accepting "
        "parameter; a write-enabled run would be rejected. ",
    )


# --- casting ----------------------------------------------------------------------------

def _gate_casting(ctx: _Ctx) -> List[GateOutcome]:
    # Issue #39/#40 P1-2: the SAME shared pipeline run_module uses, not just
    # the same predicate.
    name = "casting"
    casting_index = getattr(ctx.api, "casting_index", None) if ctx.api else None
    check = helpers.compute_casting_decision(ctx.code, casting_index, ctx.tree, ctx.api)
    if not check["has_casting_issues"]:
        return [_plain_pass(name)]
    rejects = _casting_rejects(True, check["has_error_severity"], ctx.write_enabled)

    def render() -> Check:
        entry: Check = {
            "gate": name,
            "passed": not rejects,
            "issues": check["casting_issues"],
            "severity": check.get("severity"),
        }
        if not rejects:
            entry["note"] = (
                "read-only run; only warning-tier casting issues -- "
                "run_module would proceed without rejecting (issue #40 B-1)"
            )
        return entry
    return [GateOutcome(name, not rejects, render)]


# --- api_discovery_required / undiscovered_entity (REPORT ONLY) ---------------------------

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


def _gate_api_discovery_required(ctx: _Ctx) -> List[GateOutcome]:
    name = "api_discovery_required"
    if _discovery_skipped(ctx):
        return [_discovery_skip_outcome(ctx, name)]
    no_prior_discovery = len(ctx.session.get_discovered_apis()) == 0
    if no_prior_discovery and ctx.write_enabled:
        assessment = ctx.request.provenance_assessment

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
        return [GateOutcome(name, False, render)]
    return [_plain_pass(name)]


def _gate_undiscovered_entity(ctx: _Ctx) -> List[GateOutcome]:
    name = "undiscovered_entity"
    if _discovery_skipped(ctx):
        return [_discovery_skip_outcome(ctx, name)]
    check = detect_undiscovered_entities(ctx.tree, ctx.session, ctx.api)
    if not check["has_undiscovered"]:
        return [_plain_pass(name)]
    undiscovered = check.get("undiscovered") or []
    if ctx.write_enabled:
        return [_plain_fail(name, undiscovered)]
    # READ-ONLY: predict the real run's outcome (#47, #80) via the shared pure
    # helper -- no discovery recorded, no inline docs.
    would_grant, would_remain = helpers.plan_read_only_auto_discovery(
        undiscovered, ctx.session, ctx.api)
    if would_remain:
        return [GateOutcome(name, False, lambda: {
            "gate": name,
            "passed": False,
            "issues": would_remain,
            "note": (
                "read-only run; the real run would redirect to discovery "
                f"for {', '.join(would_remain)} rather than run your code "
                "(issue #80)"
            ),
        })]

    def render() -> Check:
        entry: Check = {"gate": name, "passed": True}
        if would_grant:
            entry["note"] = (
                "read-only run; the real run would auto-discover "
                f"{', '.join(would_grant)} and run (issue #47) -- "
                "validate-only records nothing"
            )
        return entry
    return [GateOutcome(name, True, render)]


# --- the plain list-of-issues gates ---------------------------------------------------------

def _gate_undefined_variables(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_undefined_variables(ctx.code, ctx.tree)
    if check["has_undefined"]:
        return [_plain_fail("undefined_variables", check.get("undefined_vars") or [])]
    return [_plain_pass("undefined_variables")]


def _gate_missing_imports(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_missing_operations_imports(ctx.code, ctx.request.api_mode)
    if check["has_missing"]:
        return [_plain_fail("missing_imports", check.get("missing_imports") or [])]
    return [_plain_pass("missing_imports")]


def _gate_wrong_library_imports(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_wrong_library_imports(ctx.code, ctx.request.api_mode)
    if check["has_wrong_imports"]:
        return [_plain_fail("wrong_library_imports", check.get("wrong_imports") or [])]
    return [_plain_pass("wrong_library_imports")]


def _gate_invalid_api_chain(ctx: _Ctx) -> List[GateOutcome]:
    check = helpers.defer_chain_method_issues_to_unknown_method(
        detect_invalid_project_chains(ctx.tree, ctx.api), ctx.tree, ctx.api)
    if check["has_invalid"]:
        return [_plain_fail("invalid_api_chain", check.get("issues") or [])]
    return [_plain_pass("invalid_api_chain")]


def _gate_unknown_method(ctx: _Ctx) -> List[GateOutcome]:
    check = detect_unknown_operations_methods(ctx.tree, ctx.api)
    if check["has_unknown"]:
        return [_plain_fail("unknown_method", check.get("issues") or [])]
    return [_plain_pass("unknown_method")]


# --- getall_unsafe_idiom -----------------------------------------------------------------------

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
    })]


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
