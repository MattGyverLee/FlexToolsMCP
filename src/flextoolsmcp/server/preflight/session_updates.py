#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The single place the shared preflight module's results write the session.

preflight() never writes: it returns `SessionUpdate` data. run_module applies
it here, up to and including the first reject (the real run stops there), so
auto-discovery grants survive a later reject and the casting-warn success
signal still fires. This is the ONLY code in the package that calls a session
write method.
"""

from typing import Any, Iterable, List

from . import helpers
from .types import (
    GRANT_AUTO_DISCOVERED,
    GRANT_COVERED_BY_INLINE,
    OP_SIGNAL_SUCCESS,
    RECORD_INLINE_DISCOVERY,
    SessionUpdate,
)


def record_inline_discovery(session: Any, inline: dict) -> List[str]:
    """Record inlined get_object_api docs as discovery on a WRITE rejection (#340).

    Each inlined entity is recorded the way get_object_api does (its listed
    members into ``discovered_apis``, the entity into ``validated_apis``), so
    the resubmit the rejection asks for passes. WRITE path only: the read-only
    redirect must not populate either set (write-gate isolation, issue #47).

    Returns the recorded entity names (``inline``'s keys).
    """
    recorded: List[str] = []
    for name, doc in (inline or {}).items():
        for item in (doc.get("methods") or []) + (doc.get("properties") or []):
            member = item.get("name") if isinstance(item, dict) else None
            if member:
                session.record_discovered_api(name, member)
        session.record_validated_api(name)
        recorded.append(name)
    return recorded


def apply_session_updates(
    session: Any,
    updates: Iterable[SessionUpdate],
    *,
    api_index: Any,
    code_size_bytes: int,
) -> None:
    """Apply `updates` to `session`, in order. The only session writer."""
    for update in updates:
        if update.kind == OP_SIGNAL_SUCCESS:
            # Success signal so the retry-loop detector resets (issue #28).
            session.record_op_signal(error_code=None, code_size_bytes=code_size_bytes)
        elif update.kind == GRANT_AUTO_DISCOVERED:
            for entity in update.entities:
                session.record_auto_discovered_api(entity)
        elif update.kind == RECORD_INLINE_DISCOVERY:
            # Issue #340: the inlined docs ARE the discovery.
            inline = helpers.inline_discovery_docs(
                list(update.entities), api_index, limit=update.limit)
            record_inline_discovery(session, inline)
        elif update.kind == GRANT_COVERED_BY_INLINE:
            # Issue #340 sibling: an entity whose docs were inlined has been
            # shown to the model, so a resubmit must pass. Granted on the
            # read-only auto-discovery set, NOT validated_apis (#47).
            inline = helpers.inline_discovery_docs(
                list(dict.fromkeys(list(update.entities) + list(update.extra))),
                api_index,
            )
            for entity in helpers.names_covered_by_inline(list(update.entities), inline):
                session.record_auto_discovered_api(entity)
        else:
            raise ValueError(f"unknown session update kind {update.kind!r}")
