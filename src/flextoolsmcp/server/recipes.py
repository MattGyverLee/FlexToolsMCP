#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Recipe serving helpers (issue #52).

Recipes are curated, runnable, bare-snippet starting points for the ~20
dominant search intents (see ``curated_recipes.CURATED_RECIPES``, the
single source of truth). This module answers two questions for the
handlers in ``server.handlers.api``:

  1. ``search_by_capability``: does the query match a recipe closely enough
     to attach the FULL recipe to the top hit? (one recipe max per response)
  2. ``find_examples``: do the ``operation_type``/``object_type`` filters
     match any recipes? (returned as a list, thinner rows -- callers
     already filtered by shape)

Matching is deliberately simple (substring / token overlap over
``match_terms``, ``entities``, ``operations``) -- the same style as
``worked_examples.py`` -- rather than another synonym-expansion pass,
since recipes are a much smaller, curated set than the full method index.
"""

import math
import re
from typing import Any, Callable, Dict, List, Optional

try:
    from ..curated_recipes import CURATED_RECIPES
except (ImportError, ValueError) as _curated_first:  # pragma: no cover - script-mode fallback
    try:
        from curated_recipes import CURATED_RECIPES
    except (ImportError, ValueError) as _curated_second:
        raise _curated_second from _curated_first

try:
    from ..recipe_files import extract_code_terms as _extract_code_terms
except (ImportError, ValueError) as _recipe_files_first:  # pragma: no cover - script-mode fallback
    try:
        from recipe_files import extract_code_terms as _extract_code_terms
    except (ImportError, ValueError) as _recipe_files_second:
        raise _recipe_files_second from _recipe_files_first


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _words(text: str) -> set:
    return set(_normalize(text).split())


# ---------------------------------------------------------------------------
# Unified ranked search (unified-recipes Phase 3, FR-020/FR-021, research R10).
# The old first-match attachment above is kept byte-identical (FR-022); the
# ranker below feeds only the new `recipes` keys.
# ---------------------------------------------------------------------------

STOPWORDS = frozenset({
    "the", "a", "all", "with", "their", "of", "for", "to", "and",
    "my", "in", "on", "which", "what", "how",
})

TASK_WEIGHT = 2.0
CODE_WEIGHT = 1.5
OBJECT_WEIGHT = 0.25
PHRASE_WEIGHT = 4.0
FLOOR_WORD_SCORE = 2.0
CLEAR_MIN_SCORE = 3.0
CLEAR_RATIO = 1.5
SHIPPED_BOOST = 1.0

RECIPES_HINT = (
    "Several recipes match; refine the query or fetch one with "
    "flextools_list_recipes(recipe_id=...)"
)

# Pluggable local-recipe provider (US2: wired to local_recipes store).
# Tests inject records directly via search_recipes(local_recipes=[...]).
_LOCAL_PROVIDER: Optional[Callable[[], List[Dict[str, Any]]]] = None


def set_local_recipe_provider(fn: Optional[Callable[[], List[Dict[str, Any]]]]) -> None:
    global _LOCAL_PROVIDER
    _LOCAL_PROVIDER = fn


def _import_local_recipes_module():
    """Dual-mode import for the local recipe store (package vs script mode)."""
    try:
        from . import local_recipes as _lr  # type: ignore
        return _lr
    except (ImportError, ValueError) as first_exc:
        try:
            from server import local_recipes as _lr  # type: ignore
            return _lr
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc


def _default_local_records() -> List[Dict[str, Any]]:
    """US2 seam: load local recipes from the store (best-effort)."""
    try:
        _lr = _import_local_recipes_module()
        try:
            rows = _lr.load_local_recipes()
        except Exception:
            return []
        return rows if isinstance(rows, list) else []
    except (ImportError, ValueError):
        raise
    except Exception:
        return []


def _singularize(word: str) -> str:
    w = word
    if len(w) <= 3:
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    low = w.lower()
    if low.endswith(("sses", "xes", "zes", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def tokenize(text: str) -> List[str]:
    out: List[str] = []
    for raw in re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split():
        if not raw or raw in STOPWORDS:
            continue
        out.append(_singularize(raw))
    return out


def tokenize_set(text: str) -> set:
    return set(tokenize(text))


def _split_entity(name: str) -> List[str]:
    parts = str(name).split("_")
    terms: List[str] = []
    for part in parts:
        spaced = re.sub(
            r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", part
        )
        for tok in spaced.split():
            low = tok.lower()
            if low and low not in STOPWORDS:
                terms.append(_singularize(low))
    return terms


def _object_words(recipe: Dict[str, Any]) -> set:
    words: set = set()
    for ent in recipe.get("entities", []) or []:
        words.update(_split_entity(ent))
    for tok in re.sub(r"[^a-z0-9]+", " ", str(recipe.get("id", "")).lower()).split():
        if tok and tok not in STOPWORDS:
            words.add(_singularize(tok))
    return words


def _code_words(recipe: Dict[str, Any]) -> set:
    terms = recipe.get("code_terms")
    if not terms:
        code = recipe.get("code", "") or ""
        if _extract_code_terms is not None:
            try:
                terms = _extract_code_terms(code)
            except Exception:
                terms = []
        else:
            terms = []
    words: set = set()
    for t in terms or []:
        low = str(t).lower()
        if low and low not in STOPWORDS:
            words.add(_singularize(low))
    return words


def _task_words(recipe: Dict[str, Any]) -> set:
    words: set = set()
    intent = recipe.get("intent") or ""
    words.update(tokenize_set(intent))
    for term in recipe.get("match_terms", []) or []:
        words.update(tokenize_set(term))
    return words


def _match_phrases(recipe: Dict[str, Any]) -> List[set]:
    phrases: List[set] = []
    for term in recipe.get("match_terms", []) or []:
        toks = tokenize_set(term)
        if toks:
            phrases.append(toks)
    return phrases


def compute_idf(recipes: Dict[str, Dict[str, Any]]) -> Dict[str, float]:
    n = len(recipes)
    if n == 0:
        return {}
    df: Dict[str, int] = {}
    for recipe in recipes.values():
        vocab = _task_words(recipe) | _code_words(recipe) | _object_words(recipe)
        for w in vocab:
            df[w] = df.get(w, 0) + 1
    return {w: math.log(1.0 + n / c) for w, c in df.items()}


def _local_boost(recipe: Dict[str, Any]) -> float:
    try:
        use_count = int(recipe.get("use_count", 0) or 0)
    except Exception:
        use_count = 0
    return min(2.0, 0.5 * math.log2(1.0 + max(0, use_count)))


def _is_shipped(recipe: Dict[str, Any]) -> bool:
    return str(recipe.get("source", "curated")) in ("curated", "shipped")


def _score_one(query_words: set, recipe: Dict[str, Any],
               idf: Dict[str, float]) -> Dict[str, Any]:
    task = _task_words(recipe)
    code = _code_words(recipe)
    objects = _object_words(recipe)
    phrases = _match_phrases(recipe)
    phrase_score = 0.0
    has_phrase = False
    for phrase in phrases:
        if phrase and phrase.issubset(query_words):
            has_phrase = True
            mean_idf = sum(idf.get(w, 0.0) for w in phrase) / len(phrase)
            phrase_score += PHRASE_WEIGHT * mean_idf
    word_score = 0.0
    non_object = False
    for q in query_words:
        if q in task:
            word_score += idf.get(q, 0.0) * TASK_WEIGHT
            non_object = True
        elif q in code:
            word_score += idf.get(q, 0.0) * CODE_WEIGHT
            non_object = True
        elif q in objects:
            word_score += idf.get(q, 0.0) * OBJECT_WEIGHT
    if phrase_score > 0:
        # A phrase hit is itself a non-object (task-text) contribution.
        non_object = True
    total = phrase_score + word_score
    if _is_shipped(recipe):
        total += SHIPPED_BOOST
    else:
        total += _local_boost(recipe)
        intent = recipe.get("intent")
        if intent is None or not str(intent).strip():
            total -= 1.0
    return {
        "total": total,
        "word_score": word_score,
        "has_phrase": has_phrase,
        "non_object": non_object,
    }


def _all_ranked_recipes(local_recipes: Optional[List[Dict[str, Any]]] = None
                        ) -> Dict[str, Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = dict(CURATED_RECIPES)
    locals_list: List[Dict[str, Any]] = []
    if local_recipes is not None:
        locals_list = local_recipes
    elif _LOCAL_PROVIDER is not None:
        try:
            locals_list = _LOCAL_PROVIDER() or []
        except Exception:
            locals_list = []
    for rec in locals_list:
        rid = rec.get("id")
        if rid and rid not in merged:
            merged[rid] = rec
    return merged


def rank_recipes(query: str,
                 recipes: Optional[Dict[str, Dict[str, Any]]] = None,
                 local_recipes: Optional[List[Dict[str, Any]]] = None
                 ) -> List[Dict[str, Any]]:
    if recipes is None:
        recipes = _all_ranked_recipes(local_recipes)
    query_words = set(tokenize(query))
    if not query_words or not recipes:
        return []
    idf = compute_idf(recipes)
    scored: List[Dict[str, Any]] = []
    for rid, recipe in recipes.items():
        s = _score_one(query_words, recipe, idf)
        # Floor (R10): a phrase hit, or a real word match whose boosted total
        # clears the floor. Requiring word_score > 0 keeps boost-only rows
        # (e.g. a high-use local recipe for a nonsense query) out while
        # letting object-word queries like "entry" through via task/code hits.
        if not s["has_phrase"] and not (s["word_score"] > 0 and s["total"] >= FLOOR_WORD_SCORE):
            continue
        scored.append({
            "id": rid,
            "_score": s["total"],
            "_has_phrase": s["has_phrase"],
            "_non_object": s["non_object"],
            "recipe": recipe,
        })
    scored.sort(key=lambda r: (-r["_score"],
                               0 if _is_shipped(r["recipe"]) else 1,
                               r["id"]))
    return scored


def _compact_params(params: Any) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for p in params or []:
        if not isinstance(p, dict):
            continue
        default = str(p.get("default", ""))
        if len(default) > 60:
            default = default[:60] + "..."
        rows.append({
            "name": str(p.get("name", "")),
            "default": default,
            "description": str(p.get("description", "")),
        })
    return rows


def _shipped_label(recipe: Dict[str, Any]) -> str:
    return "shipped" if _is_shipped(recipe) else "local"


def to_compact_row(recipe_id: str, recipe: Dict[str, Any], score: float,
                   code_at: Optional[str] = None) -> Dict[str, Any]:
    label = _shipped_label(recipe)
    row: Dict[str, Any] = {
        "id": recipe_id,
        "intent": recipe.get("intent") or "",
        "source": label,
        "requires_write": bool(recipe.get("requires_write", False)),
        "params": _compact_params(recipe.get("params", [])),
        "entities": list(recipe.get("entities", []) or []),
        "use_count": None if label == "shipped" else int(recipe.get("use_count", 0) or 0),
        "last_used": None if label == "shipped" else recipe.get("last_used"),
        "score": score,
    }
    if code_at:
        row["code_at"] = code_at
    return row


def to_full_row(recipe_id: str, recipe: Dict[str, Any], score: float,
                code_at: Optional[str] = None) -> Dict[str, Any]:
    row = to_compact_row(recipe_id, recipe, score, code_at=code_at)
    if code_at:
        return row
    row["code"] = recipe.get("code", "")
    row["notes"] = recipe.get("notes", "")
    row["match_terms"] = list(recipe.get("match_terms", []) or [])
    row["operations"] = list(recipe.get("operations", []) or [])
    if recipe.get("origin") is not None:
        row["origin"] = recipe.get("origin")
    if recipe.get("verified_against") is not None:
        row["verified_against"] = recipe.get("verified_against")
    return row


def search_recipes(query: str,
                   local_recipes: Optional[List[Dict[str, Any]]] = None,
                   legacy_recipe_id: Optional[str] = None,
                   limit: int = 3) -> Dict[str, Any]:
    ranked = rank_recipes(query, local_recipes=local_recipes)
    rows_all = ranked[: max(0, limit)]
    if not rows_all:
        return {"recipes": [], "recipes_count": 0, "recipes_ambiguous": False}
    top = rows_all[0]
    second_score = rows_all[1]["_score"] if len(rows_all) > 1 else None
    clear = (
        top["_score"] >= CLEAR_MIN_SCORE
        and top["_non_object"]
        and (second_score is None or top["_score"] >= CLEAR_RATIO * second_score)
    )
    rows: List[Dict[str, Any]] = []
    for i, entry in enumerate(rows_all):
        rid = entry["id"]
        recipe = entry["recipe"]
        score = entry["_score"]
        if i == 0 and clear:
            if legacy_recipe_id is not None and rid == legacy_recipe_id:
                rows.append(to_compact_row(rid, recipe, score,
                                           code_at="results[0].recipe"))
            else:
                rows.append(to_full_row(rid, recipe, score))
        else:
            rows.append(to_compact_row(rid, recipe, score))
    ambiguous = not clear
    result: Dict[str, Any] = {
        "recipes": rows,
        "recipes_count": len(rows),
        "recipes_ambiguous": ambiguous,
    }
    if ambiguous:
        result["recipes_hint"] = RECIPES_HINT
    return result


def _recipe_matches_query(recipe: Dict[str, Any], query_words: set) -> bool:
    """True if all the (non-trivial) words of some match_term appear
    somewhere in the query's word set.

    Word-set containment rather than a raw substring test: match_terms are
    written as short canonical phrases ("list entries"), but real queries
    interpose other words ("list ALL entries WITH their glosses") -- a
    substring test would miss that. Order/adjacency doesn't matter, only
    that every word the term contributes is present in the query.
    """
    for term in recipe.get("match_terms", []):
        term_words = _words(term)
        if term_words and term_words.issubset(query_words):
            return True
    return False


def find_recipe_for_search(query: str) -> Optional[Dict[str, Any]]:
    """Return the single best-matching recipe for a search_by_capability query.

    Matches when some recipe's ``match_terms`` overlap the (normalized)
    query text. The curated recipe set's match_terms are written to cover
    the same high-frequency phrases as ``CANONICAL_INTENTS`` (list entries,
    list texts, list wordforms, sense gloss, ...), so a query that lands in
    the canonical-intent tier will, in practice, also match a recipe here --
    satisfying the spec's "canonical-intent tier OR match_terms overlap"
    condition without needing a second, entity-based lookup path.

    Returns None when no recipe matches. Only ever returns one recipe (the
    first match in declaration order) -- callers attach it to the TOP hit
    only, per the spec ("one recipe max per response").
    """
    query_words = _words(query)
    if not query_words:
        return None

    for recipe_id, recipe in CURATED_RECIPES.items():
        if _recipe_matches_query(recipe, query_words):
            return {"id": recipe_id, **recipe}

    return None


def find_recipes_for_examples(
    operation_type: str = "",
    object_type: str = "",
    max_results: int = 5,
) -> List[Dict[str, Any]]:
    """Return recipes matching find_examples' operation_type/object_type filters.

    Both filters are optional; an empty filter matches everything for that
    dimension. object_type is matched case-insensitively against the
    recipe's ``entities`` list (substring both ways, e.g. "Sense" matches
    "LexSense"). operation_type is matched against the recipe's
    ``operations`` list the same way.
    """
    object_type_lower = object_type.lower() if object_type else None
    operation_type_lower = operation_type.lower() if operation_type else None

    if not object_type_lower and not operation_type_lower:
        return []

    matches: List[Dict[str, Any]] = []
    for recipe_id, recipe in CURATED_RECIPES.items():
        if object_type_lower:
            entities_lower = [e.lower() for e in recipe.get("entities", [])]
            if not any(object_type_lower in e or e in object_type_lower for e in entities_lower):
                continue
        if operation_type_lower:
            operations_lower = [o.lower() for o in recipe.get("operations", [])]
            if not any(operation_type_lower in o or o in operation_type_lower for o in operations_lower):
                continue
        matches.append({"id": recipe_id, **recipe})
        if len(matches) >= max_results:
            break

    return matches


# ---------------------------------------------------------------------------
# Issue #335: put library recipes in front of the model.
#
# Logs showed recipes nested under `results[0].recipe` / `recipes` were never
# opened: 0 of 26 run_module calls started from one. These helpers back three
# surfaces -- a top-level `recommended_recipe` on search_by_capability,
# "closest recipes: ..." in run_module failure next_steps, and a non-blocking
# `recipe_hint` when a run's user_intent matches a library recipe the code is
# not from. Only shipped ("library") recipes are recommended: local-* rows are
# unreviewed auto-captures (issue #309).
# ---------------------------------------------------------------------------

# A recommendation must be a clear, task-word win over the next library
# recipe. Calibrated on the 2026-09-30 log queries: "create a new lexical
# entry" (17.6, phrase hit, over a 15.3 word-overlap runner-up), "find or
# create a lexentry by headword" (24.5 vs 12.5) and "list entries" (9.9,
# phrase hit) recommend; "get gloss of sense" (9.2 tie) and the object-only
# "entry" (2.7) do not.
RECOMMEND_PHRASE_MIN_SCORE = 8.0
RECOMMEND_MIN_SCORE = 15.0
RECOMMEND_RATIO = 1.3

# Fraction of a recipe's significant lines (outside PARAMS) that must appear
# in submitted code for the code to count as "from" that recipe.
_FROM_RECIPE_LINE_RATIO = 0.6
# Query verbs that mean "change the data": recommend_recipe never answers
# them with a read-only recipe (tokenize() forms, so singularized).
WRITE_INTENT_VERBS = frozenset({
    "add", "change", "clear", "create", "delete", "edit", "fix", "insert",
    "merge", "modify", "move", "remove", "rename", "replace", "set",
    "update", "write",
})


def _shipped_recipes() -> Dict[str, Dict[str, Any]]:
    return {rid: r for rid, r in CURATED_RECIPES.items() if _is_shipped(r)}


def recipe_how_to_run(recipe_id: str, requires_write: bool) -> str:
    """One-line instruction for running a library recipe unchanged."""
    steps = (
        f'flextools_list_recipes(recipe_id="{recipe_id}") for the code; edit only '
        "the values inside # --- PARAMS --- ... # --- END PARAMS ---; run it with "
        'flextools_run_module(source="existing", user_intent=...)'
    )
    if requires_write:
        steps += (
            "; it writes, so dry-run first (write_enabled=False), then "
            "write_enabled=True plus confirmed=True"
        )
    return steps + "."


def _query_text(intent_or_code: str) -> str:
    """Turn code into a word query (its call/attribute terms); pass text through."""
    text = intent_or_code or ""
    if "\n" in text or "project." in text:
        try:
            import ast as _ast
            _ast.parse(text)
        except SyntaxError:
            return text
        if _extract_code_terms is not None:
            try:
                return " ".join(_extract_code_terms(text))
            except Exception:
                return text
    return text


def closest_recipes(intent_or_code: str, k: int = 3) -> List[Dict[str, Any]]:
    """Up to ``k`` library recipes nearest an intent sentence or a code body.

    Rows are ``{id, intent, requires_write, score}`` -- no ``code``, so they
    can ride on any response without breaking the at-most-one-code-body rule.
    Never raises; returns ``[]`` when nothing clears the ranker's floor.
    """
    try:
        ranked = rank_recipes(_query_text(intent_or_code),
                              recipes=_shipped_recipes())
    except Exception:
        return []
    rows: List[Dict[str, Any]] = []
    for entry in ranked[: max(0, k)]:
        recipe = entry["recipe"]
        rows.append({
            "id": entry["id"],
            "intent": recipe.get("intent") or "",
            "requires_write": bool(recipe.get("requires_write", False)),
            "score": round(entry["_score"], 2),
        })
    return rows


def closest_recipes_step(intent_or_code: str, k: int = 3,
                         rows: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    """``next_steps`` line naming the closest library recipes, or None.

    ``rows`` (from closest_recipes) skips the re-rank when already in hand.
    """
    if rows is None:
        rows = closest_recipes(intent_or_code, k)
    if not rows:
        return None
    names = ", ".join(f"{r['id']} ({r['intent']})" for r in rows)
    return (
        f"closest recipes: {names}. Start from one instead of rewriting: "
        'flextools_list_recipes(recipe_id="...") gives the code; edit only its '
        'PARAMS block and run with source="existing".'
    )


def recommend_recipe(query: str) -> Optional[Dict[str, Any]]:
    """The library recipe to recommend for ``query``, or None.

    Returned shape: ``{id, intent, params, requires_write, how_to_run}``
    (compact params, no ``code``). Requires a clear winner among shipped
    recipes: a match_terms phrase hit at RECOMMEND_PHRASE_MIN_SCORE, or a
    RECOMMEND_MIN_SCORE total, driven by task/code words (not object words
    alone) and RECOMMEND_RATIO ahead of the runner-up -- except that a phrase
    hit over a runner-up without one only has to lead. A query with a
    WRITE_INTENT_VERBS word never gets a read-only recipe.
    """
    try:
        ranked = rank_recipes(query or "", recipes=_shipped_recipes())
    except Exception:
        return None
    if not ranked:
        return None
    top = ranked[0]
    if not top["_non_object"]:
        return None
    score = top["_score"]
    floor = RECOMMEND_PHRASE_MIN_SCORE if top["_has_phrase"] else RECOMMEND_MIN_SCORE
    if score < floor:
        return None
    if len(ranked) > 1:
        runner_up = ranked[1]
        if top["_has_phrase"] and not runner_up["_has_phrase"]:
            # A phrase hit over a word-overlap runner-up only needs to lead.
            if score <= runner_up["_score"]:
                return None
        elif score < RECOMMEND_RATIO * runner_up["_score"]:
            return None
    recipe = top["recipe"]
    requires_write = bool(recipe.get("requires_write", False))
    if not requires_write and tokenize_set(query) & WRITE_INTENT_VERBS:
        # A read-only recipe is not the answer to "delete/merge/set ...".
        return None
    return {
        "id": top["id"],
        "intent": recipe.get("intent") or "",
        "params": _compact_params(recipe.get("params", [])),
        "requires_write": requires_write,
        "how_to_run": recipe_how_to_run(top["id"], requires_write),
    }


def _significant_lines(code: str) -> List[str]:
    """Stripped non-blank, non-comment lines outside the PARAMS block."""
    lines: List[str] = []
    in_params = False
    for raw in (code or "").splitlines():
        line = raw.strip()
        if line == "# --- PARAMS ---":
            in_params = True
            continue
        if line == "# --- END PARAMS ---":
            in_params = False
            continue
        if in_params or not line or line.startswith("#"):
            continue
        lines.append(line)
    return lines


def code_is_from_recipe(code: str, recipe: Dict[str, Any]) -> bool:
    """True when ``code`` reuses most of ``recipe``'s body (PARAMS excluded)."""
    wanted = _significant_lines(recipe.get("code", "") or "")
    if not wanted:
        return False
    have = set(_significant_lines(code))
    hits = sum(1 for ln in wanted if ln in have)
    return hits >= _FROM_RECIPE_LINE_RATIO * len(wanted)


def _recipe_body_overlap(code: str, recipe: Dict[str, Any]) -> tuple[int, int]:
    """Non-PARAMS line hits vs total significant lines in ``recipe``'s body."""
    wanted = _significant_lines(recipe.get("code", "") or "")
    if not wanted:
        return 0, 0
    have = set(_significant_lines(code))
    hits = sum(1 for ln in wanted if ln in have)
    return hits, len(wanted)


def _iter_known_recipes() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = list(CURATED_RECIPES.values())
    try:
        _local = _import_local_recipes_module()
        rows.extend(_local.load_local_recipes() or [])
    except (ImportError, ValueError):
        raise
    except Exception:
        pass
    return rows


# Lines present in more than this share of known recipes are boilerplate
# (e.g. ``if modifyAllowed:``, in ~41% of shipped recipes) and carry no
# identity signal. Distinctive lines are the identity signal; lines in no
# known recipe are the unknown (delta) signal.
_SPECIFICITY_MAX_SHARE = 0.25
# Distinct distinctive lines shared with one recipe that establish the code
# *is* that recipe (as opposed to coincidentally sharing boilerplate).
_MIN_DISTINCTIVE_SHARED = 3


def _known_recipes_with_origin() -> List[tuple]:
    """Known recipes as ``(recipe_id, origin, recipe)`` rows.

    ``origin`` is ``"shipped"`` for curated recipes and ``"local"`` for
    session captures, so a revocation diagnostic can say which matched.
    """
    rows: List[tuple] = [
        (rid, "shipped" if _is_shipped(r) else "local", r)
        for rid, r in CURATED_RECIPES.items()
    ]
    try:
        _local = _import_local_recipes_module()
        for row in _local.load_local_recipes() or []:
            rows.append((str(row.get("id") or "local"), "local", row))
    except (ImportError, ValueError):
        raise
    except Exception:
        pass
    return rows


def _generic_lines(known: List[tuple]) -> set:
    """Significant lines present in >25% of known recipes (boilerplate)."""
    counts: Dict[str, int] = {}
    for _rid, _origin, recipe in known:
        for line in set(_significant_lines(recipe.get("code", "") or "")):
            counts[line] = counts.get(line, 0) + 1
    if not known:
        return set()
    return {ln for ln, n in counts.items() if n > _SPECIFICITY_MAX_SHARE * len(known)}


def _recipe_match_stats(code: str, recipe: Dict[str, Any],
                        generic: set) -> Dict[str, Any]:
    """Per-recipe overlap stats, distinct-counted, for submitted ``code``."""
    wanted = _significant_lines(recipe.get("code", "") or "")
    wanted_distinct = set(wanted)
    have = set(_significant_lines(code or ""))
    # Occurrence hits keep the 0.6 pass-branch ratio exactly as before.
    hits = sum(1 for ln in wanted if ln in have)
    distinctive = (have & wanted_distinct) - generic
    return {
        "total": len(wanted),
        "distinct_total": len(wanted_distinct),
        "hits": hits,
        "ratio": (hits / len(wanted)) if wanted else 0.0,
        "distinctive_hits": len(distinctive),
        "matched_lines": sorted(distinctive),
        # Delta vs THIS recipe: submitted lines it does not contain, minus
        # generic lines (which are ignored as signal by design).
        "unknown_lines": sorted((have - wanted_distinct) - generic),
    }


def existing_source_discovery_assessment(code: str) -> Optional[Dict[str, Any]]:
    """Revocation diagnostic for ``source='existing'`` (S-P1-3), or None.

    Returns None when the skip is allowed. Otherwise returns the best
    match: ``recipe_id``, ``origin`` (shipped/local), ``hits``/``total``
    (distinctive matched lines vs the recipe's distinct significant lines),
    ``ratio`` (the unchanged 0.6-branch ratio), ``matched_lines``,
    ``unknown_lines`` (the delta), and ``reasons``.

    Framing is per-recipe, against the best-matching single recipe, so the
    delta only gates code that already *is* a known recipe: a recipe is an
    identity match when it shares >= ``_MIN_DISTINCTIVE_SHARED`` distinct
    distinctive lines or reaches the 0.6 ratio. Code with no identity match
    is not an altered recipe -- unknown lines alone never gate it. When an
    identity match exists, the skip is revoked if the match is a partial
    match below the ratio, or if the delta is non-empty (any unknown
    distinctive line closes the additive-tamper hole: >=60% of a short
    recipe plus extra lines no longer auto-passes).

    Stated limit, honestly: deletion-only tamper (lines removed, none
    added) still passes -- ratio stays >=0.6 with an empty delta -- as does
    a substitution whose replacement line is generic or already in the
    recipe. Line overlap cannot catch those; only a body hash could.
    """
    known = _known_recipes_with_origin()
    if not known:
        return None
    generic = _generic_lines(known)
    stats = []
    for rid, origin, recipe in known:
        st = _recipe_match_stats(code, recipe, generic)
        if st["total"] == 0:
            continue
        st["recipe_id"] = rid
        st["origin"] = origin
        stats.append(st)
    # Faithful reuse with no delta: the 0.6 pass branch, unchanged.
    for st in stats:
        if st["ratio"] >= _FROM_RECIPE_LINE_RATIO and not st["unknown_lines"]:
            return None
    # Best single recipe: most distinctive shared lines, then highest ratio.
    best = max(stats, key=lambda s: (s["distinctive_hits"], s["ratio"]),
               default=None)
    if best is None:
        return None
    is_identity = (
        best["distinctive_hits"] >= _MIN_DISTINCTIVE_SHARED
        or best["ratio"] >= _FROM_RECIPE_LINE_RATIO
    )
    if not is_identity:
        return None
    reasons = []
    if best["ratio"] < _FROM_RECIPE_LINE_RATIO:
        reasons.append("partial_match_below_ratio")
    if best["unknown_lines"]:
        reasons.append("unknown_delta")
    if not reasons:
        # Identity via >=3 distinctive lines at/above the ratio is the
        # faithful case, already returned above; unreachable in practice.
        return None
    return {
        "recipe_id": best["recipe_id"],
        "origin": best["origin"],
        "hits": best["distinctive_hits"],
        "total": best["distinct_total"],
        "ratio": round(best["ratio"], 3),
        "matched_lines": best["matched_lines"],
        "unknown_lines": best["unknown_lines"],
        "reasons": reasons,
    }


def existing_source_revocation_summary(assessment: Dict[str, Any]) -> str:
    """One-line human-readable form of an assessment, for logs/errors.

    The assessment dict itself carries the full matched/unknown lists; the
    summary truncates them so a log line stays readable.
    """
    unknown = assessment.get("unknown_lines") or []
    matched = assessment.get("matched_lines") or []
    shown_matched = matched[:5]
    if len(matched) > 5:
        shown_matched = shown_matched + [f"+{len(matched) - 5} more"]
    text = (
        f"best match recipe '{assessment.get('recipe_id')}' "
        f"({assessment.get('origin')}): {assessment.get('hits')}/"
        f"{assessment.get('total')} distinct lines, ratio "
        f"{assessment.get('ratio')}; reasons: "
        f"{','.join(assessment.get('reasons') or [])}; "
        f"matched: {shown_matched}"
    )
    if unknown:
        shown_unknown = unknown[:10]
        if len(unknown) > 10:
            shown_unknown = shown_unknown + [f"+{len(unknown) - 10} more"]
        text += f"; unknown lines (delta): {shown_unknown}"
    return text


def existing_source_allows_discovery_skip(code: str) -> bool:
    """Whether ``source='existing'`` may skip API-discovery gates (S-P1-3).

    Faithful recipe reuse (>= ``_FROM_RECIPE_LINE_RATIO`` of a known recipe's
    body, with no unknown delta) and code with no identity match (human
    paste from disk, or a snippet sharing only boilerplate / 1-2 lines)
    may skip. A partial match (>=3 distinct distinctive lines below the
    ratio) or an identity match with an unknown delta must run the
    discovery gates even when the caller passes ``source='existing'``.
    See ``existing_source_discovery_assessment`` for the full framing and
    its stated limits.
    """
    return existing_source_discovery_assessment(code or "") is None


def local_recipe_how_to_run(recipe_id: str, requires_write: bool) -> str:
    """Run guidance for a local capture -- distinct from shipped trust framing."""
    base = recipe_how_to_run(recipe_id, requires_write)
    return (
        f"{base[:-1] if base.endswith('.') else base} "
        "(local capture from a prior session -- not shipped-validated; review the "
        "full code before reuse; prefer a shipped recipe when one fits)."
    )


def recipe_hint_for_run(user_intent: Optional[str], code: str) -> Optional[Dict[str, Any]]:
    """Non-blocking run_module hint when ``user_intent`` strongly matches a
    library recipe that ``code`` is not from; None otherwise. Never raises."""
    try:
        if not user_intent or not str(user_intent).strip():
            return None
        rec = recommend_recipe(str(user_intent))
        if rec is None:
            return None
        recipe = CURATED_RECIPES.get(rec["id"]) or {}
        if code_is_from_recipe(code, recipe):
            return None
        return {
            "id": rec["id"],
            "intent": rec["intent"],
            "requires_write": rec["requires_write"],
            "how_to_run": rec["how_to_run"],
            "message": (
                f"Library recipe '{rec['id']}' ({rec['intent']}) matches this "
                "user_intent, but this code is not from it. If this run fails "
                "or needs rework, start from the recipe instead."
            ),
        }
    except Exception:
        return None
