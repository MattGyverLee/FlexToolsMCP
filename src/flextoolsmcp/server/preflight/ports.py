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

from typing import Any, Dict, FrozenSet, Protocol, runtime_checkable


@runtime_checkable
class SessionView(Protocol):
    """The read-only slice of the session that the gates consult."""

    @property
    def discovered_apis(self) -> FrozenSet[str]:
        """Entity names the session has seen via inline discovery or get_object_api."""
        ...

    @property
    def validated_apis(self) -> FrozenSet[str]:
        """Subset of ``discovered_apis`` that passed get_object_api validation."""
        ...

    @property
    def auto_discovered_apis(self) -> FrozenSet[str]:
        """Names recorded only by the auto-discovery gate (not user-validated)."""
        ...

    def get_discovered_apis(self) -> FrozenSet[str]:
        """Same set as ``discovered_apis`` (legacy accessor)."""
        ...

    def was_auto_discovered(self, entity: str) -> bool:
        """Whether ``entity`` was added by auto-discovery rather than explicit validation."""
        ...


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

    Stateless. Tests do not patch what it reads; they hand the handler a
    `StaticHost` through `execution._host_factory`.
    """

    def server_health(self) -> Dict[str, Any]:
        try:
            from .. import validators
        except (ImportError, ValueError) as first_exc:
            try:
                from server import validators
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
        return validators.validate_server_state()

    def per_operation_uow(self) -> bool:
        return probe_undoable_capability()

    def stateless_mode(self) -> bool:
        try:
            from .. import kernel
        except (ImportError, ValueError) as first_exc:
            try:
                from server import kernel
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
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
