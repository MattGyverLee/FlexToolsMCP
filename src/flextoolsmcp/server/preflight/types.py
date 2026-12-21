#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Request, environment and report types of the shared preflight module."""

import ast
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple

from .ports import HostProbe, SessionView

# Logger method name + line run_module emits from `PreflightReport.fix_log`.
FixLogLevel = Literal["debug", "error", "info", "warning"]
FixLogEntry = Tuple[FixLogLevel, str]

# Session update kinds (applied only by session_updates.apply_session_updates).
OP_SIGNAL_SUCCESS = "op_signal_success"
GRANT_AUTO_DISCOVERED = "grant_auto_discovered"
RECORD_INLINE_DISCOVERY = "record_inline_discovery"
GRANT_COVERED_BY_INLINE = "grant_covered_by_inline"


@dataclass(frozen=True)
class SessionUpdate:
    """One session write, returned as data. preflight() never applies it.

    `entities` are the entity names the update is about. For
    GRANT_COVERED_BY_INLINE, `entities` are the still-undiscovered names and
    `extra` the imported-undiscovered names whose docs are also inlined.
    `limit` caps how many entities' docs a RECORD_INLINE_DISCOVERY inlines.
    """

    kind: str
    entities: Tuple[str, ...] = ()
    extra: Tuple[str, ...] = ()
    limit: int = 3


@dataclass
class Rejection:
    """run_module's rendering of one rejecting gate (ADR-0001: render).

    The module decides WHAT is said; run_module keeps the response layout
    (error_response, assistance hints, logging). `extras` is in production key
    order, with `op_id` / `session` already placed. `kind` is "error" (an
    error_response) or "redirect" (read-only graceful discovery redirect,
    whose payload `redirect` run_module's own redirect builder consumes).
    """

    error_code: str
    message: str
    extras: Dict[str, Any] = field(default_factory=dict)
    log_detail: str = ""
    kind: str = "error"
    redirect: Optional[Dict[str, Any]] = None
    #: (level, text) lines run_module logs just before the reject log line.
    log_notes: Tuple[Tuple[str, str], ...] = ()
    #: casting issues, for the JSONL casting_signature.
    casting_issues: Optional[List[Dict[str, Any]]] = None
    #: (cert, mutating_calls) for the writeability reject log.
    writeability: Optional[Tuple[Any, Any]] = None


@dataclass(frozen=True)
class PreflightRequest:
    """What is being checked. Built the same way by every caller.

    `provenance_existing` is True when the code came from a stored recipe
    (source="existing") and its discovery assessment found no revocation;
    `provenance_assessment` carries the assessment when one was made, so a
    revoked recipe can name its match. `auto_fix` switches the auto-fix loop
    on; it applies to read-only runs only (a write run never auto-fixes).
    """

    code: str
    write_enabled: bool
    api_mode: str
    skip_api_check: bool = False
    provenance_existing: bool = False
    skip_module_check: bool = False
    provenance_assessment: Optional[Dict[str, Any]] = None
    auto_fix: bool = False


@dataclass(frozen=True)
class PreflightEnv:
    """Everything preflight reads besides the request.

    `api_index` is a plain value (the detectors read it directly). `session`
    is the read-only view; `host` answers the global reads.
    """

    api_index: Any
    session: SessionView
    host: HostProbe


class GateOutcome:
    """One gate's verdict, plus lazily rendered views of it.

    `passed` is computed when the gate runs. `check()` builds the
    validate_only `checks[]` entry on first use and caches it; `render()`
    builds run_module's rejection (only for a failed gate that has one), so
    callers that only need the verdict never pay for the message builders.

    `data` is what the gate found (detector results run_module reads after the
    gate: warning lines, findings, health); `updates` are the session writes
    the real run makes at this gate, as data.
    """

    __slots__ = ("gate", "passed", "_render", "_cached", "_reject", "data", "updates")

    def __init__(
        self,
        gate: str,
        passed: bool,
        render: Callable[[], Dict[str, Any]],
        *,
        reject: Optional[Callable[[str, Any], Rejection]] = None,
        data: Optional[Dict[str, Any]] = None,
        updates: Tuple[SessionUpdate, ...] = (),
    ) -> None:
        self.gate = gate
        self.passed = passed
        self._render = render
        self._cached: Optional[Dict[str, Any]] = None
        self._reject = reject
        self.data: Dict[str, Any] = data if data is not None else {}
        self.updates = updates

    def check(self) -> Dict[str, Any]:
        """Build and cache the validate_only ``checks[]`` entry for this gate."""
        if self._cached is None:
            self._cached = self._render()
        return self._cached

    def render(self, op_id: str, session_summary: Any) -> Rejection:
        """run_module's rejection for this (failed) gate."""
        if self._reject is None:
            raise ValueError(f"gate {self.gate!r} has no run_module rejection")
        return self._reject(op_id, session_summary)

    def __repr__(self) -> str:
        return f"GateOutcome({self.gate!r}, passed={self.passed})"


def first_reject_outcome(
    outcomes: Sequence[GateOutcome],
) -> Optional[GateOutcome]:
    """First gate outcome that rejected, in production order."""
    return next((o for o in outcomes if not o.passed), None)


class PreflightReport:
    """Outcomes of every gate that ran, in run_module's production order.

    A syntax failure is the only early stop: no later gate runs without a
    parse tree, so the report then holds the syntax outcome alone.

    When the auto-fix loop ran, `code` / `code_tree` are the FINAL (patched)
    code the outcomes describe, `auto_fixes` the accepted fix records,
    `auto_fix_note` the user-facing note and `fix_log` the [AUTO-FIX] log
    lines run_module emits.
    """

    def __init__(
        self,
        outcomes: Tuple[GateOutcome, ...],
        code_tree: Optional[ast.AST],
        writeability: Callable[[], Dict[str, Any]],
        *,
        code: str = "",
        cud_info: Optional[Dict[str, Any]] = None,
        cert: Optional[Dict[str, Any]] = None,
        auto_fixes: Optional[List[Dict[str, Any]]] = None,
        auto_fix_note: Optional[str] = None,
        fix_log: Tuple[FixLogEntry, ...] = (),
        fix_trigger_gates: Tuple[str, ...] = (),
        fix_signals: int = 0,
        would_fix_notes: Optional[Dict[str, str]] = None,
    ) -> None:
        self.outcomes = outcomes
        self.code_tree = code_tree
        self._writeability = writeability
        self.code = code
        self.cud_info = cud_info
        self.cert = cert
        self.auto_fixes = auto_fixes
        self.auto_fix_note = auto_fix_note
        self.fix_log = fix_log
        self._fix_trigger_gates = fix_trigger_gates
        self._fix_signals = fix_signals
        # trigger gate -> "would auto-fix: ..." (validate_only's prediction)
        self._would_fix_notes = dict(would_fix_notes or {})

    @property
    def passed(self) -> bool:
        """True when every gate outcome in ``outcomes`` passed."""
        return all(o.passed for o in self.outcomes)

    @property
    def failed_gates(self) -> List[str]:
        """Names of gates that did not pass, in production order (tests only).

        Production paths use ``first_reject`` / ``render_first_reject`` instead.
        """
        return [o.gate for o in self.outcomes if not o.passed]

    def outcome(self, gate: str) -> Optional[GateOutcome]:
        """Return the outcome for ``gate``, or ``None`` if that gate did not run."""
        return next((o for o in self.outcomes if o.gate == gate), None)

    @property
    def first_reject(self) -> Optional[GateOutcome]:
        """First failing gate outcome, or ``None`` when ``passed`` is True."""
        return first_reject_outcome(self.outcomes)

    @property
    def reached(self) -> Tuple[GateOutcome, ...]:
        """Outcomes up to and including the first reject: what a real run
        (which stops at the first reject) would have evaluated."""
        out: List[GateOutcome] = []
        for o in self.outcomes:
            out.append(o)
            if not o.passed:
                break
        return tuple(out)

    @property
    def session_updates(self) -> Tuple[SessionUpdate, ...]:
        """Session writes the real run makes, in order, up to and including
        the first reject: one success signal per accepted auto-fix, then each
        reached gate's own updates."""
        updates: List[SessionUpdate] = [SessionUpdate(OP_SIGNAL_SUCCESS)] * self._fix_signals
        for o in self.reached:
            updates.extend(o.updates)
        return tuple(updates)

    def render_first_reject(self, op_id: str, session_summary: Any) -> Rejection:
        """run_module's rendering of the first rejection, with its op id and
        the session summary. When auto-fix ran, every rejection carries
        ``auto_fix_note`` so the caller knows the patched copy was evaluated
        (including same-gate and later-gate rejects, e.g. D1 casting)."""
        first = self.first_reject
        if first is None:
            raise ValueError("preflight passed: nothing to render")
        rejection = first.render(op_id, session_summary)
        if self.auto_fix_note:
            rejection.extras["auto_fix_note"] = self.auto_fix_note
        return rejection

    def checks(self) -> List[Dict[str, Any]]:
        """validate_only `checks[]`, one entry per outcome, in gate order."""
        out = []
        for o in self.outcomes:
            entry = o.check()
            note = self._would_fix_notes.get(o.gate)
            if note and entry.get("passed"):
                # The gate passed on the PATCHED code; say what the real
                # run would have changed (#489). A gate that still FAILS on
                # the patched code gets no note: the reject stands, so the
                # "would auto-fix" claim would be false. Copy: never mutate
                # the cached entry.
                entry = dict(entry)
                entry["note"] = f"{entry['note']}; {note}" if entry.get("note") else note
            out.append(entry)
        return out

    def writeability(self) -> Dict[str, Any]:
        """The shared #49/#55 writeability payload."""
        return self._writeability()
