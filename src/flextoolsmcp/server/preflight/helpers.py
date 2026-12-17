#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pure helpers shared by the preflight gates and by handle_run_module.

The one copy of these helpers: the gates and handle_run_module both use them
from here (execution.py keeps no aliases of them).

Everything here is side-effect free: it reads a session through the
read-only view, an API index passed as a plain value, and parsed code.

The detectors are plain module-level calls (no injectable keyword seams):
the detectors live in validators, and tests drive real code through them.
"""

import ast
from typing import Any, Dict, List, Optional, Set, Tuple

from ..validators import (
    _accessor_to_ops_map,
    annotate_properties_with_casting,
    build_casting_notes,
    detect_atomic_property_iteration,
    detect_casting_needs,
    detect_interface_attribute_typos,
    detect_unknown_operations_methods,
)

# Issue #47: max entities auto-discovered per READ-ONLY run.
AUTO_DISCOVER_CAP = 5


def inline_entity_forms(name: str) -> Set[str]:
    """Accessor <-> ops-class spellings of one entity name (POS <-> POSOperations)."""
    if name.endswith("Operations"):
        return {name, name[: -len("Operations")]}
    return {name, name + "Operations"}


def names_covered_by_inline(names: List[str], inline: Dict[str, Any]) -> List[str]:
    """The subset of ``names`` whose docs ``inline_discovery_docs`` returned.

    ``inline_discovery_docs`` keys its result by the name it found in the
    index, which may be the swapped accessor/ops-class form of the requested
    name, so match on both spellings.
    """
    keys: Set[str] = set()
    for key in inline or {}:
        keys |= inline_entity_forms(key)
    return [n for n in names if inline_entity_forms(n) & keys]


def partial_module_auto_fix_fields(rejection: Dict[str, Any]) -> Dict[str, Any]:
    """Extra partial_module_structure fields for the bare-snippet auto-fix (#334).

    ``auto_fixed_code`` is present only when the rejection leads with it (the
    transform was safe and the code has no unguarded writes); otherwise
    ``auto_fix_unavailable_reason`` says why, so the model is not left
    guessing whether one exists.
    """
    auto_fix = rejection.get("auto_fix") or None
    if not auto_fix:
        return {}
    if auto_fix.get("available") and not rejection.get("also_unprotected_writes"):
        return {
            "auto_fixed_code": auto_fix["code"],
            "auto_fix_kind": "bare_snippet",
            "main_line": auto_fix.get("main_line"),
            "main_line_text": auto_fix.get("main_line_text"),
        }
    reason = auto_fix.get("reason") or (
        "the code also has unguarded writes" if rejection.get("also_unprotected_writes") else ""
    )
    return {"auto_fix_unavailable_reason": reason} if reason else {}


def api_discovery_required_copy(
    session_state: Any,
    *,
    has_inline_discovery: bool,
    inlined_entities: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """User-facing copy for the write-only api_discovery_required gate (#244).

    Read-only runs may auto-discover entities (issue #47) without adding them to
    ``discovered_apis``. The first WRITE run then hits the zero-discovery gate
    with a misleading "No APIs discovered yet" unless we name the auto-grants.

    ``inlined_entities`` (issue #340): the entities whose docs were inlined and
    recorded as discovered by ``session_updates.record_inline_discovery``. When present the
    copy names them and says a resubmit now passes this gate; an
    auto-discovered entity they cover is no longer listed as pending.
    """
    auto = sorted(getattr(session_state, "auto_discovered_apis", None) or [])
    if inlined_entities:
        covered = set(names_covered_by_inline(auto, {n: {} for n in inlined_entities}))
        auto = [a for a in auto if a not in covered]
    auto_joined = ", ".join(auto)

    if auto:
        log_summary = (
            f"Write blocked: auto-discovered but not validated via get_object_api: "
            f"{auto_joined}"
        )
        auto_paragraph = (
            f"During earlier read-only runs, {len(auto)} entit"
            f"{'y was' if len(auto) == 1 else 'ies were'} auto-discovered "
            f"({auto_joined}) — that does not satisfy the write gate. Call "
            f"flextools_get_object_api(object_type=...) for each entity you use "
            f"before resubmitting WRITE code.\n\n"
        )
    else:
        log_summary = (
            "No APIs discovered yet -- call start() / get_object_api() / "
            "search_by_capability() first."
        )
        auto_paragraph = ""

    if has_inline_discovery and inlined_entities:
        inlined_joined = ", ".join(inlined_entities)
        message = (
            "Discovery required before a WRITE run, so I ran get_object_api "
            f"for the entities I detected in your code ({inlined_joined}) -- see "
            "_inline_discovery -- and recorded them as discovered for this "
            "session. Check your calls against these method/property shapes "
            "and resubmit: the same code now passes this gate.\n\n"
        )
        if auto_paragraph:
            message += auto_paragraph
        message += (
            "(Entities not listed above still need get_object_api(object_type='...'); "
            "start(task='...') and search_by_capability(query='...') also work.)"
        )
        hint = (
            "Check your calls against _inline_discovery, then resubmit -- "
            f"{inlined_joined} now count as discovered."
        )
        if auto:
            hint += (
                f" Also validate auto-discovered entities via get_object_api: "
                f"{auto_joined}."
            )
    elif has_inline_discovery:
        message = (
            "Discovery required before a WRITE run, but I ran get_object_api "
            "for the entities I detected in your code -- see _inline_discovery. "
            "Use these method/property shapes and resubmit.\n\n"
        )
        if auto_paragraph:
            message += auto_paragraph
        message += (
            "(You can also call start(task='...'), get_object_api(object_type='...'), "
            "or search_by_capability(query='...') for additional entities.)"
        )
        hint = "Apply the method/property shapes from _inline_discovery and resubmit."
        if auto:
            hint += (
                f" Also validate auto-discovered entities via get_object_api: "
                f"{auto_joined}."
            )
    elif auto:
        message = (
            "No APIs have been validated yet for a WRITE run.\n\n"
            + auto_paragraph
            + "Before running WRITE code, you MUST validate APIs explicitly:\n"
            "1. get_object_api(object_type='...') — required for each Operations entity\n"
            "2. start(task='...') — discovers relevant APIs automatically\n"
            "3. search_by_capability(query='...') — search for APIs by description\n\n"
            "Auto-discovery on read-only runs is intentionally separate from validated "
            "discovery; this prevents using incorrect/hallucinated method names on writes."
        )
        hint = (
            f"Call flextools_get_object_api for the auto-discovered entities: "
            f"{auto_joined}."
        )
    else:
        message = (
            "No APIs have been discovered yet. Before running WRITE code, you "
            "MUST use one of these tools first:\n"
            "1. start(task='...') - discovers relevant APIs automatically\n"
            "2. get_object_api(object_type='...') - get API for specific object\n"
            "3. search_by_capability(query='...') - search for APIs by description\n\n"
            "This prevents using incorrect/hallucinated method names."
        )
        hint = (
            "Call get_object_api() for each object/operation you use "
            "(FLExProject, LexEntryOperations, etc.), then write code using "
            "those discovered APIs."
        )

    return {
        "message": message,
        "hint": hint,
        "log_summary": log_summary,
        "auto_discovered_pending_validation": auto,
    }


def resolve_for_auto_discovery(
    entity_names: List[str],
    api_idx: Any,
) -> List[str]:
    """Filter entity_names to those that qualify for auto-discovery (#47).

    Resolve criterion (all three must hold):
    1. Entity name is a key in the ACTIVE api_mode entity table (flexicon
       entities dict from the loaded index -- NOT a union across modes).
    2. For accessor-form names (not ending in 'Operations'), the name must
       resolve via _accessor_to_ops_map to a SINGLE non-ambiguous result that
       is also a key in the entity table.
    3. Entities that match ONLY via the naive f'{name}Operations' fallback
       (i.e., _accessor_to_ops_map did NOT return a result for this name)
       are REJECTED -- the fallback is known to produce wrong class names for
       most project accessors.

    Returns only the entities that pass all three criteria, preserving order,
    capped at AUTO_DISCOVER_CAP.

    Write isolation: this function never touches session_state directly.
    The caller records qualifying names in auto_discovered_apis (not
    validated_apis) after this function returns.
    """
    if not entity_names or api_idx is None:
        return []

    flexicon = getattr(api_idx, "flexicon", None) or {}
    entities = flexicon.get("entities") or {}
    if not entities:
        return []

    accessor_map = _accessor_to_ops_map(api_idx)  # accessor -> OpsClass (index-derived)

    qualifying: List[str] = []
    for name in entity_names:
        if len(qualifying) >= AUTO_DISCOVER_CAP:
            break

        # An entity that already ends in 'Operations' just needs to be in the table.
        if name.endswith("Operations"):
            if name in entities:
                qualifying.append(name)
            continue

        # Accessor form: MUST resolve via the index-derived map (not the naive fallback).
        # If the accessor is NOT in accessor_map, we cannot safely infer the ops class.
        if name not in accessor_map:
            # Explicitly rejected: naive fallback is not allowed.
            continue

        ops_class = accessor_map[name]
        # The resolved ops class must also be in the entity table.
        if ops_class in entities:
            qualifying.append(ops_class)  # Store canonical ops class name for inline docs

    return qualifying


def plan_read_only_auto_discovery(
    undiscovered: List[str],
    session_state: Any,
    api_idx: Any,
) -> Tuple[List[str], List[str]]:
    """Pure split of undiscovered entities for a READ-ONLY run (#47, #80).

    Returns ``(qualifying, still_undiscovered)``: ``qualifying`` are the
    entities the real run would newly auto-discover now; ``still_undiscovered``
    are those it could not resolve (the real run redirects for them). Entities
    already auto-discovered this session count as satisfied (sticky, #47).

    The stickiness is intentional: once an entity was auto-discovered on a
    prior read run it stays satisfied for every later read run in the session,
    even if the index changes between runs. It is not re-qualified, because
    re-qualifying would break the single-fire contract and could silently
    reopen a write gate for an entity whose docs the user has already seen.

    Side-effect free: reads ``session_state`` and ``api_idx`` only. Both the
    real run (which then records the grants) and validate-only (which must not)
    call this, so they cannot drift on what "would auto-discover" means.
    """
    new_undiscovered = [e for e in undiscovered if not session_state.was_auto_discovered(e)]
    qualifying = resolve_for_auto_discovery(new_undiscovered, api_idx)
    granted = set(qualifying) | {e for e in undiscovered if session_state.was_auto_discovered(e)}
    return qualifying, [e for e in undiscovered if e not in granted]


def has_error_severity_casting_issue(issues: List[Dict[str, Any]]) -> bool:
    """Issue #40 B-1 / #49 B-5: True if ANY casting issue is 'error' severity.

    Shared predicate for the read-only warning-tier downgrade. A
    known-pattern hit (or a genuine attribute typo merged in by
    ``compute_casting_decision``) is 'error'; an index-derived lookup with no
    corroborating known pattern is 'warning'. Only ``compute_casting_decision``
    sets ``has_error_severity`` on the casting check -- do not reimplement the
    severity check at a gate or handler call site, or validate_only and
    run_module will drift apart again (issue #49 B-5).
    """
    return any((i.get("severity") == "error") for i in issues)


def casting_index_from_api(api_index: Any) -> Optional[Dict[str, Any]]:
    """Return the casting index from an API index object, or None."""
    return getattr(api_index, "casting_index", None) if api_index else None


def casting_debug_line(tag: str, issue: Dict[str, Any]) -> str:
    """One debug log line for a casting issue (parsed by diagnostic/render.py)."""
    return (
        f"  {tag}: line={issue.get('line')} property={issue.get('property')} "
        f"pattern={issue.get('pattern', '')[:80]!r}"
    )


def casting_summary_rejected(issue_count: int) -> str:
    return f"Preflight casting: issues={issue_count} (rejected)"


def casting_summary_warning_readonly(issue_count: int) -> str:
    return (
        f"Preflight casting: issues={issue_count} severity=warning "
        "(read-only run) -- proceeding without rejecting (issue #40 B-1)."
    )


def casting_summary_detected(issue_count: int) -> str:
    return f"Preflight casting: issues={issue_count}"


def casting_log_notes(
    issues: List[Dict[str, Any]],
    *,
    summary: str,
    debug_tag: str = "casting",
    max_issues: int = 10,
) -> Tuple[Tuple[str, str], ...]:
    """(level, text) log lines for casting telemetry."""
    notes: List[Tuple[str, str]] = [("info", summary)]
    for issue in issues[:max_issues]:
        notes.append(("debug", casting_debug_line(debug_tag, issue)))
    return tuple(notes)


def log_casting_issues_to_logger(
    logger: Any,
    issues: List[Dict[str, Any]],
    *,
    summary: str,
    debug_tag: str = "casting",
    max_issues: int = 10,
) -> None:
    """Emit the standard casting info/debug block to an operations logger."""
    if not issues:
        return
    logger.info(summary)
    for issue in issues[:max_issues]:
        logger.debug(casting_debug_line(debug_tag, issue))


def detect_casting_needs_compat(
    code: str,
    casting_index: Optional[Dict[str, Any]],
    code_tree: Optional[ast.AST],
    api_idx: Any,
) -> Dict[str, Any]:
    """Issue #121: call `detect_casting_needs` with its optional `api_index`
    param, but ONLY when there is an index to give it.

    Several tests monkeypatch the detector with hand-written 3-positional-arg
    stubs `(code, casting_index, tree)`. Every one of those tests also stubs
    `get_api_index()` to None, so omitting the keyword when `api_idx` is None
    keeps those stubs' arity satisfied while the real path still passes the
    index. Functionally identical either way: the detector's own default for
    that parameter is also None.
    """
    if api_idx is not None:
        return detect_casting_needs(code, casting_index, code_tree, api_index=api_idx)
    return detect_casting_needs(code, casting_index, code_tree)


def compute_casting_decision(
    code: str,
    casting_index: Optional[Dict[str, Any]],
    code_tree: Optional[ast.AST],
    api_idx: Any,
) -> Dict[str, Any]:
    """Issue #39/#40 P1-2: the SINGLE casting-decision pipeline.

    Every caller that needs a casting verdict (the casting gate of preflight,
    and handle_run_module) MUST go through this function instead of calling
    `detect_casting_needs` + `detect_interface_attribute_typos` separately:
    sharing only the has-error predicate but not the inputs is what produced
    the P1-2 false reassurance (validate_only said `passed: True` for code
    run_module hard-rejects).

    Returns the shape of `detect_casting_needs()`, with `casting_issues`
    /`has_casting_issues`/`severity` updated to include any merged-in typo
    issues, plus one key:
      - has_error_severity: bool -- the shared predicate's verdict.
    """
    casting_check = detect_casting_needs_compat(code, casting_index, code_tree, api_idx)
    typo_check = detect_interface_attribute_typos(code_tree, api_idx)
    if typo_check["has_typos"]:
        # Issue #39: a pure attribute typo (e.g. ILexDb.EntriesOC) exists on
        # no interface, so the casting_index lookup silently misses it --
        # merge it into the same casting_issues list/reject path so it can't
        # slip through as a "warning"-tier issue eligible for the read-only
        # downgrade.
        casting_check["casting_issues"] = (
            casting_check.get("casting_issues") or []
        ) + typo_check["issues"]
        casting_check["has_casting_issues"] = True
        casting_check["severity"] = "error"
    # Issue #313 (defense in depth): a casting advisory on a property the code
    # ITERATES as an *OA/*RA atomic is the wrong diagnosis -- the
    # atomic_property_iteration gate owns that line. Drop it here.
    atomic_check = detect_atomic_property_iteration(code, code_tree)
    if atomic_check["has_atomic_iteration"] and casting_check.get("casting_issues"):
        _atomic_keys = {(f["property"], f["line"]) for f in atomic_check["findings"]}
        kept = [
            i for i in casting_check["casting_issues"]
            if (i.get("property"), i.get("line")) not in _atomic_keys
        ]
        if len(kept) != len(casting_check["casting_issues"]):
            casting_check["casting_issues"] = kept
            casting_check["has_casting_issues"] = bool(kept)
            casting_check["severity"] = "error" if kept else "none"
    casting_check["has_error_severity"] = has_error_severity_casting_issue(
        casting_check.get("casting_issues") or []
    )
    return casting_check


def defer_chain_method_issues_to_unknown_method(
    chain_check: Dict[str, Any],
    code_tree: Optional[ast.AST],
    api_idx: Any,
) -> Dict[str, Any]:
    """Drop `kind == "method"` chain issues the unknown_method gate also reports.

    Issue #306: a direct TryWord call on `project.Parser` is both an
    invalid_api_chain method issue (when difflib finds a close-enough name)
    and an unknown_method call, while the aliased `p.TryWord(...)` is only the
    latter. Leaving the shared ones to unknown_method makes the direct and
    aliased forms answer with the same code. Applied AFTER the typo auto-fix
    (issue #46). Issues the unknown_method gate does not cover (accessor
    typos, non-call references) are kept.
    """
    if not chain_check.get("has_invalid"):
        return chain_check
    covered = {
        (i["lineno"], i["method"])
        for i in detect_unknown_operations_methods(code_tree, api_idx).get("issues", [])
    }
    if not covered:
        return chain_check
    kept = [
        i for i in chain_check.get("issues", [])
        if not (i.get("kind") == "method" and (i.get("lineno"), i.get("typo_attr")) in covered)
    ]
    if len(kept) == len(chain_check.get("issues", [])):
        return chain_check
    if not kept:
        return {"has_invalid": False, "issues": []}
    return {
        "has_invalid": any(i.get("blocking", True) for i in kept),
        "issues": kept,
        "suggestion": " ".join(i["suggestion"] for i in kept),
    }


# Issue #306 QC: unknown_method trusts the API index, so a real method that
# is newer than the index is rejected too. Name the recovery: the refresh
# entry points are `python -m flextoolsmcp.refresh` and the
# `flextools-mcp-refresh` console script (pyproject [project.scripts]).
UNKNOWN_METHOD_STALE_INDEX_HINT = (
    "If the method is new in your installed flexicon version, the API index "
    "may be stale: run `python -m flextoolsmcp.refresh` (or "
    "`flextools-mcp-refresh`), restart the MCP server, and re-run."
)

#: The legal raw-LCM unit-of-work path named by the nested_unit_of_work rejection.
RAW_UOW_PATH = 'with project.UndoableOperation("<label>"):'


def inline_discovery_docs(
    entity_names: List[str], api_index: Any, limit: int = 3
) -> Dict[str, Any]:
    """Return get_object_api-like documentation for entities, inlined into a rejection.

    Issue #20 / Issue #29: when the discovery / undiscovered-entity gates fire,
    pull each listed entity straight out of the loaded flexicon index so the
    LLM doesn't have to make a second tool call to learn the method shapes.

    Args:
        entity_names: Entity names to look up (e.g. "SegmentOperations", "LexEntryOperations").
        api_index: The loaded APIIndex; may be None on cold start.
        limit: Max number of entities to inline (avoid bloating the payload).

    Returns:
        Dict keyed by entity name with a compact api-doc shape. Empty dict if
        no entities matched or the index has not been loaded yet.
    """
    if not entity_names or api_index is None:
        return {}
    flexicon = getattr(api_index, "flexicon", None) or {}
    entities = flexicon.get("entities") or {}
    # Issue #48: reuse the same casting-annotation path as get_object_api so the
    # inlined discovery docs carry byte-identical cast guidance.
    try:
        api_index.ensure_casting_index_loaded()
    except Exception:
        pass
    casting_index = getattr(api_index, "casting_index", None)
    inlined: Dict[str, Any] = {}
    for name in entity_names[:limit]:
        entity = entities.get(name)
        # Try the accessor <-> ops-class swap so 'POS' resolves to 'POSOperations'
        # (and vice-versa) when the assistant used the other form in code.
        if entity is None and not name.endswith("Operations"):
            entity = entities.get(name + "Operations")
            if entity is not None:
                name = name + "Operations"
        if entity is None and name.endswith("Operations"):
            short = name[: -len("Operations")]
            entity = entities.get(short)
            if entity is not None:
                name = short
        if entity is None:
            continue
        # Compact shape: methods/properties with name + signature/return_type,
        # capped so the payload stays under ~2KB per entity.
        methods = entity.get("methods", []) or []
        properties = entity.get("properties", []) or []
        method_caps = []
        for m in methods[:30]:
            method_caps.append({
                "name": m.get("name"),
                "signature": m.get("signature") or m.get("python_signature"),
                "summary": (m.get("description") or m.get("docstring") or "")[:160],
                "is_mutating": m.get("is_mutating", False),
            })
        prop_caps = []
        for p in properties[:20]:
            prop_caps.append({
                "name": p.get("name"),
                "return_type": p.get("return_type"),
                "summary": (p.get("description") or "")[:120],
            })
        casting_notes = None
        if casting_index:
            prop_caps, annotated_count = annotate_properties_with_casting(
                prop_caps, casting_index
            )
            casting_notes = build_casting_notes(annotated_count)
        entity_doc = {
            "category": entity.get("category"),
            "namespace": entity.get("namespace"),
            "import_statement": entity.get("import_statement"),
            "methods": method_caps,
            "method_count_total": len(methods),
            "properties": prop_caps,
            "property_count_total": len(properties),
            "note": (
                "Inlined for single-round-trip recovery. For the full surface, "
                f"call flextools_get_object_api(object_type='{name}')."
            ),
        }
        if casting_notes:
            entity_doc["casting_notes"] = casting_notes
        inlined[name] = entity_doc
    return inlined
