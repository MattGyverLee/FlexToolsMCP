#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared preflight module (ADR-0001, arch-deepening item 1b).

One entry point, `preflight(request, env) -> report`, runs every gate in
run_module's production order and changes nothing. Callers decide what to do
with the report: validate_only renders `report.checks()`; run_module applies
`report.session_updates` (through `apply_session_updates`, the single session
writer) and renders `report.render_first_reject(op_id, session_summary)`.

Layout:
    ports.py            SessionView (read-only) and HostProbe (live + static adapters)
    types.py            PreflightRequest, PreflightEnv, GateOutcome, PreflightReport,
                        Rejection, SessionUpdate
    gates.py            one evaluator per gate, in production order (GATES)
    helpers.py          pure helpers the gates share with handle_run_module
    autofix.py          the pure auto-fix engine (issue #46)
    session_updates.py  the only code that writes the session

It runs EVERY gate even after one rejects: validate_only needs each gate's
outcome. The only early stop is a syntax failure, since no later gate can run
without a parse tree.

Auto-fix (issue #46) is a loop on top of the gates, on read-only runs with
`request.auto_fix` only: fix, then check again from the first gate. At most one
casting fix and one typo fix are made.
"""

import dataclasses
import hashlib
from typing import Any, Dict, List, Optional, Set, Tuple

from . import autofix
from .gates import GATE_ORDER, GATES, RM_WARNING_ORDER, _Ctx, writeability_payload
from .ports import (
    HostProbe,
    LiveHost,
    ReadOnlySession,
    SessionView,
    StaticHost,
    probe_undoable_capability,
)
from .session_updates import apply_session_updates
from .types import (
    GateOutcome,
    PreflightEnv,
    PreflightReport,
    PreflightRequest,
    Rejection,
    SessionUpdate,
)

#: Gates whose rejection makes the typo fix eligible: invalid_api_chain itself,
#: and unknown_method (a method typo the #306 deferral hands to unknown_method
#: is still fixed first, from the chain gate's raw issues).
_TYPO_TRIGGER_GATES = ("invalid_api_chain", "unknown_method")


def _evaluate(request: PreflightRequest, env: PreflightEnv) -> Tuple[_Ctx, List[GateOutcome]]:
    """One pass over every gate for `request.code`."""
    ctx = _Ctx(request, env)
    outcomes: List[GateOutcome] = []
    for name, evaluate in GATES:
        produced = evaluate(ctx)
        outcomes.extend(produced)
        if name == "syntax" and not produced[0].passed:
            break  # no parse tree: every later gate is skipped
    return ctx, outcomes


def _sha(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8", errors="replace")).hexdigest()[:12]


def _first_reject(outcomes: List[GateOutcome]) -> Optional[GateOutcome]:
    return next((o for o in outcomes if not o.passed), None)


def _try_casting_fix(
    ctx: _Ctx, first: GateOutcome, log: List[Tuple[str, str]]
) -> Optional[Dict[str, Any]]:
    """One casting fix pass, accepted under today's rule: the patch must pass
    `validate_patched_code`. Returns the fix (patched code + records) or None."""
    issues = first.data["casting_issues"]
    api = ctx.api
    casting_index = getattr(api, "casting_index", None) if api else None
    # What run_module logged before attempting the fix; kept only when the fix
    # is accepted (a declined fix leaves the rejection to log these itself).
    pre = [("info", f"Preflight casting: issues={len(issues)} (rejected)")]
    for issue in issues[:10]:
        pre.append(("debug",
                    f"  casting: line={issue.get('line')} property={issue.get('property')} "
                    f"pattern={issue.get('pattern', '')[:80]!r}"))
    result = autofix.try_auto_fix_casting(ctx.code, issues, api, ctx.tree)
    if result is None:
        return None
    patched = result["patched_code"]
    if not autofix.validate_patched_code(patched, api, casting_index):
        log.append(("info", "[AUTO-FIX] casting: patch did not pass re-preflight; falling back to rejection"))
        return None
    log.extend(pre)
    log.append(("info",
                f"[AUTO-FIX] casting: applied {len(result['fixes'])} rewrite(s). "
                f"original_sha256={_sha(ctx.code)} patched_sha256={_sha(patched)}"))
    return result


def _try_typo_fix(
    ctx: _Ctx, outcomes: List[GateOutcome], log: List[Tuple[str, str]]
) -> Optional[Dict[str, Any]]:
    """One typo fix pass: today's rule plus no newly introduced unprotected
    write. Works on the chain gate's raw (pre-deferral) issues."""
    chain = next((o for o in outcomes if o.gate == "invalid_api_chain"), None)
    if chain is None or not chain.data.get("raw_has_invalid"):
        return None
    result = autofix.try_auto_fix_typos(ctx.code, chain.data["raw_issues"])
    if result is None:
        return None
    patched = result["patched_code"]
    api = ctx.api
    casting_index = getattr(api, "casting_index", None) if api else None
    if (autofix.validate_patched_code(patched, api, casting_index)
            and not autofix.typo_fix_introduces_unprotected_write(patched, api)):
        log.append(("info",
                    f"[AUTO-FIX] typo: applied {len(result['fixes'])} correction(s). "
                    f"original_sha256={_sha(ctx.code)} patched_sha256={_sha(patched)}"))
        return result
    log.append(("info", "[AUTO-FIX] typo: patch did not pass re-preflight; falling back to rejection"))
    return None


def preflight(request: PreflightRequest, env: PreflightEnv) -> PreflightReport:
    """Run every gate for `request` against `env` and return the report.

    Never mutates the session, the index, or the request. With
    `request.auto_fix` on a read-only run, loops: when the first reject is
    casting (or, for a typo, invalid_api_chain / unknown_method) and a safe fix
    is accepted, the patched code is checked again from the first gate. At most
    one casting fix and one typo fix are made. The report describes the FINAL
    code (`report.code`).
    """
    ctx, outcomes = _evaluate(request, env)
    fixes: List[Dict[str, Any]] = []
    log: List[Tuple[str, str]] = []
    done: Set[str] = set()
    trigger_gates: List[str] = []
    would_fix: Dict[str, List[Dict[str, Any]]] = {}

    # Paired invariant with run_module's exclusive-access gate (evaluated only
    # when write_enabled): auto-fix never runs on a write run, so a cert reused
    # there always describes the original code.
    if request.auto_fix and not request.write_enabled:
        while True:
            first = _first_reject(outcomes)
            if first is None:
                break
            if first.gate == "casting" and "casting" not in done:
                kind, trigger = "casting", "casting"
                result = _try_casting_fix(ctx, first, log)
            elif first.gate in _TYPO_TRIGGER_GATES and "typo" not in done:
                kind, trigger = "typo", "invalid_api_chain"
                result = _try_typo_fix(ctx, outcomes, log)
            else:
                break
            done.add(kind)
            if result is None:
                break  # declined: the reject stands
            fixes.extend(result["fixes"])
            trigger_gates.append(trigger)
            would_fix.setdefault(trigger, []).extend(result["fixes"])
            # This re-run from gate 1 IS the write-gate guard for a fix: it
            # recomputes reflection_bypass, nested_unit_of_work,
            # unprotected_writes/cud_info/cert, hvo and addcustomfield on the
            # patched code. Never short-circuit it.
            ctx, outcomes = _evaluate(
                dataclasses.replace(request, code=result["patched_code"]), env)

    guarded_mutations = (
        autofix.typo_fix_guarded_mutations(ctx.code, ctx.api, fixes) if fixes else []
    )

    return PreflightReport(
        tuple(outcomes),
        ctx.tree,
        lambda: writeability_payload(ctx),
        code=ctx.code,
        cud_info=ctx.cud_info,
        cert=ctx.cert,
        auto_fixes=fixes or None,
        auto_fix_note=(
            autofix.build_auto_fix_note(
                fixes, guarded_mutations=guarded_mutations or None
            )
            if fixes
            else None
        ),
        fix_log=tuple(log),
        fix_trigger_gates=tuple(trigger_gates),
        fix_signals=len(trigger_gates),
        would_fix_notes={g: autofix.describe_fixes(f) for g, f in would_fix.items()},
    )


__all__ = [
    "GATE_ORDER", "GATES", "GateOutcome", "HostProbe", "LiveHost",
    "PreflightEnv", "PreflightReport", "PreflightRequest", "ReadOnlySession",
    "Rejection", "RM_WARNING_ORDER", "SessionUpdate", "SessionView",
    "StaticHost", "apply_session_updates", "preflight",
    "probe_undoable_capability",
]
