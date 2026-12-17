#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tier-1 eval harness: drives the FlexToolsMCP preflight validator chain
DIRECTLY against corpus entries (issue #51), without opening a real
FieldWorks project and without an LLM in the loop.

This runner no longer lists gates: it builds a PreflightRequest and calls the
shared `flextoolsmcp.server.preflight.preflight()` (ADR-0001, #490), the same
entry point validate_only uses, so it cannot drift from the real gate order.
(Resolves TODO(#49).) The first failing outcome, in production order, becomes
the corpus result.

Scope / simplifications (documented, not hidden):
- `api_index` is a small hand-built `_FakeAPIIndex` (a handful of Operations
  classes with a few methods each), not the real generated flexicon index.
  Gates that only activate against a populated index (e.g. the advanced
  casting_index-driven loop in `detect_casting_needs`, or fuzzy accessor
  matching against the FULL real accessor list) are exercised only to the
  extent the fake index models them. Entries that need the real index are
  marked `skip: true` with a reason pointing at the validator unit tests
  that DO use the real index (test_validator_casting_chains.py etc).
- Read-only auto-discovery (issues #47, #80) IS modeled now, via the shared
  `plan_read_only_auto_discovery` helper inside the undiscovered_entity gate:
  a read-only run is only rejected when the entity cannot be auto-resolved
  against the fake index (and the fake session records no prior auto-grant).
  Write runs still require discovery.
- Auto-fix (issue #46) is NOT simulated, including read-only runs that would
  receive casting or typo patches in production. Corpus entries that depend
  on auto-fix (write or read-only) must be `skip: true` with a reason until
  this runner grows that capability; `expect.auto_fixes` is sanity-checked
  to stay 0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Set

from flextoolsmcp.server.preflight import (
    PreflightEnv,
    PreflightRequest,
    StaticHost,
    preflight,
)
from flextoolsmcp.server.preflight.ports import ReadOnlySession


# ---------------------------------------------------------------------------
# Fake API index: a handful of entities/methods, enough to exercise the
# index-aware branches of certify_script_readonly / detect_invalid_project_chains
# without depending on the real generated flexicon index (which may not be
# present in a bare CI checkout).
# ---------------------------------------------------------------------------

class _FakeAPIIndex:
    def __init__(self) -> None:
        self.flexicon: Dict[str, Any] = {
            "entities": {
                "FLExProject": {
                    "properties": [
                        {"name": "LexEntry", "return_type": "LexEntryOperations"},
                        {"name": "POS", "return_type": "POSOperations"},
                        {"name": "Senses", "return_type": "LexSenseOperations"},
                        {"name": "Segments", "return_type": "SegmentOperations"},
                        {"name": "Parser", "return_type": "ParserOperations"},
                    ],
                    "methods": [
                        {"name": "LexiconGetSense"},
                    ],
                },
                "LexEntryOperations": {
                    "methods": [
                        # return_type wording retained for historical parity with
                        # the real index; detect_getall_unsafe_idiom no longer
                        # reads it (cycle-4 reversal: the detector is now
                        # flexlibs_stable-only and index-independent).
                        {"name": "GetAll", "is_mutating": False, "return_type": "EnumerableWrapper[ILexEntry]"},
                        {
                            "name": "GetSenses",
                            "is_mutating": False,
                            "element_type": "ILexSense",
                            "polymorphic": False,
                        },
                        {"name": "GetLexemeForm", "is_mutating": False},
                        {"name": "Create", "is_mutating": True},
                        {"name": "SetLexemeForm", "is_mutating": True},
                        # Issue #306: the real index has Delete; without it the
                        # unknown_method gate would reject corpus 16's guarded
                        # delete as a nonexistent method.
                        {"name": "Delete", "is_mutating": True},
                    ],
                },
                "POSOperations": {
                    "methods": [
                        {"name": "GetAll", "is_mutating": False, "return_type": "EnumerableWrapper[IPartOfSpeech]"},
                        {"name": "GetSyncableProperties", "is_mutating": False},
                        # Issue #38 regression: ApplySyncableProperties is a
                        # real, correctly-indexed mutating method (it used to
                        # be missing from the generated index entirely, which
                        # caused a false invalid_api_chain reject).
                        {"name": "ApplySyncableProperties", "is_mutating": True},
                        {"name": "Create", "is_mutating": True},
                    ],
                },
                "LexSenseOperations": {
                    "methods": [
                        {"name": "GetAll", "is_mutating": False, "return_type": "EnumerableWrapper[ILexSense]"},
                        {"name": "GetGloss", "is_mutating": False},
                        {"name": "SetGloss", "is_mutating": True},
                    ],
                },
                "SegmentOperations": {
                    "methods": [
                        {"name": "GetAll", "is_mutating": False, "return_type": "EnumerableWrapper[ISegment]"},
                        {"name": "IsLabel", "is_mutating": False},
                        {"name": "GetFreeTranslation", "is_mutating": False},
                    ],
                },
                # Issue #306: a known class whose real methods do not include
                # the invented TryWord (corpus issue306_unknown_method_*).
                "ParserOperations": {
                    "methods": [
                        {"name": "ParseWord", "is_mutating": False},
                        {"name": "ParseWordXml", "is_mutating": False},
                        {"name": "TraceWordXml", "is_mutating": False},
                    ],
                },
                "WordformOperations": {
                    "methods": [
                        {"name": "GetAll", "is_mutating": False, "return_type": "EnumerableWrapper[IWfiWordform]"},
                    ],
                },
            }
        }
        # Minimal fake casting_index: `detect_casting_needs`'s advanced,
        # index-driven loop (issue #40 safe-member / operations-alias-arg /
        # cast-alias-satisfies skips) is entirely gated behind a truthy
        # casting_index, independent of what properties it actually lists.
        # Only "CategoryRA" is populated as a property that genuinely
        # requires casting, so this only affects corpus entries that
        # reference CategoryRA -- everything else is unaffected by turning
        # the advanced loop on.
        self.casting_index: Optional[Dict[str, Any]] = {
            "properties": {
                "CategoryRA": {
                    "requires_cast_from": ["ICmObject"],
                    "defined_on": ["IWfiAnalysis"],
                },
            },
            "polymorphic_collections": {},
        }

        # Cycle 6 (QC P2-2 / campaign P2-2): this dict was EMPTY, so
        # `_interface_member_names` (validators.py) returned `set()` for
        # every interface and `detect_interface_attribute_typos` could
        # NEVER fire in this corpus -- Gate 5 above calls it via
        # `compute_casting_decision`, but a real typo (e.g. `ILexDb.
        # EntriesOC`) had nothing to be measured against. Populated here
        # with a SMALL number of REAL interface entities, shaped exactly
        # like `src/flextoolsmcp/index/liblcm/liblcm_api_v11.0.0.json`
        # (property/method dicts keyed by "name", verified against that
        # file, NOT copied wholesale and NOT regenerated -- this file is
        # off-limits to this campaign). `ILexDb.Entries` is real;
        # `EntriesOC` is issue #39's verbatim typo and exists on NEITHER
        # entity below, so the corpus fixture exercising it can actually
        # go red if typo detection breaks (see
        # issue39_typo_ilexdb_entriesoc.yaml and this file's own
        # demonstrated red/green proof in the cycle-6 report).
        self.liblcm: Dict[str, Any] = {
            "entities": {
                "ILexDb": {
                    "properties": [{"name": "Entries"}],
                    "methods": [],
                    "interfaces": [],
                },
                "IWfiAnalysis": {
                    "properties": [{"name": "CategoryRA"}],
                    "methods": [],
                    "interfaces": [],
                },
                "ILexSense": {
                    "properties": [{"name": "Gloss"}],
                    "methods": [],
                    "interfaces": [],
                },
            }
        }
        self.flexlibs_stable: Dict[str, Any] = {"entities": {}}

    def ensure_casting_index_loaded(self) -> None:
        pass


FAKE_API_INDEX = _FakeAPIIndex()


@dataclass
class _FakeSession:
    """Minimal stand-in for server.session.SessionState, satisfying the
    read-only `SessionView` protocol (preflight/ports.py)."""

    validated_apis: Set[str] = field(default_factory=set)
    discovered_apis: Set[str] = field(default_factory=set)
    auto_discovered_apis: Set[str] = field(default_factory=set)

    def get_discovered_apis(self) -> Set[str]:
        return self.discovered_apis

    def was_auto_discovered(self, entity: str) -> bool:
        return entity in self.auto_discovered_apis


# ---------------------------------------------------------------------------
# Result shape
# ---------------------------------------------------------------------------

@dataclass
class PreflightResult:
    outcome: str  # "ok" | "preflight_reject"
    error_code: Optional[str]
    gate: Optional[str]
    detail: str = ""
    # getall-contract SPEC §6 Level 3: non-blocking advisory codes attached
    # to an "ok" outcome (never changes outcome/error_code). Empty for
    # preflight_reject results (the chain returns before the advisory check
    # runs) and for any "ok" result with no flagged GetAll() idiom.
    advisories: list = field(default_factory=list)


def run_preflight_chain(entry: Dict[str, Any]) -> PreflightResult:
    """Run the shared preflight module against one corpus entry.

    `entry` is a parsed corpus YAML dict; see tests/evals/corpus/*.yaml for
    the schema (intent, api_mode, write_enabled, code, session, expect, ...).
    """
    project_name: str = entry.get("project_name", "TestProject")
    # project_name_required is a handler precondition (checked before any
    # code is looked at), not a preflight gate.
    if not project_name:
        return PreflightResult("preflight_reject", "project_name_required", "project_name_required")

    session_cfg = entry.get("session") or {}
    session = ReadOnlySession(
        _FakeSession(
            validated_apis=set(session_cfg.get("validated_apis") or []),
            discovered_apis=set(session_cfg.get("discovered_apis") or []),
            auto_discovered_apis=set(session_cfg.get("auto_discovered_apis") or []),
        )
    )
    request = PreflightRequest(
        code=entry.get("code") or "",
        write_enabled=bool(entry.get("write_enabled", False)),
        api_mode=entry.get("api_mode", "flexicon"),
        skip_module_check=bool(entry.get("skip_module_check", False)),
    )
    host = StaticHost(healthy=not entry.get("force_server_unhealthy", False))
    report = preflight(request, PreflightEnv(FAKE_API_INDEX, session, host))

    first = report.first_reject
    if first is not None:
        # The corpus error_code is the one run_module would answer with: take
        # it from the gate's own rejection instead of a hand-kept map.
        code = report.render_first_reject("eval-op", {}).error_code
        return PreflightResult(
            "preflight_reject",
            code,
            first.gate,
            str(first.check().get("issues", "")),
        )

    # Non-blocking advisories, read off the passing outcomes.
    advisories: list = []
    for outcome in report.outcomes:
        check = outcome.check()
        if outcome.gate == "partial_module_structure" and check.get("advisory"):
            advisories.append("module_scaffold")
        elif outcome.gate == "casting" and "issues" in check:
            advisories.append("casting_warning")
        elif outcome.gate == "getall_unsafe_idiom":
            advisories.append("getall_unsafe_idiom")
    return PreflightResult("ok", None, None, advisories=advisories)
