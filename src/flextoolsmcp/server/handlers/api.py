"""
API Discovery Handler Module

Provides read-only API discovery tools:
- get_object_api: Get API documentation for specific object types
- search_by_capability: Search for methods by natural language capability
- find_examples: Find code examples for methods
- resolve_property: Resolve pythonic property names to LibLCM equivalents
"""

import heapq
import importlib.util
import re
from collections import deque
from functools import lru_cache
from pathlib import Path
from mcp.types import TextContent
from typing import List, Dict, Any

# Import kernel and config (with fallback for both package and script modes)
try:
    from ..kernel import get_api_index, session_state
    from ..index_payload_safety import index_data_provenance, sanitize_index_entity_block
    from ...response_utils import build_response_with_context, error_response, json_response
    from ..response_keys import (
        # Basic fields
        KEY_STATUS,
        KEY_OBJECT_TYPE, KEY_FOUND, KEY_METHODS, KEY_ENTITY, KEY_NAME, KEY_TYPE,
        KEY_SOURCE, KEY_SIGNATURE, KEY_DESCRIPTION, KEY_CATEGORY, KEY_SCORE,
        KEY_MATCHES, KEY_FLEXICON, KEY_LIBLCM, KEY_FLEXLIBS_STABLE, KEY_FLEXICON_MATCHES,
        KEY_LIBLCM_MATCHES, KEY_FLEXLIBS_STABLE_MATCHES, KEY_DISAMBIGUATION, KEY_QUERY, KEY_RESULTS_COUNT,
        KEY_EXAMPLES, KEY_MESSAGE, KEY_SUMMARY, KEY_METHODS_COUNT, KEY_EXAMPLE,
        # Handler-specific discovery fields
        KEY_SOURCES_SEARCHED, KEY_FALLBACK_USED, KEY_API_MODE, KEY_API_MODE_DESCRIPTION,
        KEY_SEARCH_METHOD, KEY_SEMANTIC_AVAILABLE, KEY_IMPORT_STATEMENT, KEY_IMPORT_REQUIRED,
        KEY_TOTAL_METHODS, KEY_RETURNED_METHODS, KEY_PROPERTIES, KEY_TOTAL_PROPERTIES, KEY_RETURNED_PROPERTIES, KEY_HAS_MORE, KEY_NEXT_OFFSET,
        KEY_SOURCE_FILE, KEY_DETECTED, KEY_AUTO_RESOLVED,
        KEY_SELECTED, KEY_CONFIDENCE, KEY_REASONING, KEY_ALTERNATIVES, KEY_QUESTION,
        KEY_METHOD_NAME, KEY_OPERATION_TYPE, KEY_PYTHONIC_NAME, KEY_KIND, KEY_TARGET_TYPE,
        KEY_IS_MULTISTRING, KEY_EMPTY_VALUE_WARNING, KEY_PROPERTY_NAME, KEY_CONTEXT_ENTITY,
        KEY_LIMIT, KEY_OFFSET, KEY_SUMMARY_ONLY, KEY_NAMESPACE, KEY_INCLUDE_CASTING_INFO, KEY_SUFFIX_GUIDE,
        KEY_USAGE_EXAMPLES, KEY_PYTHONNET_CASTING, KEY_REQUIRES_CAST, KEY_DEFINED_ON,
        KEY_NOT_AVAILABLE_ON, KEY_WARNING, KEY_PATTERN, KEY_FLEXICON_HELPER,
        KEY_AVAILABLE_ON_CONCRETE_TYPES, KEY_POLYMORPHIC_COLLECTION_WARNING,
        KEY_BASE_TYPE, KEY_CONCRETE_TYPES, KEY_UNIQUE_PROPERTIES_BY_TYPE, KEY_CASTING_HINT,
        KEY_PROPERTY_AVAILABILITY_IN_CONTEXT, KEY_HAS_PROPERTY_ON, KEY_MISSING_FROM, KEY_GUIDANCE,
        KEY_CASTING_NOTES, KEY_ACCESS_PATH, KEY_NOT_CMPOSSIBILITY_WARNING,
        KEY_INSTANCE_ATTRIBUTES,
        KEY_COLLECTION_CONTRACT, KEY_HINT,
        KEY_DEPRECATED, KEY_DEPRECATION, KEY_DEPRECATED_MEMBERS, KEY_DEPRECATION_REDIRECTS,
        KEY_RECIPES, KEY_RECIPES_COUNT, KEY_RECIPES_AMBIGUOUS, KEY_RECIPES_HINT,
        KEY_RECOMMENDED_RECIPE,
        KEY_MCP_TOOLS, KEY_ZERO_RESULT_FALLBACK,
        # Operation types
        OP_CREATE, OP_READ, OP_UPDATE, OP_DELETE, OP_ITERATE, OP_SEARCH,
    )
    from ..constants import (
        NOT_CMPOSSIBILITY_NAME_COLLISION as _NOT_CMPOSSIBILITY_NAME_COLLISION,
        not_cmpossibility_warning as _not_cmpossibility_warning_impl,
    )
except (ImportError, ValueError) as _api_kernel_first:
    try:
        from server.kernel import get_api_index, session_state
        from server.index_payload_safety import index_data_provenance, sanitize_index_entity_block
        from server.response_keys import (
            # Basic fields
            KEY_STATUS,
            KEY_OBJECT_TYPE, KEY_FOUND, KEY_METHODS, KEY_ENTITY, KEY_NAME, KEY_TYPE,
            KEY_SOURCE, KEY_SIGNATURE, KEY_DESCRIPTION, KEY_CATEGORY, KEY_SCORE,
            KEY_MATCHES, KEY_FLEXICON, KEY_LIBLCM, KEY_FLEXLIBS_STABLE, KEY_FLEXICON_MATCHES,
            KEY_LIBLCM_MATCHES, KEY_FLEXLIBS_STABLE_MATCHES, KEY_DISAMBIGUATION, KEY_QUERY, KEY_RESULTS_COUNT,
            KEY_EXAMPLES, KEY_MESSAGE, KEY_SUMMARY, KEY_METHODS_COUNT, KEY_EXAMPLE,
            # Handler-specific discovery fields
            KEY_SOURCES_SEARCHED, KEY_FALLBACK_USED, KEY_API_MODE, KEY_API_MODE_DESCRIPTION,
            KEY_SEARCH_METHOD, KEY_SEMANTIC_AVAILABLE, KEY_IMPORT_STATEMENT, KEY_IMPORT_REQUIRED,
            KEY_TOTAL_METHODS, KEY_RETURNED_METHODS, KEY_PROPERTIES, KEY_TOTAL_PROPERTIES, KEY_RETURNED_PROPERTIES, KEY_HAS_MORE, KEY_NEXT_OFFSET,
            KEY_SOURCE_FILE, KEY_DETECTED, KEY_AUTO_RESOLVED,
            KEY_SELECTED, KEY_CONFIDENCE, KEY_REASONING, KEY_ALTERNATIVES, KEY_QUESTION,
            KEY_METHOD_NAME, KEY_OPERATION_TYPE, KEY_PYTHONIC_NAME, KEY_KIND, KEY_TARGET_TYPE,
            KEY_IS_MULTISTRING, KEY_EMPTY_VALUE_WARNING, KEY_PROPERTY_NAME, KEY_CONTEXT_ENTITY,
            KEY_LIMIT, KEY_OFFSET, KEY_SUMMARY_ONLY, KEY_NAMESPACE, KEY_INCLUDE_CASTING_INFO, KEY_SUFFIX_GUIDE,
            KEY_USAGE_EXAMPLES, KEY_PYTHONNET_CASTING, KEY_REQUIRES_CAST, KEY_DEFINED_ON,
            KEY_NOT_AVAILABLE_ON, KEY_WARNING, KEY_PATTERN, KEY_FLEXICON_HELPER,
            KEY_AVAILABLE_ON_CONCRETE_TYPES, KEY_POLYMORPHIC_COLLECTION_WARNING,
            KEY_BASE_TYPE, KEY_CONCRETE_TYPES, KEY_UNIQUE_PROPERTIES_BY_TYPE, KEY_CASTING_HINT,
            KEY_PROPERTY_AVAILABILITY_IN_CONTEXT, KEY_HAS_PROPERTY_ON, KEY_MISSING_FROM, KEY_GUIDANCE,
            KEY_CASTING_NOTES, KEY_ACCESS_PATH, KEY_NOT_CMPOSSIBILITY_WARNING,
            KEY_INSTANCE_ATTRIBUTES,
            KEY_COLLECTION_CONTRACT, KEY_HINT,
            KEY_DEPRECATED, KEY_DEPRECATION, KEY_DEPRECATED_MEMBERS, KEY_DEPRECATION_REDIRECTS,
            KEY_RECIPES, KEY_RECIPES_COUNT, KEY_RECIPES_AMBIGUOUS, KEY_RECIPES_HINT,
            KEY_RECOMMENDED_RECIPE,
            KEY_MCP_TOOLS, KEY_ZERO_RESULT_FALLBACK,
            # Operation types
            OP_CREATE, OP_READ, OP_UPDATE, OP_DELETE, OP_ITERATE, OP_SEARCH,
        )
        from server.constants import (
            NOT_CMPOSSIBILITY_NAME_COLLISION as _NOT_CMPOSSIBILITY_NAME_COLLISION,
            not_cmpossibility_warning as _not_cmpossibility_warning_impl,
        )
    except (ImportError, ValueError) as _api_kernel_second:
        raise _api_kernel_second from _api_kernel_first

try:
    from ...response_utils import build_response_with_context, error_response, json_response
except (ImportError, ValueError) as first_exc:  # noqa: F841
    try:
        from response_utils import build_response_with_context, error_response, json_response
    except (ImportError, ValueError) as second_exc:
        try:
            from server.response_utils import build_response_with_context, error_response, json_response
        except (ImportError, ValueError) as third_exc:
            second_exc.__cause__ = first_exc  # preserve first tier in chain
            raise third_exc from second_exc

try:
    from ... import curated_deprecations
except (ImportError, ValueError) as _curated_first:
    try:
        import curated_deprecations
    except (ImportError, ValueError) as _curated_second:
        raise _curated_second from _curated_first

# Local recipe store (unified-recipes US2): surface prior-session recipes in find_examples.
try:
    from .. import local_recipes
except (ImportError, ValueError) as _local_recipes_first:
    try:
        from server import local_recipes
    except (ImportError, ValueError) as _local_recipes_second:
        raise _local_recipes_second from _local_recipes_first

try:
    from ...flexicon_analyzer import extract_flexicon_top_level_exports_from_init
except (ImportError, ValueError) as _flexicon_exports_first:
    try:
        from flexicon_analyzer import extract_flexicon_top_level_exports_from_init
    except (ImportError, ValueError) as _flexicon_exports_second:
        raise _flexicon_exports_second from _flexicon_exports_first

# Type note: api_index is initialized by server.py before any handlers are called

# Operation type keyword patterns
OPERATION_PATTERNS = {
    OP_CREATE: ["create", "add", "new", "make"],
    OP_READ: ["get", "fetch", "retrieve", "find", "read"],
    OP_UPDATE: ["set", "update", "modify", "change"],
    OP_DELETE: ["delete", "remove", "clear", "erase"],
    OP_ITERATE: ["getall", "list", "iterate", "enumerate"],
    OP_SEARCH: ["find", "search", "query"],
}

# Suffix kind guide (LibLCM property suffixes)
SUFFIX_KIND_GUIDE = {
    "OA": "Owning Atomic - single owned child object",
    "OS": "Owning Sequence - ordered collection of owned objects",
    "OC": "Owning Collection - unordered collection of owned objects",
    "RA": "Reference Atomic - single referenced object",
    "RS": "Reference Sequence - ordered collection of references",
    "RC": "Reference Collection - unordered collection of references"
}

# ============================================================
# Issue #101: types that look like ICmPossibility but are not
# ============================================================
# IMoInflAffixSlot, IMoInflAffixTemplate and IMoInflClass (and their concrete
# implementations) declare base="CmObject" in MasterLCModel.xml and do NOT
# implement ICmPossibility -- their `Name` (MultiUnicode) is each type's OWN
# attribute, a pure name collision with CmPossibility.Name. Code that
# reasonably guesses "this is a POS-owned list, cast to ICmPossibility to
# read .Name" throws `TypeError: object does not implement ICmPossibility`
# at runtime (confirmed against liblcm_api_v11.0.0.json).
#
# Deliberately curated, NOT a structural rule (e.g. "declares an own `Name`
# property and doesn't implement ICmPossibility"): that heuristic
# false-positives on ~76 other CmObject-derived liblcm entities that were
# never mistaken for possibility lists (CmAgent, CmFile, LangProject, ...).
# IMoMorphType is the explicit contrast case: it DOES inherit
# base="CmPossibility" (interfaces includes "ICmPossibility"), so
# ICmPossibility(morphType).Name is correct there and it must stay out of
# this set. Canonical definition lives in server.constants; re-exported here
# for tests and callers that import from handlers.api.
NOT_CMPOSSIBILITY_NAME_COLLISION = _NOT_CMPOSSIBILITY_NAME_COLLISION


def _not_cmpossibility_warning(object_type: str) -> str | None:
    return _not_cmpossibility_warning_impl(object_type)


# API mode configuration
API_MODE_CONFIG = {
    "flexicon": {
        "primary": ["flexicon"],
        "fallback": [],
        "description": "Flexicon (recommended)"
    },
    "flexlibs_stable": {
        "primary": ["flexlibs_stable"],
        "fallback": [],
        "description": "FlexLibs Stable (no auto-fallback; switch to api_mode='all' to also see LibLCM)"
    },
    "liblcm": {
        "primary": ["liblcm"],
        "fallback": [],
        "description": "Pure LibLCM"
    },
    "all": {
        "primary": ["flexicon", "flexlibs_stable", "liblcm"],
        "fallback": [],
        "description": "All sources"
    }
}

# Map of session-mode -> ordered list of (source_name, attr_name, response_key) tuples.
# Used by every read-only handler so a single mode never bleeds another source's
# entities/methods into the response. The "all" mode is the explicit opt-out.
_MODE_SOURCES: Dict[str, list] = {
    "flexicon": [("flexicon", "flexicon", KEY_FLEXICON)],
    "flexlibs_stable": [("flexlibs_stable", "flexlibs_stable", KEY_FLEXLIBS_STABLE)],
    "liblcm": [("liblcm", "liblcm", KEY_LIBLCM)],
    "all": [
        ("flexicon", "flexicon", KEY_FLEXICON),
        ("flexlibs_stable", "flexlibs_stable", KEY_FLEXLIBS_STABLE),
        ("liblcm", "liblcm", KEY_LIBLCM),
    ],
}


def active_sources_for_mode(mode: str) -> list:
    """Return the source tuples that should be visible for a given session mode.

    Each tuple is (source_name, APIIndex attribute, response key). Single-mode
    sessions return one tuple; "all" returns all three. Unknown modes default
    to flexicon to keep wrappers as the safe default surface.
    """
    return _MODE_SOURCES.get(mode, _MODE_SOURCES["flexicon"])


def ensure_active_sources_loaded(api_index, mode: str) -> None:
    """Lazy-load only the index files needed for the active mode."""
    for source_name, _attr, _key in active_sources_for_mode(mode):
        if source_name == "liblcm":
            api_index.ensure_liblcm_loaded()
        elif source_name == "flexlibs_stable":
            api_index.ensure_flexlibs_stable_loaded()


_API_INDEX_UNLOADED_MESSAGE = (
    "API index is not loaded yet; retry after the server finishes startup "
    "or call flextools_refresh_indexes if indexes were never built."
)


def api_index_or_error(tool: str | None = None):
    """Return (api_index, None) or (None, structured error_response)."""
    api_index = get_api_index()
    if not api_index:
        extra: dict[str, Any] = {
            "server_state": "api_index_not_loaded",
            "component": "api_index",
        }
        if tool:
            extra["tool"] = tool
        return None, error_response(
            "server_state_error",
            _API_INDEX_UNLOADED_MESSAGE,
            **extra,
        )
    return api_index, None


# Domain-specific synonyms for query expansion (linguistics terminology)
DOMAIN_SYNONYMS = {
    "noun": "part of speech POS grammatical category",
    "verb": "part of speech POS grammatical category",
    "adjective": "part of speech POS grammatical category",
    "adverb": "part of speech POS grammatical category",
    "pronoun": "part of speech POS grammatical category",
    "preposition": "part of speech POS grammatical category",
    "pos": "part of speech grammatical category",
    "category": "grammatical category part of speech",
    "lemma": "headword citation form lexeme entry",
    "morpheme": "morph allomorph form",
    "affix": "prefix suffix infix circumfix",
    "stem": "root base form",
    "inflection": "inflectional paradigm conjugation declension affix template slot position class chart PCC",
    "template": "affix template inflectional slot position class chart PCC morphological",
    "slot": "affix slot template position class chart PCC",
    "position class": "position class chart PCC affix template inflectional slot",
    "pcc": "PCC position class chart affix template inflectional slot",
    "chart": "chart affix template inflectional position class PCC constituent discourse ConstChart DsChart",
    "discourse": "discourse constituent chart ConstChart DsChart DsDiscourse analysis",
    "derivation": "derivational affix",
    "translation": "gloss definition meaning",
    "meaning": "gloss definition sense",
    "example": "sentence illustration",
    "pronunciation": "phonetic phonology",
    "etymology": "origin history borrowed",
    "domain": "semantic domain category field",
    "usage": "register style sociolinguistic",
}

# Issue #45: canonical-intent map. High-frequency user intents where the
# assistant historically guessed plausible-but-nonexistent accessor/method
# names (e.g. project.LexEntries, LexiconGetSensePartOfSpeech) and burned
# multiple round-trips before landing on the real API. Each entry maps a set
# of normalized intent phrases to the ONE canonical flexicon method that
# satisfies it. When a query contains one of these phrases, the method is
# fetched from the index and PREPENDED to the search results as the top hit
# (the normal keyword/semantic search still runs and its results follow), so
# the correct method is offered on the first try without replacing anything.
#
# Keep entries verified against the flexicon index -- an entry pointing at a
# non-existent method would silently drop out (the loader skips unknown ones).
# Phrases are matched as substrings of the normalized query; list the most
# specific phrases so they win over broader ones.
CANONICAL_INTENTS = [
    # (intent phrases, entity, method)
    (("sense part of speech", "part of speech of sense", "senses part of speech",
      "sense pos", "pos of sense"),
     "LexSenseOperations", "GetPartOfSpeechObject"),
    (("wordform gloss", "word gloss", "gloss of word", "analysis gloss"),
     "WfiGlossOperations", "GetForm"),
    (("sense gloss", "gloss of sense"),
     "LexSenseOperations", "GetGloss"),
    (("sense definition", "definition of sense"),
     "LexSenseOperations", "GetDefinition"),
    (("list texts", "all texts", "get all texts", "iterate texts", "get texts"),
     "TextOperations", "GetAll"),
    (("list entries", "all entries", "get all entries", "iterate entries", "get entries"),
     "LexEntryOperations", "GetAll"),
    (("list wordforms", "all wordforms", "get all wordforms", "get wordforms"),
     "WordformOperations", "GetAll"),
    (("lexeme form", "citation form"),
     "LexEntryOperations", "GetLexemeForm"),
    (("headword",),
     "LexEntryOperations", "GetHeadword"),
]


# Search synonyms for keyword matching
SEARCH_SYNONYMS = {
    "add": ["add", "set", "create", "insert", "append"],
    "set": ["set", "add", "update", "modify", "assign"],
    "get": ["get", "fetch", "retrieve", "find", "read"],
    "delete": ["delete", "remove", "clear", "erase"],
    "remove": ["remove", "delete", "clear"],
    "create": ["create", "add", "new", "make"],
    "update": ["update", "set", "modify", "change"],
    "find": ["find", "search", "get", "lookup", "query"],
    "list": ["list", "getall", "all", "iterate", "enumerate"],
    "gloss": ["gloss", "translation", "meaning"],
    "definition": ["definition", "meaning", "description"],
    "sense": ["sense", "meaning", "definition"],
    "entry": ["entry", "headword", "lexeme", "word"],
    "noun": ["noun", "pos", "partofspeech", "grammatical", "category"],
    "verb": ["verb", "pos", "partofspeech", "grammatical", "category"],
    "adjective": ["adjective", "pos", "partofspeech", "grammatical", "category"],
    "adverb": ["adverb", "pos", "partofspeech", "grammatical", "category"],
    "pos": ["pos", "partofspeech", "grammatical", "category", "speech"],
    "lemma": ["lemma", "headword", "citation", "lexeme"],
    "morpheme": ["morpheme", "morph", "allomorph", "form"],
    "stem": ["stem", "root", "base"],
    "affix": ["affix", "prefix", "suffix", "infix"],
    "template": ["template", "templates", "affix", "slot", "inflectional", "chart", "pcc", "position"],
    "templates": ["template", "templates", "affix", "slot", "inflectional", "chart", "pcc", "position"],
    "slot": ["slot", "slots", "affix", "template", "position", "chart", "pcc"],
    "slots": ["slot", "slots", "affix", "template", "position", "chart", "pcc"],
    "inflectional": ["inflectional", "inflection", "affix", "template", "paradigm", "chart", "pcc"],
    "inflection": ["inflection", "inflectional", "affix", "template", "paradigm", "chart", "pcc"],
    "chart": ["chart", "charts", "affix", "template", "inflectional", "position", "pcc", "constituent", "discourse"],
    "charts": ["chart", "charts", "affix", "template", "inflectional", "position", "pcc", "constituent", "discourse"],
    "pcc": ["pcc", "chart", "position", "affix", "template", "inflectional", "slot"],
    "position": ["position", "class", "chart", "pcc", "affix", "template", "slot"],
    "discourse": ["discourse", "constituent", "chart", "constchart", "dschart", "dsdiscourse"],
    "constituent": ["constituent", "chart", "discourse", "constchart"],
}




# ============================================================
# Helper Functions
# ============================================================

def _matches_operation(name_lower: str, operation_type: str) -> bool:
    """Check if method name matches operation type pattern."""
    if operation_type not in OPERATION_PATTERNS:
        return False
    return any(x in name_lower for x in OPERATION_PATTERNS[operation_type])




def rank_object_matches(partial_name: str, matches: list, api_mode: str) -> dict:
    """Rank partial object type matches by relevance and confidence."""

    if not matches:
        return {KEY_MATCHES: [], KEY_AUTO_RESOLVED: False}

    for match in matches:
        score = 0
        reasons = []

        if match.get(KEY_NAME, "").lower() == partial_name.lower():
            score = 100
            reasons.append("Exact match")

        if match.get(KEY_SOURCE) == api_mode:
            score += 30
            reasons.append(f"Matches session API mode ({api_mode})")

        if "Operations" in match.get(KEY_NAME, "") and api_mode == "flexicon":
            score += 20
            reasons.append("Operations class (Flexicon pattern)")

        if match.get(KEY_CATEGORY) == "lexicon":
            score += 10
            reasons.append("Lexicon is most common domain")

        pos = match.get(KEY_NAME, "").lower().find(partial_name.lower())
        if pos == 0:
            score += 15
            reasons.append("Name starts with search term")

        match[KEY_SCORE] = score
        match[KEY_REASONING] = "; ".join(reasons) if reasons else "Default ranking"
        match[KEY_CONFIDENCE] = "high" if score >= 60 else "medium" if score >= 30 else "low"

    matches.sort(key=lambda x: x.get(KEY_SCORE, 0), reverse=True)

    if not matches:
        return {KEY_MATCHES: [], KEY_AUTO_RESOLVED: False}

    top = matches[0]
    auto_resolve = len(matches) == 1 or (top.get(KEY_SCORE, 0) - matches[1].get(KEY_SCORE, 0) >= 30)

    return {
        KEY_AUTO_RESOLVED: auto_resolve,
        KEY_SELECTED: top.get(KEY_NAME) if auto_resolve else None,
        KEY_CONFIDENCE: top.get(KEY_CONFIDENCE),
        KEY_REASONING: top.get(KEY_REASONING),
        KEY_MATCHES: matches[:5],
        "needs_clarification": not auto_resolve
    }


@lru_cache(maxsize=1)
def _flexicon_top_level_exports() -> frozenset[str] | None:
    """Parse flexicon/__init__.py for re-exported names (no flexicon import)."""
    try:
        spec = importlib.util.find_spec("flexicon")
        if spec and spec.origin:
            exports = extract_flexicon_top_level_exports_from_init(Path(spec.origin))
            if exports:
                return exports
    except Exception:
        pass
    return None


def _flexicon_deep_import_line(namespace: str, entity_name: str) -> str:
    """Import line using the indexed flexicon.code.* module path."""
    if namespace.startswith("flexicon."):
        return f"from {namespace} import {entity_name}"
    return f"from flexicon import {entity_name}"


def _entity_top_level_importable(
    entity_name: str,
    entity: dict | None,
    exports: frozenset[str] | None,
) -> bool | None:
    """True/False when known; None when the export surface is unavailable."""
    if entity and "top_level_importable" in entity:
        return bool(entity["top_level_importable"])
    if exports is not None:
        return entity_name in exports
    return None


def _entity_access_path(library: str, entity_name: str, entity: dict | None) -> str | None:
    """``project.<Accessor>`` for a flexicon Operations class, or None.

    The entity's recorded ``access_path`` (issue #100, generator facade scan)
    wins. Issue #304: when it is missing -- the shipped 4.12.0 index records
    it for 63 of 125 entities, including ``WordformOperations`` (flexicon
    #573 closed that gap; 4.11.0 had it for 62 of 122, never for
    ``WordformOperations``, whose accessor is documented under an import
    alias (``WfiWordformOperations``)) -- derive it from FLExProject's
    property return types through the same alias-resolving map the
    preflight gates use, so search / get_object_api teach
    ``project.Wordforms`` instead of an import that weak models then
    misuse as ``project.WordformOperations``.
    """
    if entity:
        recorded = entity.get(KEY_ACCESS_PATH)
        if recorded:
            return recorded
    if library != "flexicon" or not entity_name.endswith("Operations"):
        return None
    try:
        try:
            from ..validators import _accessor_to_ops_map
        except (ImportError, ValueError) as first_exc:
            try:
                from server.validators import _accessor_to_ops_map
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
        accessor_to_ops = _accessor_to_ops_map(get_api_index())
    except (ImportError, ValueError):
        raise
    except Exception:
        return None
    for accessor, ops in sorted(accessor_to_ops.items()):
        if ops == entity_name:
            return f"project.{accessor}"
    return None


def _build_entity_import(library: str, entity_name: str, namespace: str = "",
                          entity: dict | None = None) -> str:
    """Ready-to-paste access line for a result row.

    liblcm uses the recorded LCM namespace (SIL.LCModel.*); empty string if
    that's missing. flexicon / flexlibs_stable default to the runtime-correct
    top-level import form, ignoring the recorded deep package path (e.g.
    `flexicon.code.System.CheckOperations`) -- IronPython interop wants
    `from flexicon import CheckOperations`.

    Issue #100: some flexicon Operations classes (e.g. MSAOperations) are
    reachable ONLY via a `FLExProject` facade property and are NOT re-exported
    at flexicon's package top level, so the plain import line above raises
    ImportError at runtime even though the class is real and documented. When
    the entity dict carries `access_path` (set by the generator's facade scan,
    flexicon_analyzer.py's `_extract_facade_access_paths`), advertise that
    instead -- it's always valid once a `project` instance exists, regardless
    of whether a direct import would also happen to work. Entities without
    the key (including every entity in an index generated before this fix)
    fall through unchanged to the import-line behavior above.
    """
    access_path = _entity_access_path(library, entity_name, entity)
    if access_path:
        return access_path
    if library == "liblcm":
        return f"from {namespace} import {entity_name}" if namespace else ""

    if library in ("flexicon", "flexlibs_stable"):
        exports = _flexicon_top_level_exports() if library == "flexicon" else None
        top_level = _entity_top_level_importable(entity_name, entity, exports)
        ns = (entity or {}).get(KEY_NAMESPACE) or namespace
        if top_level is False or (
            top_level is None
            and exports is not None
            and entity_name not in exports
            and ns.startswith("flexicon.code.")
        ):
            if ns:
                return _flexicon_deep_import_line(ns, entity_name)

    return f"from {library} import {entity_name}"


_CANONICAL_INTENT_SCORE = 1000  # sort above any keyword/semantic score


def _match_canonical_intents(query: str, flexicon_index: dict | None) -> list:
    """Return canonical top-result rows for high-frequency intents (issue #45).

    Normalizes the query (lowercase, punctuation -> spaces, collapsed spaces)
    and, for each CANONICAL_INTENTS entry whose phrase is a substring, fetches
    the named method from the flexicon index and builds a result row shaped
    like search_source()'s output. Entries whose method isn't in the index are
    skipped (defensive against index churn). De-duplicated by entity.method so
    a query matching two phrase groups pointing at the same method yields one
    row.
    """
    if not flexicon_index:
        return []
    norm = re.sub(r"[^a-z0-9]+", " ", query.lower()).strip()
    if not norm:
        return []
    entities = flexicon_index.get("entities", {})
    rows = []
    seen = set()
    for phrases, entity_name, method_name in CANONICAL_INTENTS:
        if not any(p in norm for p in phrases):
            continue
        key = f"{entity_name}.{method_name}"
        if key in seen:
            continue
        entity = entities.get(entity_name)
        if not entity:
            continue
        method = next(
            (m for m in entity.get(KEY_METHODS, []) if m.get(KEY_NAME) == method_name),
            None,
        )
        if not method:
            continue
        seen.add(key)
        namespace = entity.get("namespace", "") or ""
        access_path = _entity_access_path("flexicon", entity_name, entity)  # #304
        access_fields = {KEY_ACCESS_PATH: access_path} if access_path else {}
        rows.append({
            KEY_SCORE: _CANONICAL_INTENT_SCORE,
            KEY_SOURCE: "flexicon",
            KEY_ENTITY: entity_name,
            KEY_NAMESPACE: namespace,
            KEY_IMPORT_STATEMENT: _build_entity_import("flexicon", entity_name, namespace, entity),
            **access_fields,
            KEY_NAME: method_name,
            KEY_TYPE: "method",
            KEY_SIGNATURE: method.get(KEY_SIGNATURE),
            KEY_DESCRIPTION: method.get(KEY_SUMMARY, method.get(KEY_DESCRIPTION, ""))[:150],
            KEY_CATEGORY: entity.get(KEY_CATEGORY, "general"),
            "canonical_intent": True,
        })
    return rows


# ============================================================
# Inheritance resolution (issue #86, CP2 -- specs/inheritance-resolution/SPEC.md)
#
# DEC-2 scope gate: this cycle merges ancestor members ONLY for LibLCM
# interface entities (name starts with "I" AND entity["type"] == "interface").
# Explore found 2214 colliding (entity, property) pairs across 250 entities,
# ALL class-side, 0 interface-side (cycle1-explore.md Sec.3) -- some are real
# semantic overrides (e.g. BackupFileSettings.BackupTime can_write:true vs.
# IBackupSettings.BackupTime can_write:false). Class-side merging needs an
# override-semantics policy that is a follow-up ticket, not CP2.
# ============================================================

# Additive-only response fields for this feature (DEC-3). Not added to
# response_keys.py: this cycle's file scope is restricted to this module
# (see specs/inheritance-resolution/SPEC.md CP2 dispatch prompt).
KEY_INHERITED_FROM = "inherited_from"
KEY_TOTAL_METHODS_INCLUDING_INHERITED = "total_methods_including_inherited"
KEY_TOTAL_PROPERTIES_INCLUDING_INHERITED = "total_properties_including_inherited"

# T2.1: memoized per (cache_token, entity_name). ``cache_token`` is
# ``APIIndex.liblcm_entities_epoch``, bumped on each LibLCM load/reload
# (issue #150); tests may omit it and fall back to ``id(entities_index)``.
# Avoids re-walking ancestry (max depth 6, avg 1.33, max ancestor set 14
# -- cycle1-explore.md Sec.4) on every request.
_INHERITED_MEMBERS_CACHE: Dict[tuple, Dict[str, list]] = {}


def clear_inherited_members_cache() -> None:
    """Drop memoized LibLCM inheritance walks (issue #150).

    Called when the LibLCM entities index is loaded or reloaded in-process so
    a recycled ``id(entities)`` cannot serve stale ancestor members.
    """
    _INHERITED_MEMBERS_CACHE.clear()


def _direct_ancestors(entity: dict) -> list:
    """`interfaces` UNION `base_classes` for one entity -- one walk step.

    `interfaces` (liblcm_extractor.py:698, .NET `GetInterfaces()`) is already
    the full transitive interface closure; `base_classes` (line 695-696,
    `t.BaseType`) is one level only, so recursing over this union is what
    extends class-inheritance chains beyond a single hop.
    """
    return list(entity.get("interfaces", []) or []) + list(entity.get("base_classes", []) or [])


def _is_interface_entity(entity_name: str, entity: dict | None) -> bool:
    """DEC-2 scope gate: True only for `I*`-named LibLCM interface entities.

    The name-prefix check mirrors the spec's literal wording ("entities
    whose name starts with 'I'"); the `type == "interface"` check guards
    against non-interface names that happen to start with "I" (e.g.
    flexicon's `InflectionFeatureOperations`, whose `base_classes` are
    flexicon mixins unrelated to LibLCM ancestry).
    """
    if not entity_name or not entity_name.startswith("I") or entity is None:
        return False
    return entity.get(KEY_TYPE) == "interface"


def collect_inherited_members(
    entity_name: str,
    index: dict,
    *,
    cache_token: int | None = None,
) -> Dict[str, list]:
    """T2.1: walk `entity_name`'s ancestry in `index` (an ``entities``
    mapping, e.g. ``api_index.liblcm["entities"]``) and return ancestor-only
    members.

    Returns ``{"properties": [...], "methods": [...]}``. Every returned
    member is a shallow copy of the ancestor's declaration with an added
    ``inherited_from`` key naming the ancestor entity it came from.
    `entity_name`'s own members are never included here -- callers merge
    them in separately, "child wins" (DEC-2): a member already declared on
    `entity_name` itself, or already claimed by a closer ancestor (BFS
    order -- direct ancestors are visited before their own ancestors), is
    skipped.

    Cycle-guarded via a `visited` set: the `interfaces`/`base_classes` graphs
    are not expected to cycle, but a malformed or hand-authored index (e.g.
    in tests) must not hang the process. Memoized at module scope.
    """
    # Issue #150: ``id(index)`` alone is unsafe after GC reuses addresses across
    # reloads; callers pass ``cache_token`` (APIIndex.liblcm_entities_epoch).
    cache_key = (
        cache_token if cache_token is not None else id(index),
        entity_name,
    )
    cached = _INHERITED_MEMBERS_CACHE.get(cache_key)
    if cached is not None:
        return cached

    entity = (index or {}).get(entity_name)
    if not entity:
        result: Dict[str, list] = {KEY_PROPERTIES: [], KEY_METHODS: []}
        _INHERITED_MEMBERS_CACHE[cache_key] = result
        return result

    own_property_names = {p[KEY_NAME] for p in entity.get(KEY_PROPERTIES, []) or [] if p.get(KEY_NAME)}
    own_method_names = {m[KEY_NAME] for m in entity.get(KEY_METHODS, []) or [] if m.get(KEY_NAME)}

    merged_properties: Dict[str, dict] = {}
    merged_methods: Dict[str, dict] = {}
    visited = {entity_name}
    queue = deque(_direct_ancestors(entity))

    while queue:
        ancestor_name = queue.popleft()
        if ancestor_name in visited:
            continue
        visited.add(ancestor_name)
        ancestor = index.get(ancestor_name)
        if not ancestor:
            continue

        for p in ancestor.get(KEY_PROPERTIES, []) or []:
            pname = p.get(KEY_NAME)
            if not pname or pname in own_property_names or pname in merged_properties:
                continue
            tagged = dict(p)
            tagged[KEY_INHERITED_FROM] = ancestor_name
            merged_properties[pname] = tagged

        for m in ancestor.get(KEY_METHODS, []) or []:
            mname = m.get(KEY_NAME)
            if not mname or mname in own_method_names or mname in merged_methods:
                continue
            tagged = dict(m)
            tagged[KEY_INHERITED_FROM] = ancestor_name
            merged_methods[mname] = tagged

        queue.extend(_direct_ancestors(ancestor))

    result = {
        KEY_PROPERTIES: list(merged_properties.values()),
        KEY_METHODS: list(merged_methods.values()),
    }
    _INHERITED_MEMBERS_CACHE[cache_key] = result
    return result


def _ancestor_entity_names(entity_name: str, index: dict) -> list:
    """BFS-ordered ancestor entity names for `entity_name` (interfaces UNION
    base_classes, transitive), excluding `entity_name` itself.

    Used by `resolve_pythonic_property`'s ancestor-aware fallback (T2.4),
    which needs candidate ancestor *names* to probe the suffix index with,
    rather than merged member dicts. Shares the cycle guard with
    `collect_inherited_members` but is not memoized separately -- it is only
    reached on the cache-miss fallback path (exact match already failed).
    """
    entity = (index or {}).get(entity_name)
    if not entity:
        return []
    visited = {entity_name}
    order: list = []
    queue = deque(_direct_ancestors(entity))
    while queue:
        ancestor_name = queue.popleft()
        if ancestor_name in visited:
            continue
        visited.add(ancestor_name)
        order.append(ancestor_name)
        ancestor = index.get(ancestor_name)
        if not ancestor:
            continue
        queue.extend(_direct_ancestors(ancestor))
    return order


# ============================================================
# Curated deprecations (curated_deprecations.py)
# ============================================================

_DEPRECATED_PREFIX = "DEPRECATED (see deprecation): "


def _member_deprecation(member: dict, entity_name: str, library: str) -> dict | None:
    """Deprecation record for an index member row, or None.

    Prefers the annotation the overlay put on the index row; falls back to
    the curated table so a row from an index loaded some other way (tests,
    an un-overlaid dict) is still caught.
    """
    if not isinstance(member, dict):
        return None
    if member.get(KEY_DEPRECATED) and isinstance(member.get(KEY_DEPRECATION), dict):
        return member[KEY_DEPRECATION]
    owner = member.get(KEY_INHERITED_FROM) or entity_name
    return curated_deprecations.lookup_member(member.get(KEY_NAME), owner, library)


def _flag_deprecated_row(row: dict, deprecation: dict) -> dict:
    """Mark a rendered row deprecated (in place) and prefix its description."""
    row[KEY_DEPRECATED] = True
    row[KEY_DEPRECATION] = deprecation
    desc = row.get(KEY_DESCRIPTION) or ""
    if not desc.startswith(_DEPRECATED_PREFIX):
        row[KEY_DESCRIPTION] = _DEPRECATED_PREFIX + desc
    return row


def _deprecation_redirects(query: str | None, rows: list) -> list:
    """Unique deprecation records relevant to a query and/or flagged rows."""
    seen = set()
    out = []
    for dep in [r.get(KEY_DEPRECATION) for r in rows if r.get(KEY_DEPRECATED)] + curated_deprecations.match_intent(query):
        if isinstance(dep, dict) and dep.get("id") not in seen:
            seen.add(dep.get("id"))
            out.append(dep)
    return out


def _demote_deprecated_results(results: list) -> list:
    """Flag deprecated search rows and move them below every other row.

    Deprecated rows are kept (so a query naming the member explains why it
    is refused) but never outrank a working API.
    """
    live, dead = [], []
    for r in results:
        dep = curated_deprecations.lookup_member(r.get(KEY_NAME), r.get(KEY_ENTITY), r.get(KEY_SOURCE))
        if dep is None and r.get(KEY_SOURCE) not in ("flexicon", "liblcm", "flexlibs_stable"):
            dep = curated_deprecations.lookup_member(r.get(KEY_NAME), r.get(KEY_ENTITY))
        if dep is not None:
            dead.append(_flag_deprecated_row(r, dep))
        else:
            live.append(r)
    return live + dead


def paginate_entity(entity: dict, summary_only: bool, method_filter: str, limit: int, offset: int, object_type: str = "", library: str = "flexicon", casting_index: dict | None = None, entities_index: dict | None = None, inherited_members_cache_token: int | None = None, api_index: Any = None) -> dict:
    """Apply pagination and filtering to an entity's methods and properties.

    Issue #48: when a ``casting_index`` is supplied, per-property casting
    requirements are joined into the returned properties (and a top-level
    ``casting_notes`` counter is added) so the model writes cast-correct code
    from the discovery response instead of learning it via a rejection.

    Issue #86 / CP2 (T2.2/T2.3): when ``entities_index`` is supplied (the
    library's full ``entities`` mapping) AND ``entity``/``object_type`` is a
    LibLCM interface (DEC-2 scope gate, see ``_is_interface_entity``),
    ancestor properties/methods are merged in here -- before filtering,
    totals, and offset/limit slicing -- so those stay consistent with the
    returned candidate list, and each merged member is tagged
    ``inherited_from``. ``total_methods``/``total_properties`` stay
    byte-identical (own-only, DEC-3); ``total_methods_including_inherited``/
    ``total_properties_including_inherited`` report the combined count, and
    ``has_more``/``next_offset`` are computed against the combined method
    total so pagination does not under-report remaining pages once merged
    members are in the candidate list. Entities outside the scope gate (no
    ``entities_index``, non-interface, or non-liblcm ``library``) are
    unaffected -- this whole block is then a no-op and output is unchanged.
    """
    try:
        from ..constants import OPERATIONS_CLASSES, KNOWN_OPERATIONS
    except (ImportError, ValueError) as first_exc:
        try:
            from server.constants import OPERATIONS_CLASSES, KNOWN_OPERATIONS
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc

    result = {
        KEY_CATEGORY: entity.get(KEY_CATEGORY),
        KEY_SUMMARY: entity.get(KEY_SUMMARY, ""),
        KEY_SOURCE_FILE: entity.get(KEY_SOURCE_FILE, ""),
    }

    # Issue #100: get_object_api builds its own result dict rather than
    # passing the raw entity through, so a new entity-level key must be
    # explicitly carried here or it silently never surfaces via this tool
    # (unlike search_by_capability/find_examples/resolve_type, which read
    # `entity` directly via _build_entity_import). Absent when the index
    # predates the facade scan -- entity.get() then returns None and the key
    # is simply omitted below.
    access_path = _entity_access_path(library, object_type, entity)
    if access_path:
        result[KEY_ACCESS_PATH] = access_path

    # Issue #101: read-path warning for the 3 curated CmObject-derived types
    # whose own `Name` collides in name (not inheritance) with
    # ICmPossibility.Name. Pure lookup against a hard-coded, deliberately
    # narrow set -- see NOT_CMPOSSIBILITY_NAME_COLLISION's docstring for why
    # this must not become a structural heuristic. Needs no index
    # regeneration since it derives entirely from `object_type`, not from any
    # entity field.
    not_cmpossibility_warning = _not_cmpossibility_warning(object_type)
    if not_cmpossibility_warning:
        result[KEY_NOT_CMPOSSIBILITY_WARNING] = not_cmpossibility_warning

    # Cycle-7 CP-D D-3 triage (wording corrected cycle 9, P1-1): this
    # unconditionally advertises a by-name import for every object_type in
    # OPERATIONS_CLASSES, without consulting `access_path` (the issue #100
    # facade truth just computed above at `result[KEY_ACCESS_PATH]`) the way
    # `_build_entity_import`'s other call sites do. That was flagged as a
    # potential 8th import-advertising gap -- but it is a confirmed NO-OP
    # today: every current OPERATIONS_CLASSES/KNOWN_OPERATIONS member
    # (43/43, checked at runtime against the installed flexicon package, not
    # by reading names) is genuinely top-level importable, so
    # `from {library} import {object_type}` is never wrong here. 42 of the
    # 43 additionally have a facade access_path (e.g. LexEntryOperations ->
    # project.LexEntry) but remain top-level importable too -- having BOTH
    # is normal (see flexicon_analyzer.py's `_extract_facade_access_paths`
    # docstring).
    #
    # The hazard this branch is exposed to is real and larger than the
    # original triage stated: of ALL 64 flexicon `*Operations` classes (not
    # just the 43 in KNOWN_OPERATIONS), 13 are facade-only (no top-level
    # import at all -- e.g. MSAOperations, reachable only via
    # `project.MSA`) and 8 more are unreachable by either route (measured
    # against flexicon 4.5.2 with `_extract_facade_access_paths`; see
    # cycle8-qc.md P1-1). None of those 21 classes is in KNOWN_OPERATIONS
    # today, which is why the branch is a no-op -- but the safety margin is
    # "0 of 21 hazardous classes are enrolled", not "there is exactly one
    # hazardous class and it happens to be excluded".
    # TestKnownOperationsImportInvariant in tests/test_issue100_access_path.py
    # now pins the invariant against the real facade-only set (computed
    # live, not a single hardcoded name): if KNOWN_OPERATIONS ever gains ANY
    # facade-only or unreachable member, that test fails and this branch
    # then needs the access_path-aware fix that was deferred here (see
    # specs/swahili-audit-2026-09/reviews/cycle7-programmer-p2.md).
    is_operations_class = object_type in OPERATIONS_CLASSES
    if is_operations_class:
        # Issue #100 (deferred cycle-7): honor facade `access_path` the same way
        # search/resolve paths do via `_build_entity_import`, so a class that is
        # only reachable as `project.MSA` never gets a broken
        # `from flexicon import MSAOperations` line if it ever lands in
        # KNOWN_OPERATIONS. For the 42 dual-access classes, `access_path` is
        # the runtime idiom flexicon's own docs teach (`project.LexEntry.*`).
        namespace = entity.get(KEY_NAMESPACE, "") or ""
        import_line = _build_entity_import(
            library, object_type, namespace, entity
        )
        if import_line:
            result[KEY_IMPORT_STATEMENT] = import_line
            result[KEY_IMPORT_REQUIRED] = True

    inherited_methods: list = []
    inherited_properties: list = []
    if library == "liblcm" and entities_index is not None and _is_interface_entity(object_type, entity):
        inherited = collect_inherited_members(
            object_type,
            entities_index,
            cache_token=inherited_members_cache_token,
        )
        inherited_methods = inherited[KEY_METHODS]
        inherited_properties = inherited[KEY_PROPERTIES]

    methods = entity.get(KEY_METHODS, [])
    own_method_count = len(methods)
    methods = methods + inherited_methods
    methods_all = methods

    if method_filter:
        filter_lower = method_filter.lower()
        filtered_methods = [
            (i, m) for i, m in enumerate(methods) if filter_lower in m.get(KEY_NAME, "").lower()
        ]
        total_methods = sum(1 for i, _m in filtered_methods if i < own_method_count)
        total_methods_including_inherited = len(filtered_methods)
        methods = [m for _i, m in filtered_methods]
    else:
        total_methods = own_method_count
        total_methods_including_inherited = len(methods)

    result[KEY_TOTAL_METHODS] = total_methods
    result[KEY_TOTAL_METHODS_INCLUDING_INHERITED] = total_methods_including_inherited

    methods = methods[offset:offset + limit]

    # Operations classes are flat namespaces with many methods; default to a
    # thin index unless the caller has narrowed with method_filter or
    # explicitly opted into full bodies via summary_only=False AND a filter.
    force_thin = is_operations_class and not method_filter

    if summary_only or force_thin:
        thin_methods = []
        for m in methods:
            row = {
                KEY_NAME: m.get(KEY_NAME),
                KEY_SIGNATURE: m.get(KEY_SIGNATURE, ""),
                KEY_DESCRIPTION: (m.get(KEY_SUMMARY) or m.get(KEY_DESCRIPTION, "") or "").split("\n")[0][:120],
            }
            if KEY_INHERITED_FROM in m:
                row[KEY_INHERITED_FROM] = m[KEY_INHERITED_FROM]
            # Issue #124: surface per-GetAll collection contract in the thin
            # index so models see it without opening the wrap_enumerable doc blob.
            if m.get(KEY_NAME) == "GetAll" and m.get(KEY_COLLECTION_CONTRACT):
                row[KEY_COLLECTION_CONTRACT] = m[KEY_COLLECTION_CONTRACT]
            _dep = _member_deprecation(m, object_type, library)
            if _dep is not None:
                _flag_deprecated_row(row, _dep)
            thin_methods.append(row)
        result[KEY_METHODS] = thin_methods
        if force_thin:
            result[KEY_HINT] = (
                f"{object_type} is an Operations namespace; only method index returned. "
                f"Call get_object_api with method_filter='<name>' for full signature, params, and examples."
            )
    else:
        result[KEY_METHODS] = methods

    result[KEY_RETURNED_METHODS] = len(result[KEY_METHODS])
    methods_has_more = (offset + limit) < total_methods_including_inherited

    properties = list(entity.get(KEY_PROPERTIES, []))

    if object_type == "FLExProject":
        existing = {p.get(KEY_NAME) for p in properties if p.get(KEY_NAME)}
        for op in KNOWN_OPERATIONS:
            if not op.endswith("Operations"):
                continue
            accessor = op[: -len("Operations")]
            if accessor in existing:
                continue
            properties.append({
                KEY_NAME: accessor,
                KEY_DESCRIPTION: f"Access to {op} (legacy accessor; prefer real FLExProject property if one exists).",
                KEY_TARGET_TYPE: op,
                "is_property": True,
            })
            existing.add(accessor)

    own_property_count = len(properties)
    properties = properties + inherited_properties
    properties_all = properties

    if method_filter:
        filter_lower = method_filter.lower()
        filtered_properties = [
            (i, p) for i, p in enumerate(properties) if filter_lower in p.get(KEY_NAME, "").lower()
        ]
        total_properties = sum(1 for i, _p in filtered_properties if i < own_property_count)
        total_properties_including_inherited = len(filtered_properties)
        properties = [p for _i, p in filtered_properties]
    else:
        total_properties = own_property_count
        total_properties_including_inherited = len(properties)

    result[KEY_TOTAL_PROPERTIES] = total_properties
    result[KEY_TOTAL_PROPERTIES_INCLUDING_INHERITED] = total_properties_including_inherited

    # T2.3: has_more/next_offset is a single top-level pair covering BOTH
    # lists (methods and properties share one offset/limit window). Before
    # this fix it was computed from methods alone (explore.md Sec.2's
    # "coherence bug merged members will amplify") -- an interface with few
    # inherited methods but many inherited properties (e.g. IFsClosedValue:
    # 14 combined methods vs. 31 combined properties) would silently stop
    # signaling has_more once the method total was exhausted, even though
    # more properties remained. Combined via OR against each list's own
    # (own+inherited) total so neither dimension under-reports.
    properties_has_more = (offset + limit) < total_properties_including_inherited
    result[KEY_HAS_MORE] = methods_has_more or properties_has_more
    if result[KEY_HAS_MORE]:
        result[KEY_NEXT_OFFSET] = offset + limit

    properties = properties[offset:offset + limit]

    if summary_only:
        thin_properties = []
        for p in properties:
            row = {
                KEY_NAME: p.get(KEY_NAME),
                KEY_DESCRIPTION: (p.get(KEY_DESCRIPTION, "") or "")[:120],
            }
            if KEY_INHERITED_FROM in p:
                row[KEY_INHERITED_FROM] = p[KEY_INHERITED_FROM]
            _dep = _member_deprecation(p, object_type, library)
            if _dep is not None:
                _flag_deprecated_row(row, _dep)
            thin_properties.append(row)
        result[KEY_PROPERTIES] = thin_properties
    else:
        result[KEY_PROPERTIES] = properties

    # Issue #48: join casting metadata onto the returned properties. Only fires
    # for properties present in the casting index; entities with none come back
    # byte-identical. summary_only keeps just the top-level counter (respects #11).
    if casting_index:
        try:
            from ..validators import annotate_properties_with_casting, build_casting_notes
        except (ImportError, ValueError) as first_exc:
            try:
                from server.validators import annotate_properties_with_casting, build_casting_notes
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
        annotated, annotated_count = annotate_properties_with_casting(
            result[KEY_PROPERTIES], casting_index, summary_only=summary_only
        )
        result[KEY_PROPERTIES] = annotated
        notes = build_casting_notes(annotated_count)
        if notes:
            result[KEY_CASTING_NOTES] = notes

    result[KEY_RETURNED_PROPERTIES] = len(result[KEY_PROPERTIES])

    # Curated deprecations: summarize over the WHOLE entity (not just this
    # page) so a deprecated member is flagged even when paginated away, and
    # flag full (non-thin) rows too. Full rows are copied before flagging --
    # they are the shared index dicts.
    deprecated_members = []
    for kind_key, all_members in ((KEY_METHODS, methods_all), (KEY_PROPERTIES, properties_all)):
        for m in all_members:
            dep = _member_deprecation(m, object_type, library)
            if dep is not None:
                deprecated_members.append({
                    KEY_NAME: m.get(KEY_NAME),
                    KEY_KIND: "method" if kind_key == KEY_METHODS else "property",
                    "note": dep.get("note"),
                    "replacement_paths": dep.get("replacement_paths", []),
                    "replacement_owner": dep.get("replacement_owner"),
                })
    if deprecated_members:
        result[KEY_DEPRECATED_MEMBERS] = deprecated_members
        for kind_key in (KEY_METHODS, KEY_PROPERTIES):
            rows = []
            for row in result.get(kind_key, []):
                dep = _member_deprecation(row, object_type, library)
                if dep is not None:
                    row = _flag_deprecated_row(dict(row), dep)
                rows.append(row)
            result[kind_key] = rows

    # Issue #256: lifecycle-assigned instance attrs (e.g. FLExProject.lp /
    # lexDB set in OpenProject()) are indexed separately from @property
    # Operations facades and must be copied through explicitly here.
    instance_attributes = list(entity.get(KEY_INSTANCE_ATTRIBUTES) or [])
    if instance_attributes:
        if summary_only:
            result[KEY_INSTANCE_ATTRIBUTES] = [
                {
                    KEY_NAME: row.get(KEY_NAME),
                    KEY_TYPE: row.get(KEY_TYPE),
                    KEY_KIND: row.get(KEY_KIND, "instance_attr"),
                    KEY_DESCRIPTION: (row.get(KEY_DESCRIPTION, "") or "")[:120],
                    KEY_ACCESS_PATH: row.get(KEY_ACCESS_PATH),
                }
                for row in instance_attributes
            ]
        else:
            result[KEY_INSTANCE_ATTRIBUTES] = instance_attributes

    sanitize_index_entity_block(result, library, api_index)

    return result


def resolve_pythonic_property(name: str, context_entity: str | None = None) -> List[Dict[str, Any]]:
    """Resolve a pythonic (suffix-free) property name to its LibLCM equivalent(s).

    T2.4 (issue #86): when the exact-`context_entity` lookups below find
    nothing, an ancestor-aware fallback walks `context_entity`'s
    interfaces/base_classes (DEC-2 scope gate: only for `I*` LibLCM
    interfaces) and retries against each ancestor name, closest first. This
    only runs on the existing "not found" path, so behavior is unchanged
    whenever an exact match already succeeds.
    """
    if not get_api_index() or not get_api_index().liblcm:
        return []

    liblcm_entities = get_api_index().liblcm.get("entities", {})
    suffix_index = get_api_index().liblcm.get("suffix_index", {})
    if not suffix_index:
        return []

    results = []

    by_pythonic = suffix_index.get("by_pythonic_name", {})
    if name in by_pythonic:
        matches = by_pythonic[name]
        if context_entity:
            results = [m for m in matches if m[KEY_ENTITY] == context_entity]
        else:
            results = matches

    if not results:
        by_full = suffix_index.get("by_full_name", {})
        if context_entity:
            key = f"{context_entity}.{name}"
            if key in by_full:
                match = by_full[key]
                results = [{
                    KEY_ENTITY: match[KEY_ENTITY],
                    "full_name": name,
                    KEY_PYTHONIC_NAME: match[KEY_PYTHONIC_NAME],
                    KEY_KIND: match[KEY_KIND]
                }]
        else:
            for key, match in by_full.items():
                if key.endswith(f".{name}"):
                    results.append({
                        KEY_ENTITY: match[KEY_ENTITY],
                        "full_name": name,
                        KEY_PYTHONIC_NAME: match[KEY_PYTHONIC_NAME],
                        KEY_KIND: match[KEY_KIND]
                    })

    if not results and context_entity and _is_interface_entity(context_entity, liblcm_entities.get(context_entity)):
        ancestors = _ancestor_entity_names(context_entity, liblcm_entities)
        if ancestors:
            ancestor_set = set(ancestors)
            by_full = suffix_index.get("by_full_name", {})
            if name in by_pythonic:
                # dict(m) copies: `by_pythonic[name]` entries are shared,
                # module-level index objects -- tagging inherited_from below
                # must not mutate them in place (it would leak into every
                # other context's lookup of the same pythonic name).
                results = [dict(m) for m in by_pythonic[name] if m[KEY_ENTITY] in ancestor_set]
            if not results:
                for ancestor_name in ancestors:  # closest first (BFS order)
                    match = by_full.get(f"{ancestor_name}.{name}")
                    if match:
                        results = [{
                            KEY_ENTITY: match[KEY_ENTITY],
                            "full_name": name,
                            KEY_PYTHONIC_NAME: match[KEY_PYTHONIC_NAME],
                            KEY_KIND: match[KEY_KIND]
                        }]
                        break
            for r in results:
                r.setdefault(KEY_INHERITED_FROM, r.get(KEY_ENTITY))

    return results


# ============================================================
# Handler Functions
# ============================================================

async def handle_get_object_api(args: dict) -> list[TextContent]:
    """Get API documentation for a specific object type.

    Source isolation: only the source(s) for the session mode are surfaced.
    flexicon mode shows flexicon; flexlibs_stable shows flexlibs_stable;
    liblcm shows liblcm; "all" shows all three. The legacy include_flexicon/
    include_liblcm overrides still work but only widen the active source set.
    """
    object_type = args[KEY_OBJECT_TYPE]
    mode = session_state.get_mode()
    summary_only = args.get(KEY_SUMMARY_ONLY, False)
    method_filter = args.get("method_filter", "")
    limit = args.get(KEY_LIMIT, 50)
    offset = args.get(KEY_OFFSET, 0)

    api_index, err = api_index_or_error("flextools_get_object_api")
    if err:
        return err
    ensure_active_sources_loaded(api_index, mode)

    # Issue #48: casting metadata is keyed by LCM property name, so load the
    # casting index once here and hand it to paginate_entity for the join.
    api_index.ensure_casting_index_loaded()
    casting_index = api_index.casting_index

    sources = list(active_sources_for_mode(mode))
    # Legacy explicit opt-ins widen the surface (back-compat) but never bleed
    # other modes' content unless the caller asks for it.
    if args.get("include_flexicon") and not any(s[0] == "flexicon" for s in sources):
        api_index.ensure_liblcm_loaded()  # no-op for flexicon but cheap
        sources.append(("flexicon", "flexicon", KEY_FLEXICON))
    if args.get("include_liblcm") and not any(s[0] == "liblcm" for s in sources):
        api_index.ensure_liblcm_loaded()
        sources.append(("liblcm", "liblcm", KEY_LIBLCM))

    result = {
        KEY_OBJECT_TYPE: object_type, KEY_FOUND: False, KEY_API_MODE: mode,
        # TOOL-CONTRACT success envelope: status is stamped here (the
        # canonical build_response_with_context stamps _contract) so real
        # payloads -- found AND not-found -- carry both guaranteed keys.
        KEY_STATUS: "ok",
    }
    object_type_lower = object_type.lower()

    matches_key_for = {
        "flexicon": KEY_FLEXICON_MATCHES,
        "flexlibs_stable": KEY_FLEXLIBS_STABLE_MATCHES,
        "liblcm": KEY_LIBLCM_MATCHES,
    }

    for source_name, attr, source_key in sources:
        index_data = getattr(api_index, attr, None)
        if not index_data:
            continue
        entities = index_data.get("entities", {})
        if object_type in entities:
            result[source_key] = paginate_entity(
                entities[object_type], summary_only, method_filter, limit, offset,
                object_type=object_type, library=source_name, casting_index=casting_index,
                entities_index=entities,
                inherited_members_cache_token=(
                    api_index.liblcm_entities_epoch if source_name == "liblcm" else None
                ),
                api_index=api_index,
            )
            result[KEY_FOUND] = True
            continue
        # Substring match fallback (capped at 10 per source)
        max_matches = 10
        matches_key = matches_key_for[source_name]
        for name, entity in entities.items():
            if object_type_lower not in name.lower():
                continue
            if matches_key not in result:
                result[matches_key] = []
            entry = {KEY_NAME: name, KEY_CATEGORY: entity.get(KEY_CATEGORY)}
            if source_name == "liblcm":
                entry[KEY_TYPE] = entity.get(KEY_TYPE)
            else:
                entry[KEY_METHODS_COUNT] = len(entity.get(KEY_METHODS, []))
            result[matches_key].append(entry)
            result[KEY_FOUND] = True
            if len(result[matches_key]) >= max_matches:
                break

    if not result[KEY_FOUND]:
        result[KEY_MESSAGE] = f"No API documentation found for '{object_type}'. Try searching with search_by_capability or list_categories to explore available APIs."
    else:
        result["data_provenance"] = index_data_provenance()
        if KEY_FLEXICON_MATCHES in result:
            matches_with_source = [
                {**m, KEY_SOURCE: "flexicon"} for m in result[KEY_FLEXICON_MATCHES]
            ]
            ranked = rank_object_matches(object_type, matches_with_source, mode)
            if ranked.get(KEY_AUTO_RESOLVED):
                result[KEY_DISAMBIGUATION] = {
                    KEY_DETECTED: True,
                    KEY_AUTO_RESOLVED: True,
                    KEY_SELECTED: ranked[KEY_SELECTED],
                    KEY_CONFIDENCE: ranked[KEY_CONFIDENCE],
                    KEY_REASONING: ranked[KEY_REASONING]
                }
            elif ranked.get("needs_clarification"):
                result[KEY_DISAMBIGUATION] = {
                    KEY_DETECTED: True,
                    KEY_AUTO_RESOLVED: False,
                    KEY_ALTERNATIVES: ranked.get(KEY_MATCHES, []),
                    KEY_QUESTION: "Multiple matches found. Which did you mean?"
                }
            # ranked[KEY_MATCHES] is truncated to the top 5 (see
            # rank_object_matches), so it is often shorter than the full
            # match list -- strict=False preserves the existing
            # only-annotate-the-first-N behavior instead of raising.
            for match, ranked_match in zip(result[KEY_FLEXICON_MATCHES], ranked.get(KEY_MATCHES, []), strict=False):
                match[KEY_SCORE] = ranked_match.get(KEY_SCORE)
                match[KEY_CONFIDENCE] = ranked_match.get(KEY_CONFIDENCE)
                match[KEY_REASONING] = ranked_match.get(KEY_REASONING)

        if KEY_LIBLCM_MATCHES in result:
            matches_with_source = [
                {**m, KEY_SOURCE: "liblcm"} for m in result[KEY_LIBLCM_MATCHES]
            ]
            ranked = rank_object_matches(object_type, matches_with_source, mode)
            if ranked.get(KEY_AUTO_RESOLVED):
                if KEY_DISAMBIGUATION not in result:
                    result[KEY_DISAMBIGUATION] = {
                        KEY_DETECTED: True,
                        KEY_AUTO_RESOLVED: True,
                        KEY_SELECTED: ranked[KEY_SELECTED],
                        KEY_CONFIDENCE: ranked[KEY_CONFIDENCE],
                        KEY_REASONING: ranked[KEY_REASONING]
                    }
            # See the KEY_FLEXICON_MATCHES loop above: ranked[KEY_MATCHES] is
            # truncated to the top 5, so lengths can differ; strict=False
            # preserves that.
            for match, ranked_match in zip(result[KEY_LIBLCM_MATCHES], ranked.get(KEY_MATCHES, []), strict=False):
                match[KEY_SCORE] = ranked_match.get(KEY_SCORE)
                match[KEY_CONFIDENCE] = ranked_match.get(KEY_CONFIDENCE)
                match[KEY_REASONING] = ranked_match.get(KEY_REASONING)

        if KEY_FLEXLIBS_STABLE_MATCHES in result:
            matches_with_source = [
                {**m, KEY_SOURCE: "flexlibs_stable"} for m in result[KEY_FLEXLIBS_STABLE_MATCHES]
            ]
            ranked = rank_object_matches(object_type, matches_with_source, mode)
            if ranked.get(KEY_AUTO_RESOLVED) and KEY_DISAMBIGUATION not in result:
                result[KEY_DISAMBIGUATION] = {
                    KEY_DETECTED: True,
                    KEY_AUTO_RESOLVED: True,
                    KEY_SELECTED: ranked[KEY_SELECTED],
                    KEY_CONFIDENCE: ranked[KEY_CONFIDENCE],
                    KEY_REASONING: ranked[KEY_REASONING]
                }
            # See the KEY_FLEXICON_MATCHES loop above: ranked[KEY_MATCHES] is
            # truncated to the top 5, so lengths can differ; strict=False
            # preserves that.
            for match, ranked_match in zip(result[KEY_FLEXLIBS_STABLE_MATCHES], ranked.get(KEY_MATCHES, []), strict=False):
                match[KEY_SCORE] = ranked_match.get(KEY_SCORE)
                match[KEY_CONFIDENCE] = ranked_match.get(KEY_CONFIDENCE)
                match[KEY_REASONING] = ranked_match.get(KEY_REASONING)

        if KEY_FLEXICON in result:
            entity_name = result[KEY_FLEXICON].get(KEY_NAME, object_type)
            for method in result[KEY_FLEXICON].get(KEY_METHODS, []):
                method_name = method.get(KEY_NAME, "")
                if method_name:
                    session_state.record_discovered_api(entity_name, method_name)
        if KEY_LIBLCM in result:
            entity_name = result[KEY_LIBLCM].get(KEY_NAME, object_type)
            for prop in result[KEY_LIBLCM].get("properties", []):
                prop_name = prop.get(KEY_NAME, "")
                if prop_name:
                    session_state.record_discovered_api(entity_name, prop_name)
            for method in result[KEY_LIBLCM].get(KEY_METHODS, []):
                method_name = method.get(KEY_NAME, "")
                if method_name:
                    session_state.record_discovered_api(entity_name, method_name)
        if KEY_FLEXLIBS_STABLE in result:
            entity_name = result[KEY_FLEXLIBS_STABLE].get(KEY_NAME, object_type)
            for method in result[KEY_FLEXLIBS_STABLE].get(KEY_METHODS, []):
                method_name = method.get(KEY_NAME, "")
                if method_name:
                    session_state.record_discovered_api(entity_name, method_name)

    # Stamped on BOTH branches: a not-found payload is still a success
    # envelope (status="ok", found=false) and must carry _contract too.
    result = build_response_with_context(result, include_session=True)

    if result.get(KEY_FOUND):
        session_state.record_validated_api(object_type)

    return json_response(result)


async def handle_search_by_capability(args: dict) -> list[TextContent]:
    """Search for methods by capability description with API mode support."""
    query = args[KEY_QUERY]
    max_results = args.get("max_results", 10)
    api_mode = args.get(KEY_API_MODE, session_state.get_mode())
    use_semantic = args.get("semantic", True)

    api_index, err = api_index_or_error("flextools_search_by_capability")
    if err:
        return err

    # Lazy-load APIs if needed (they're deferred from startup for speed)
    if api_mode in ["all", "liblcm"]:
        api_index.ensure_liblcm_loaded()
    if api_mode in ["all", "flexlibs_stable"]:
        api_index.ensure_flexlibs_stable_loaded()
    if use_semantic:
        # Cycle-2 QC P2 (#369): wire the semantic-search lazy load at its
        # one live consumption point (below). ensure_semantic_search_loaded
        # previously had NO caller, so SemanticSearch.load -- and its
        # Phase 3 progress rungs -- could never run in production.
        # getattr-guarded: duck-typed index doubles in tests need not
        # implement it.
        _ensure_semantic = getattr(
            api_index, "ensure_semantic_search_loaded", None
        )
        if callable(_ensure_semantic):
            _ensure_semantic()

    query_lower = query.lower()
    expanded_query = query
    for term, expansion in DOMAIN_SYNONYMS.items():
        if term in query_lower:
            expanded_query = f"{query} {expansion}"
            break

    results = []
    search_method = "keyword"
    sources_searched = []
    fallback_used = False

    config = API_MODE_CONFIG.get(api_mode, API_MODE_CONFIG["all"])

    if use_semantic and api_index.semantic_search and api_index.semantic_search.enabled:
        semantic_source = api_mode if api_mode in ["flexicon", "liblcm"] else "all"
        semantic_results = api_index.semantic_search.search(expanded_query, max_results, semantic_source)
        if semantic_results:
            results = semantic_results
            search_method = "semantic"
            sources_searched = [api_mode]

    if not results:
        query_terms = query_lower.split()
        expanded_terms = set(query_terms)
        for term in query_terms:
            if term in SEARCH_SYNONYMS:
                expanded_terms.update(SEARCH_SYNONYMS[term])

        # Pre-build pythonic name lookup (efficiency: O(N) instead of O(N*M))
        suffix_index = api_index.liblcm.get("suffix_index", {}) if api_index.liblcm else {}
        by_pythonic = suffix_index.get("by_pythonic_name", {})
        pythonic_lower = {k.lower(): k for k in by_pythonic.keys()}

        pythonic_expansions = set()
        for term in expanded_terms:
            if term in pythonic_lower:
                for match in by_pythonic[pythonic_lower[term]]:
                    pythonic_expansions.add(match["full_name"].lower())
        expanded_terms.update(pythonic_expansions)

        def search_source(source_name, index_data, boost=0):
            """Search a single source and return results.

            Optimization: Pre-lowercase all entity/method names once instead of
            per-term (eliminates 1000+ .lower() calls per large API search).
            """
            source_results = []
            if not index_data:
                return source_results

            for entity_name, entity in index_data.get("entities", {}).items():
                # Cache lowercased entity name for reuse in properties loop
                entity_name.lower()
                # Cache namespace + import_statement so every hit on this entity
                # carries them out -- without this, the assistant gets an entity
                # name but no way to import it, which was the root cause of #12.
                entity_namespace = entity.get("namespace", "") or ""
                entity_import = _build_entity_import(source_name, entity_name, entity_namespace, entity)
                # Issue #304: carry the facade accessor explicitly too.
                entity_access = _entity_access_path(source_name, entity_name, entity)
                access_fields = {KEY_ACCESS_PATH: entity_access} if entity_access else {}

                for method in entity.get(KEY_METHODS, []):
                    method_name = method.get(KEY_NAME, '')
                    name_lower = method_name.lower()
                    score = boost

                    has_name_match = any(term in name_lower for term in expanded_terms)
                    if has_name_match:
                        score += 2

                    if score > boost:
                        # Pre-cache lowercased description and summary
                        desc_lower = method.get(KEY_DESCRIPTION, '').lower()
                        summary_lower = method.get(KEY_SUMMARY, '').lower()
                        for term in expanded_terms:
                            if term in desc_lower or term in summary_lower:
                                score += 1

                        if score > boost:
                            source_results.append({
                                KEY_SCORE: score,
                                KEY_SOURCE: source_name,
                                KEY_ENTITY: entity_name,
                                KEY_NAMESPACE: entity_namespace,
                                KEY_IMPORT_STATEMENT: entity_import,
                                **access_fields,
                                KEY_NAME: method_name,
                                KEY_TYPE: "method",
                                KEY_SIGNATURE: method.get(KEY_SIGNATURE),
                                KEY_DESCRIPTION: method.get(KEY_SUMMARY, method.get(KEY_DESCRIPTION, ""))[:150],
                                KEY_CATEGORY: entity.get(KEY_CATEGORY, "general"),
                            })

                if source_name == "liblcm":
                    for prop in entity.get("properties", []):
                        prop_name = prop.get(KEY_NAME, '')
                        pythonic_name = prop.get(KEY_PYTHONIC_NAME, prop_name)
                        # Pre-lowercase property names once (O(1) reuse)
                        name_lower = prop_name.lower()
                        pythonic_lower_name = pythonic_name.lower()
                        score = boost

                        for term in expanded_terms:
                            if term == name_lower or term == pythonic_lower_name:
                                score += 3
                                break

                        if score == boost:
                            # Pre-lowercase description and kind once
                            desc_lower = prop.get(KEY_DESCRIPTION, '').lower()
                            kind_lower = prop.get(KEY_KIND, '').lower()
                            for term in expanded_terms:
                                if term in desc_lower or term in kind_lower or term in name_lower or term in pythonic_lower_name:
                                    score += 1

                        if score > boost:
                            result_item = {
                                KEY_SCORE: score,
                                KEY_SOURCE: source_name,
                                KEY_ENTITY: entity_name,
                                KEY_NAMESPACE: entity_namespace,
                                KEY_IMPORT_STATEMENT: entity_import,
                                KEY_NAME: prop_name,
                                KEY_PYTHONIC_NAME: pythonic_name if pythonic_name != prop_name else None,
                                KEY_TYPE: "property",
                                KEY_KIND: prop.get(KEY_KIND),
                                KEY_TARGET_TYPE: prop.get(KEY_TARGET_TYPE),
                                KEY_DESCRIPTION: prop.get(KEY_DESCRIPTION, "")[:150],
                                KEY_CATEGORY: entity.get(KEY_CATEGORY, "general"),
                            }
                            if prop.get(KEY_IS_MULTISTRING):
                                result_item[KEY_IS_MULTISTRING] = True
                                result_item[KEY_EMPTY_VALUE_WARNING] = "Returns '***' when empty - use flexicon wrapper or normalize_text()"
                            source_results.append(result_item)
            return source_results

        for source in config["primary"]:
            if source == "flexicon" and api_index.flexicon:
                results.extend(search_source("flexicon", api_index.flexicon, boost=5))
                sources_searched.append("flexicon")
            elif source == "flexlibs_stable" and api_index.flexlibs_stable:
                results.extend(search_source("flexlibs_stable", api_index.flexlibs_stable, boost=3))
                sources_searched.append("flexlibs_stable")
            elif source == "liblcm" and api_index.liblcm:
                results.extend(search_source("liblcm", api_index.liblcm, boost=0))
                sources_searched.append("liblcm")

        if len(results) < max_results and config["fallback"]:
            for source in config["fallback"]:
                if source == "liblcm" and api_index.liblcm and "liblcm" not in sources_searched:
                    fallback_results = search_source("liblcm", api_index.liblcm, boost=0)
                    results.extend(fallback_results)
                    if fallback_results:
                        sources_searched.append("liblcm (fallback)")
                        fallback_used = True

        # Use heapq.nlargest for efficiency (don't sort all, just get top N)
        results = heapq.nlargest(max_results, results, key=lambda x: x[KEY_SCORE])

    # Issue #45: prepend canonical-intent hits so high-frequency intents land
    # the exact method on the first try instead of guessing nonexistent names
    # (project.LexEntries, LexiconGetSensePartOfSpeech, ...). Dedup against
    # whatever search already found so the canonical row isn't duplicated.
    canonical_rows = _match_canonical_intents(query, api_index.flexicon)
    if canonical_rows:
        canonical_keys = {(r[KEY_ENTITY], r[KEY_NAME]) for r in canonical_rows}
        results = canonical_rows + [
            r for r in results
            if (r.get(KEY_ENTITY), r.get(KEY_NAME)) not in canonical_keys
        ]
        if max_results:
            results = results[:max_results]

    # Curated deprecations: deprecated members are flagged and demoted below
    # every live hit, and the redirect (e.g. "set IsAbstract on the entry's
    # forms" for DoNotUseForParsing) is attached whenever a deprecated member
    # was hit OR the query states the deprecated intent in words.
    results = _demote_deprecated_results(results)
    deprecation_redirects = _deprecation_redirects(query, results)

    for r in results:
        if r.get(KEY_DEPRECATED):
            continue  # never count a deprecated member as discovered
        entity = r.get(KEY_ENTITY, "")
        method = r.get(KEY_NAME, "")
        if entity and method:
            session_state.record_discovered_api(entity, method)

    # Augment with multi-step worked examples (Phase A of #12). These are
    # patterns that span multiple methods, surfaced by tag/title match
    # against the free-text query. The original #12 pain point: 9
    # search_by_capability calls couldn't find MSA wiring / phonology
    # patterns because no single method docstring contained the full recipe.
    try:
        from ..worked_examples import (
            annotate_worked_examples_for_response,
            find_worked_examples,
            worked_examples_data_provenance,
        )
    except (ImportError, ValueError) as first_exc:
        try:
            from server.worked_examples import (
                annotate_worked_examples_for_response,
                find_worked_examples,
                worked_examples_data_provenance,
            )
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc

    matched_patterns = annotate_worked_examples_for_response(
        find_worked_examples(query=query, max_results=3)
    )

    # Issue #52: attach a curated, runnable recipe to the TOP hit when the
    # query matches one closely (one recipe max per response -- recipes are
    # big). Recipes count as discovery: every entity the recipe touches is
    # marked validated, same as a get_object_api round trip, so the model
    # doesn't need a second call to "prove" the entities it just got a
    # working snippet for.
    try:
        from ..recipes import find_recipe_for_search
    except (ImportError, ValueError) as first_exc:
        try:
            from server.recipes import find_recipe_for_search
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc

    matched_recipe = find_recipe_for_search(query)
    if matched_recipe and results:
        results[0]["recipe"] = matched_recipe
        for entity in matched_recipe.get("entities", []):
            session_state.record_validated_api(entity)

    # Unified recipes (FR-021, FR-026): ranked `recipes` over shipped + local.
    # The legacy attachment above is untouched (FR-022); when the winner is
    # the same recipe, its row stays compact with code_at pointing at the
    # legacy attachment so a response never carries the same code twice.
    # US2: local rows come from the on-disk store (never raises).
    try:
        from ..recipes import search_recipes as _search_recipes
    except (ImportError, ValueError) as first_exc:
        try:
            from server.recipes import search_recipes as _search_recipes
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc

    _legacy_id = matched_recipe.get("id") if matched_recipe else None
    try:
        _local_rows = local_recipes.load_local_recipes()
    except Exception:
        _local_rows = []
    _recipe_result = _search_recipes(
        query, local_recipes=_local_rows, legacy_recipe_id=_legacy_id)
    _recipe_rows = _recipe_result.get("recipes", [])
    if _recipe_rows and "code" in _recipe_rows[0]:
        for entity in _recipe_rows[0].get("entities", []):
            session_state.record_validated_api(entity)

    # Issue #335: a clear library-recipe winner goes top-level, ahead of the
    # API hits -- nested under results[0].recipe it was never opened. No
    # `code` here (SC-005); how_to_run names the fetch-edit-run steps.
    try:
        from ..recipes import recommend_recipe as _recommend_recipe
    except (ImportError, ValueError) as first_exc:
        try:
            from server.recipes import recommend_recipe as _recommend_recipe
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc
    _recommended = _recommend_recipe(query)

    result = {
        KEY_QUERY: query,
        # TOOL-CONTRACT success envelope (see handle_get_object_api).
        KEY_STATUS: "ok",
    }
    if _recommended is not None:
        result[KEY_RECOMMENDED_RECIPE] = _recommended
    result.update({
        KEY_API_MODE: api_mode,
        KEY_API_MODE_DESCRIPTION: config["description"],
        KEY_SEARCH_METHOD: search_method,
        KEY_SOURCES_SEARCHED: sources_searched,
        KEY_FALLBACK_USED: fallback_used,
        KEY_SEMANTIC_AVAILABLE: get_api_index().semantic_search.enabled if get_api_index().semantic_search else False,
        KEY_RESULTS_COUNT: len(results),
        # Issue #45: how many rows are canonical-intent hits (surfaced on top).
        "canonical_matches": sum(1 for r in results if r.get("canonical_intent")),
        "results": results,
        # Multi-step worked-example recipes matching the same query.
        "worked_examples": matched_patterns,
        "worked_examples_count": len(matched_patterns),
        KEY_RECIPES: _recipe_rows,
        KEY_RECIPES_COUNT: _recipe_result.get("recipes_count", 0),
        KEY_RECIPES_AMBIGUOUS: _recipe_result.get("recipes_ambiguous", False),
    })
    if _recipe_result.get("recipes_hint") is not None:
        result[KEY_RECIPES_HINT] = _recipe_result["recipes_hint"]
    if matched_patterns:
        result["worked_examples_data_provenance"] = worked_examples_data_provenance()
    if deprecation_redirects:
        result[KEY_DEPRECATION_REDIRECTS] = deprecation_redirects

    # Issue #312: MCP tools are not API members, so "try_word method" or
    # "ParserOperations.TryWord" found nothing and weaker models invented a
    # Flexicon method. Surface matching MCP tools, and when no API member
    # matched at all, list every tool plus a pointer to the recipe library.
    try:
        from ..tool_search import find_mcp_tools, build_zero_result_fallback
    except (ImportError, ValueError) as first_exc:
        try:
            from server.tool_search import find_mcp_tools, build_zero_result_fallback
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc

    mcp_tool_rows = find_mcp_tools(query)
    if mcp_tool_rows:
        result[KEY_MCP_TOOLS] = mcp_tool_rows
    if not results:
        result[KEY_ZERO_RESULT_FALLBACK] = build_zero_result_fallback()

    result = build_response_with_context(result, include_session=True)

    return json_response(result)


async def handle_find_examples(args: dict) -> list[TextContent]:
    """Find code examples for methods or operations."""
    method_name = args.get(KEY_METHOD_NAME)
    operation_type = args.get(KEY_OPERATION_TYPE)
    object_type = args.get(KEY_OBJECT_TYPE)
    max_results = args.get("max_results", 5)

    api_index, err = api_index_or_error("flextools_find_examples")
    if err:
        return err
    mode = session_state.get_mode()
    ensure_active_sources_loaded(api_index, mode)

    examples = []
    object_type_lower = object_type.lower() if object_type else None
    method_name_lower = method_name.lower() if method_name else None

    for source_name, attr, _key in active_sources_for_mode(mode):
        if len(examples) >= max_results:
            break
        index_data = getattr(api_index, attr, None)
        if not index_data:
            continue

        for entity_name, entity in index_data.get("entities", {}).items():
            if object_type_lower and object_type_lower not in entity_name.lower():
                continue

            # Cache namespace + import_statement once per entity (same fix as
            # search_by_capability for #12 -- examples must carry import path).
            entity_namespace = entity.get("namespace", "") or ""
            entity_import = _build_entity_import(source_name, entity_name, entity_namespace, entity)

            for method in entity.get(KEY_METHODS, []):
                method_name_str = method.get(KEY_NAME, "")
                if method_name_lower and method_name_lower not in method_name_str.lower():
                    continue

                if operation_type:
                    if not _matches_operation(method_name_str.lower(), operation_type):
                        continue

                if method.get(KEY_EXAMPLE):
                    # Curated deprecations: never serve a deprecated
                    # member's docstring example as a pattern to copy.
                    if _member_deprecation(method, entity_name, source_name) is not None:
                        continue
                    examples.append({
                        "class": entity_name,
                        KEY_NAMESPACE: entity_namespace,
                        KEY_IMPORT_STATEMENT: entity_import,
                        KEY_METHOD_NAME: method_name_str,
                        KEY_SIGNATURE: method.get(KEY_SIGNATURE),
                        KEY_DESCRIPTION: method.get(KEY_SUMMARY, method.get(KEY_DESCRIPTION, ""))[:150],
                        KEY_EXAMPLE: method.get(KEY_EXAMPLE),
                        KEY_SOURCE: source_name,
                    })

                    if len(examples) >= max_results:
                        break

            if len(examples) >= max_results:
                break

    # Augment with multi-step worked examples (Phase A of #12 -- patterns
    # that span multiple methods, not individual docstring snippets).
    try:
        from ..worked_examples import (
            annotate_worked_examples_for_response,
            find_worked_examples,
            worked_examples_data_provenance,
        )
    except (ImportError, ValueError) as first_exc:
        try:
            from server.worked_examples import (
                annotate_worked_examples_for_response,
                find_worked_examples,
                worked_examples_data_provenance,
            )
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc

    matched_patterns = annotate_worked_examples_for_response(
        find_worked_examples(
            query="",  # find_examples doesn't take a free-text query yet
            operation_type=operation_type or "",
            object_type=object_type or "",
            max_results=max_results,
        )
    )

    # US2: surface local recipes captured from prior successful sessions.
    # Filter by the requested object_type when provided; otherwise return
    # the most-recent few across all entities so the user still sees them.
    skeletons_from_sessions: list = []
    try:
        local_rows = []
        try:
            local_rows = local_recipes.load_local_recipes()
        except Exception:
            local_rows = []

        def _entity_match(entities, wanted):
            if not wanted:
                return True
            wl = wanted.lower()
            for e in entities or []:
                el = str(e).lower()
                if wl in el or el in wl:
                    return True
            return False

        if object_type:
            filtered = [r for r in local_rows
                        if _entity_match(r.get("entities", []), object_type)]
        else:
            filtered = list(local_rows)
        filtered.sort(key=lambda r: str(r.get("last_used", "")), reverse=True)
        for entry in filtered[:3]:
            last_used = entry.get("last_used", "") or ""
            date_str = last_used[:10] if last_used else "an earlier session"
            skeletons_from_sessions.append({
                KEY_NAME: entry.get("id"),
                "source": entry.get("code"),
                "captured_at": last_used,
                "attribution": f"captured from your prior session on {date_str}",
            })
    except Exception:
        # Defensive: local retrieval must never fail find_examples.
        skeletons_from_sessions = []

    # Issue #52: operation_type/object_type filters also search curated
    # recipes. Serving a recipe marks its entities validated (same rationale
    # as search_by_capability -- a served, working snippet is discovery).
    try:
        from ..recipes import find_recipes_for_examples
    except (ImportError, ValueError) as first_exc:
        try:
            from server.recipes import find_recipes_for_examples
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc

    matched_recipes = find_recipes_for_examples(
        operation_type=operation_type or "",
        object_type=object_type or "",
        max_results=max_results,
    )
    # US2: add matching local recipes to the existing recipes list.
    try:
        local_rows = local_recipes.load_local_recipes()
        ot_lower = (object_type or "").lower() or None
        op_lower = (operation_type or "").lower() or None
        if ot_lower or op_lower:
            for rec in local_rows:
                if len(matched_recipes) >= max_results:
                    break
                if ot_lower:
                    ents = [str(e).lower() for e in rec.get("entities", []) or []]
                    if not any(ot_lower in e or e in ot_lower for e in ents):
                        continue
                if op_lower:
                    ops = [str(o).lower() for o in rec.get("operations", ["read"]) or ["read"]]
                    if not any(op_lower in o or o in op_lower for o in ops):
                        continue
                if any(m.get("id") == rec.get("id") for m in matched_recipes):
                    continue
                matched_recipes.append({**rec, "id": rec.get("id")})
    except Exception:
        pass
    for recipe in matched_recipes:
        for entity in recipe.get("entities", []):
            session_state.record_validated_api(entity)

    response = {
        KEY_STATUS: "ok",
        KEY_QUERY: {
            KEY_METHOD_NAME: method_name,
            KEY_OPERATION_TYPE: operation_type,
            KEY_OBJECT_TYPE: object_type
        },
        KEY_API_MODE: mode,
        KEY_RESULTS_COUNT: len(examples),
        KEY_EXAMPLES: examples,
        # Multi-step worked-example recipes that match the same query inputs.
        # Distinct from per-method docstring examples above.
        "worked_examples": matched_patterns,
        "worked_examples_count": len(matched_patterns),
        # Curated + local recipes matching operation_type/object_type filters.
        "recipes": matched_recipes,
        "recipes_count": len(matched_recipes),
    }
    if matched_patterns:
        response["worked_examples_data_provenance"] = worked_examples_data_provenance()
    if skeletons_from_sessions:
        # Legacy key stays for back-compat; points at local recipes now.
        response["skeletons_from_your_sessions"] = skeletons_from_sessions
        response["deprecation"] = {
            "deprecated": "skeletons_from_your_sessions",
            "replacement": "recipes (source=\"local\")",
            "removal": "tool-responses/2.0",
        }
    # Curated deprecations: asking for examples of a deprecated member (or
    # its intent) gets the replacement example instead.
    deprecation_redirects = _deprecation_redirects(method_name, [])
    if deprecation_redirects:
        response[KEY_DEPRECATION_REDIRECTS] = deprecation_redirects
    response = build_response_with_context(response, include_session=True)
    return json_response(response)


async def handle_resolve_property(args: dict) -> list[TextContent]:
    """Resolve pythonic property names to LibLCM equivalents with casting info."""
    property_name = args[KEY_PROPERTY_NAME]
    context_entity = args.get(KEY_CONTEXT_ENTITY)
    include_casting_info = args.get(KEY_INCLUDE_CASTING_INFO, True)

    # Issue #12 (seth-logs sub-gap): kclsid* class-id constants (e.g.
    # kclsidWfiGloss) are C# statics pythonnet never projects. No amount of
    # property resolution will find them -- short-circuit with the ClassName/
    # ClassID guidance so the caller stops hunting for a spelling that can't exist.
    if property_name.lower().startswith("kclsid"):
        class_name = property_name[len("kclsid"):] or "WfiGloss"
        on_type = context_entity or "the interface"
        return json_response(build_response_with_context({
            KEY_STATUS: "ok",
            KEY_PROPERTY_NAME: property_name,
            KEY_CONTEXT_ENTITY: context_entity,
            KEY_FOUND: False,
            "class_id_constant": True,
            KEY_MESSAGE: (
                f"'{property_name}' is a C# class-id constant that pythonnet does "
                f"NOT project onto {on_type}. These constants don't exist on the "
                f"Python side, so there is nothing to resolve to."
            ),
            KEY_GUIDANCE: (
                f"To identify or discriminate an object's concrete type at runtime, "
                f"use the instance members every LCM object exposes via ICmObject "
                f"(no cast needed): obj.ClassName (str, e.g. \"{class_name}\") or "
                f"obj.ClassID (int). Example: if obj.ClassName == \"{class_name}\": ..."
            ),
            "see_also_example": "analysis-subtype-disambiguation (flextools_find_examples)",
        }, include_session=True))

    api_index, err = api_index_or_error("flextools_resolve_property")
    if err:
        return err

    # Lazy-load APIs if needed (they're deferred from startup for speed)
    api_index.ensure_liblcm_loaded()
    if include_casting_info:
        api_index.ensure_casting_index_loaded()

    matches = resolve_pythonic_property(property_name, context_entity)

    if not matches:
        result = {
            KEY_STATUS: "ok",
            KEY_PROPERTY_NAME: property_name,
            KEY_CONTEXT_ENTITY: context_entity,
            KEY_FOUND: False,
            KEY_MESSAGE: f"No property '{property_name}' found",
            "suggestions": []
        }

        suffix_index = api_index.liblcm.get("suffix_index", {}) if api_index.liblcm else {}
        by_pythonic = suffix_index.get("by_pythonic_name", {})

        property_lower = property_name.lower()
        for pythonic_name in by_pythonic.keys():
            if property_lower in pythonic_name.lower() or pythonic_name.lower() in property_lower:
                result["suggestions"].append(pythonic_name)
            elif abs(len(property_name) - len(pythonic_name)) <= 2:
                # Names may legitimately differ in length here (that's the
                # point of the abs(...) <= 2 check above), so this is a
                # deliberate Hamming-style compare over the shorter length,
                # not an equal-length invariant -- strict=False is correct.
                if sum(a != b for a, b in zip(property_lower, pythonic_name.lower(), strict=False)) <= 2:
                    result["suggestions"].append(pythonic_name)

        result["suggestions"] = list(set(result["suggestions"]))[:10]

        if include_casting_info and get_api_index().casting_index:
            casting_props = get_api_index().casting_index.get("properties", {})
            if property_name in casting_props:
                result[KEY_FOUND] = True
                result[KEY_MESSAGE] = f"Property '{property_name}' found in casting index"
                result["casting_info"] = casting_props[property_name]
    else:
        result = {
            KEY_STATUS: "ok",
            KEY_PROPERTY_NAME: property_name,
            KEY_CONTEXT_ENTITY: context_entity,
            KEY_FOUND: True,
            KEY_MATCHES: matches,
            KEY_SUFFIX_GUIDE: SUFFIX_KIND_GUIDE
        }

        if matches:
            result[KEY_USAGE_EXAMPLES] = []
            for match in matches[:3]:
                full_name = match.get("full_name", property_name)
                kind = match.get(KEY_KIND, "property")

                if kind in ("OS", "OC", "RS", "RC"):
                    result[KEY_USAGE_EXAMPLES].append(
                        f"for item in obj.{full_name}:  # Iterate {kind} collection"
                    )
                elif kind in ("OA", "RA"):
                    result[KEY_USAGE_EXAMPLES].append(
                        f"ref = obj.{full_name}  # Get single {kind} reference"
                    )

    if include_casting_info and get_api_index().casting_index:
        casting_props = get_api_index().casting_index.get("properties", {})
        poly_collections = get_api_index().casting_index.get("polymorphic_collections", {})
        prop_to_concrete = get_api_index().casting_index.get("property_to_concrete_mapping", {})

        if property_name in casting_props:
            casting_info = casting_props[property_name]
            result[KEY_PYTHONNET_CASTING] = {
                KEY_REQUIRES_CAST: True,
                KEY_DEFINED_ON: casting_info.get(KEY_DEFINED_ON, []),
                KEY_NOT_AVAILABLE_ON: casting_info.get(KEY_REQUIRES_CAST, []),
                KEY_WARNING: f"Property '{property_name}' is NOT available on base interfaces: {', '.join(casting_info.get(KEY_REQUIRES_CAST, []))}. You must cast to a concrete interface first.",
                KEY_PATTERN: "concrete = InterfaceType(obj)  # Cast based on obj.ClassName",
                KEY_FLEXICON_HELPER: "Use cast_to_concrete(obj) -- from flexicon import cast_to_concrete"
            }

            if property_name in prop_to_concrete:
                result[KEY_PYTHONNET_CASTING][KEY_AVAILABLE_ON_CONCRETE_TYPES] = prop_to_concrete[property_name].get("available_on", [])

        if context_entity:
            for coll_name, coll_info in poly_collections.items():
                if context_entity == coll_info.get(KEY_BASE_TYPE):
                    result[KEY_POLYMORPHIC_COLLECTION_WARNING] = {
                        "collection": coll_name,
                        KEY_BASE_TYPE: coll_info.get(KEY_BASE_TYPE),
                        KEY_CONCRETE_TYPES: coll_info.get(KEY_CONCRETE_TYPES, []),
                        KEY_UNIQUE_PROPERTIES_BY_TYPE: coll_info.get(KEY_UNIQUE_PROPERTIES_BY_TYPE, {}),
                        KEY_CASTING_HINT: coll_info.get(KEY_CASTING_HINT, ""),
                        KEY_EXAMPLE: f"for item in obj.{coll_name}:\n    concrete = cast_to_concrete(item)  # from flexicon import cast_to_concrete\n    # Now access derived properties"
                    }
                    break

        if property_name in prop_to_concrete and context_entity:
            prop_info = prop_to_concrete[property_name]
            available_types = prop_info.get("available_on", [])
            if context_entity in poly_collections:
                poly_info = poly_collections[context_entity]
                relevant_types = [t for t in available_types if t in poly_info.get(KEY_CONCRETE_TYPES, [])]
                if relevant_types:
                    result[KEY_PROPERTY_AVAILABILITY_IN_CONTEXT] = {
                        KEY_PROPERTY_NAME: property_name,
                        "polymorphic_collection": context_entity,
                        KEY_HAS_PROPERTY_ON: relevant_types,
                        KEY_MISSING_FROM: [t for t in poly_info.get(KEY_CONCRETE_TYPES, []) if t not in relevant_types],
                        KEY_GUIDANCE: f"'{property_name}' is only available on {', '.join(relevant_types)}. Check the concrete type with obj.ClassName == '{relevant_types[0][1:]}' before accessing."
                    }

    # Curated deprecations / misplaced members.
    _dep = curated_deprecations.lookup_member(property_name, context_entity) or (
        curated_deprecations.lookup_member(property_name) if context_entity else None
    )
    if _dep is not None:
        result[KEY_DEPRECATED] = True
        result[KEY_DEPRECATION] = _dep
        result[KEY_WARNING] = _dep["note"]
    if context_entity:
        _misplaced = curated_deprecations.misplaced_member(context_entity, property_name)
        if _misplaced is not None:
            result["misplaced_member"] = _misplaced
            result[KEY_WARNING] = _misplaced["hint"]

    # Issue #101: same curated warning as get_object_api -- resolve_property is
    # the path callers use when exploring ".Name" on morphology list objects.
    if context_entity:
        not_cmpossibility_warning = _not_cmpossibility_warning(context_entity)
        if not_cmpossibility_warning:
            result[KEY_NOT_CMPOSSIBILITY_WARNING] = not_cmpossibility_warning


    result = build_response_with_context(result, include_session=True)

    return json_response(result)


# ============================================================
# resolve_type (#12): single-purpose authoritative lookup for an LCM/wrapper type.
# Cheaper than get_object_api when you only need the canonical import path.
# ============================================================

def _lcm_namespace_to_assembly(namespace: str) -> str:
    """Map an LCM namespace to its DLL. Returns '' for unknown namespaces."""
    if not namespace:
        return ""
    if namespace.startswith("SIL.LCModel.Utils"):
        return "SIL.LCModel.Utils.dll"
    if namespace.startswith("SIL.LCModel.Core"):
        return "SIL.LCModel.Core.dll"
    if namespace.startswith("SIL.LCModel"):
        return "SIL.LCModel.dll"
    return ""


def _infer_lcm_kind(type_name: str) -> str:
    """Heuristic: 'I' + uppercase => interface, else class."""
    if len(type_name) >= 2 and type_name[0] == 'I' and type_name[1].isupper():
        return "interface"
    return "class"


async def handle_resolve_type(args: dict) -> list[TextContent]:
    """Resolve a type name to its canonical namespace and import statement.

    Single-purpose lookup for #12 -- cheaper than get_object_api when you only
    need the import path. Searches liblcm first by default (most common case),
    then flexicon / flexlibs_stable.
    """
    type_name = args["type_name"]
    library_filter = args.get("library", "auto")

    api_index, err = api_index_or_error("flextools_resolve_type")
    if err:
        return err

    if library_filter == "auto":
        search_order = ["liblcm", "flexicon", "flexlibs_stable"]
    else:
        search_order = [library_filter]

    if "liblcm" in search_order:
        api_index.ensure_liblcm_loaded()

    found_in = []
    canonical = None

    for lib in search_order:
        lib_data = getattr(api_index, lib, None)
        if not lib_data:
            continue
        entities = lib_data.get("entities", {})
        if type_name not in entities:
            continue

        found_in.append(lib)
        if canonical is not None:
            continue  # First hit is the canonical answer

        entity = entities[type_name]
        namespace = entity.get("namespace", "") or ""
        kind = entity.get("kind") or _infer_lcm_kind(type_name)
        category = entity.get("category")

        assembly = _lcm_namespace_to_assembly(namespace) if lib == "liblcm" else None
        import_statement = _build_entity_import(lib, type_name, namespace, entity)

        canonical = {
            KEY_NAME: type_name,
            "kind": kind,
            KEY_NAMESPACE: namespace,
            "assembly": assembly,
            "import_statement": import_statement,
            KEY_CATEGORY: category,
        }

    if canonical is not None:
        payload = build_response_with_context(
            {
                KEY_STATUS: "ok",
                KEY_FOUND: True,
                "found_in": found_in,
                **canonical,
            },
            include_session=True,
        )
        return json_response(payload)

    # Not found - offer substring suggestions to help recover from typos.
    suggestions = []
    type_lower = type_name.lower()
    seen = set()
    for lib in search_order:
        lib_data = getattr(api_index, lib, None)
        if not lib_data:
            continue
        for ent_name in lib_data.get("entities", {}):
            if ent_name in seen or ent_name == type_name:
                continue
            if type_lower in ent_name.lower():
                suggestions.append({KEY_NAME: ent_name, "library": lib})
                seen.add(ent_name)
                if len(suggestions) >= 5:
                    break
        if len(suggestions) >= 5:
            break

    payload = build_response_with_context(
        {
            KEY_STATUS: "ok",
            KEY_FOUND: False,
            "type_name": type_name,
            "suggestions": suggestions,
            KEY_HINT: (
                f"Type '{type_name}' not found in {search_order}. "
                "Try a substring suggestion above, or use flextools_search_by_capability "
                "for natural-language search."
            ),
        },
        include_session=True,
    )
    return json_response(payload)
