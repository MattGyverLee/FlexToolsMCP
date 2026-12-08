#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ports of the shared preflight module (ADR-0001).

Two things preflight reads that are not the submitted code or the API index:

- the session (what has been discovered so far): SessionView, read-only;
- the host (server health, the per-operation undo capability, stateless
  mode): HostProbe, with a live adapter and a static one for tests/evals.

The API index is NOT a port: it is passed through as a plain value because
the detectors read it directly.

SessionView has no write methods, on purpose. That is what keeps validate_only
free of side effects (#49) now that it shares code with run_module: a gate
that tried to record a discovery would fail with AttributeError, not quietly
mutate the session.
"""

from typing import Any, Callable, Dict, FrozenSet, Optional, Protocol, runtime_checkable


@runtime_checkable
class SessionView(Protocol):
    """The read-only slice of the session that the gates consult."""

    @property
    def discovered_apis(self) -> FrozenSet[str]: ...

    @property
    def validated_apis(self) -> FrozenSet[str]: ...

    @property
    def auto_discovered_apis(self) -> FrozenSet[str]: ...

    def get_discovered_apis(self) -> FrozenSet[str]: ...

    def was_auto_discovered(self, entity: str) -> bool: ...


class ReadOnlySession:
    """Live adapter: a SessionView over a SessionState.

    Exposes only the reads above, each as a frozen copy, and refuses attribute
    assignment. The wrapped session is held in the private `_session` slot: a
    caller that reaches for that underscore name can still get at it. The
    guarantee is "no public write method", not an enforced sandbox; the gates
    only ever use the SessionView protocol.
    """

    __slots__ = ("_session",)

    def __init__(self, session: Any) -> None:
        object.__setattr__(self, "_session", session)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("ReadOnlySession is read-only")

    @property
    def discovered_apis(self) -> FrozenSet[str]:
        return frozenset(self._session.discovered_apis)

    @property
    def validated_apis(self) -> FrozenSet[str]:
        return frozenset(self._session.validated_apis)

    @property
    def auto_discovered_apis(self) -> FrozenSet[str]:
        return frozenset(getattr(self._session, "auto_discovered_apis", None) or ())

    def get_discovered_apis(self) -> FrozenSet[str]:
        return frozenset(self._session.get_discovered_apis())

    def was_auto_discovered(self, entity: str) -> bool:
        return bool(self._session.was_auto_discovered(entity))


@runtime_checkable
class HostProbe(Protocol):
    """Global reads that change gate behaviour or wording."""

    def server_health(self) -> Dict[str, Any]:
        """`{"is_healthy": bool, "issues": [(severity, message), ...]}`."""
        ...

    def per_operation_uow(self) -> bool:
        """True when flexicon advertises the per-operation undo capability."""
        ...

    def stateless_mode(self) -> bool:
        """True when the MCP runs for ephemeral clients (issue #142)."""
        ...


def probe_undoable_capability() -> bool:
    """Best-effort probe for flexicon's "per-operation-uow" mode (issue #144).

    Only chooses which variant of the nested_unit_of_work rejection message to
    show; the real OpenProject() happens in the subprocess.
    """
    try:
        import flexicon  # type: ignore
    except Exception:  # noqa: BLE001 -- do not narrow to ImportError
        # `import flexicon` runs FLExGlobals.InitialiseFWGlobals() at import
        # time, which raises a BARE Exception ("64bit FieldWorks 9 not found")
        # on any host without a FieldWorks install -- not an ImportError.
        return False
    _caps = getattr(flexicon, "CAPABILITIES", frozenset())
    return "per-operation-uow" in _caps


class LiveHost:
    """Live adapter: reads the real server, flexicon and environment.

    Each read may be overridden with a callable. handlers/execution.py passes
    late-bound lambdas so its own module-level names (which many tests patch)
    stay the single source for run_module and validate_only alike.
    """

    def __init__(
        self,
        *,
        health: Optional[Callable[[], Dict[str, Any]]] = None,
        undoable: Optional[Callable[[], bool]] = None,
        stateless: Optional[Callable[[], bool]] = None,
    ) -> None:
        self._health = health
        self._undoable = undoable
        self._stateless = stateless

    def server_health(self) -> Dict[str, Any]:
        if self._health is not None:
            return self._health()
        from .. import validators
        return validators.validate_server_state()

    def per_operation_uow(self) -> bool:
        if self._undoable is not None:
            return bool(self._undoable())
        return probe_undoable_capability()

    def stateless_mode(self) -> bool:
        if self._stateless is not None:
            return bool(self._stateless())
        from .. import kernel
        return kernel.is_stateless_client_mode()


class StaticHost:
    """Static adapter: fixed answers, no I/O. For tests and the evals runner."""

    def __init__(
        self,
        *,
        healthy: bool = True,
        health_errors: tuple = (),
        per_operation_uow: bool = False,
        stateless: bool = False,
    ) -> None:
        self._healthy = healthy
        self._errors = tuple(health_errors)
        self._undoable = per_operation_uow
        self._stateless = stateless

    def server_health(self) -> Dict[str, Any]:
        issues = [("error", m) for m in self._errors]
        if not self._healthy and not issues:
            issues = [("error", "server not healthy")]
        return {"is_healthy": self._healthy, "issues": issues}

    def per_operation_uow(self) -> bool:
        return self._undoable

    def stateless_mode(self) -> bool:
        return self._stateless
