#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared preflight module (ADR-0001, arch-deepening item 1b).

One entry point, `preflight(request, env) -> report`, runs every gate in
run_module's production order and changes nothing. Callers decide what to do
with the report: validate_only renders `report.checks()`; (from #488) run_module
renders the first rejection and applies session updates itself.

Layout:
    ports.py    SessionView (read-only) and HostProbe (live + static adapters)
    types.py    PreflightRequest, PreflightEnv, GateOutcome, PreflightReport
    gates.py    one evaluator per gate, in production order (GATES)
    helpers.py  pure helpers the gates share with handle_run_module

It runs EVERY gate even after one rejects: validate_only needs each gate's
outcome. The only early stop is a syntax failure, since no later gate can run
without a parse tree.
"""

from .gates import GATE_ORDER, GATES, _Ctx, writeability_payload
from .ports import (
    HostProbe,
    LiveHost,
    ReadOnlySession,
    SessionView,
    StaticHost,
    probe_undoable_capability,
)
from .types import GateOutcome, PreflightEnv, PreflightReport, PreflightRequest


def preflight(request: PreflightRequest, env: PreflightEnv) -> PreflightReport:
    """Run every gate for `request` against `env` and return the report.

    Never mutates the session, the index, or the request.
    """
    ctx = _Ctx(request, env)
    outcomes = []
    for name, evaluate in GATES:
        produced = evaluate(ctx)
        outcomes.extend(produced)
        if name == "syntax" and not produced[0].passed:
            break  # no parse tree: every later gate is skipped
    return PreflightReport(
        tuple(outcomes), ctx.tree, lambda: writeability_payload(ctx))


__all__ = [
    "GATE_ORDER", "GATES", "GateOutcome", "HostProbe", "LiveHost",
    "PreflightEnv", "PreflightReport", "PreflightRequest", "ReadOnlySession",
    "SessionView", "StaticHost", "preflight", "probe_undoable_capability",
]
