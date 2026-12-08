#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Request, environment and report types of the shared preflight module."""

import ast
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .ports import HostProbe, SessionView


@dataclass(frozen=True)
class PreflightRequest:
    """What is being checked. Built the same way by every caller.

    `provenance_existing` is True when the code came from a stored recipe
    (source="existing") and its discovery assessment found no revocation;
    `provenance_assessment` carries the assessment when one was made, so a
    revoked recipe can name its match.
    """

    code: str
    write_enabled: bool
    api_mode: str
    skip_api_check: bool = False
    provenance_existing: bool = False
    skip_module_check: bool = False
    provenance_assessment: Optional[Dict[str, Any]] = None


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
    """One gate's verdict, plus a lazily rendered validate_only check.

    `passed` is computed when the gate runs. `check()` builds the
    validate_only `checks[]` entry on first use and caches it, so callers that
    only need the verdict never pay for the message builders.
    """

    __slots__ = ("gate", "passed", "_render", "_cached")

    def __init__(self, gate: str, passed: bool, render: Callable[[], Dict[str, Any]]) -> None:
        self.gate = gate
        self.passed = passed
        self._render = render
        self._cached: Optional[Dict[str, Any]] = None

    def check(self) -> Dict[str, Any]:
        if self._cached is None:
            self._cached = self._render()
        return self._cached

    def __repr__(self) -> str:
        return f"GateOutcome({self.gate!r}, passed={self.passed})"


class PreflightReport:
    """Outcomes of every gate that ran, in run_module's production order.

    A syntax failure is the only early stop: no later gate runs without a
    parse tree, so the report then holds the syntax outcome alone.
    """

    def __init__(
        self,
        outcomes: Tuple[GateOutcome, ...],
        code_tree: Optional[ast.AST],
        writeability: Callable[[], Dict[str, Any]],
    ) -> None:
        self.outcomes = outcomes
        self.code_tree = code_tree
        self._writeability = writeability

    @property
    def passed(self) -> bool:
        return all(o.passed for o in self.outcomes)

    @property
    def failed_gates(self) -> List[str]:
        return [o.gate for o in self.outcomes if not o.passed]

    def outcome(self, gate: str) -> Optional[GateOutcome]:
        return next((o for o in self.outcomes if o.gate == gate), None)

    def checks(self) -> List[Dict[str, Any]]:
        """validate_only `checks[]`, one entry per outcome, in gate order."""
        return [o.check() for o in self.outcomes]

    def writeability(self) -> Dict[str, Any]:
        """The shared #49/#55 writeability payload."""
        return self._writeability()
