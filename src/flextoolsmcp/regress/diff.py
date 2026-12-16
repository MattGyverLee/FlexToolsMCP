"""Baseline vs candidate: a small, deterministic verdict a person or agent can act on."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional, Sequence

from .gold import MUST_NOT_PARSE, MUST_PARSE, GoldEntry, has_reading
from .results import Results, WordResult

_MISSING = WordResult("MISSING", (), True)


def _morphs(readings: Sequence[str]) -> set:
    return {m for r in readings for m in r.split("+")}


def compare(
    base: Results,
    cand: Results,
    gold: Optional[Sequence[GoldEntry]] = None,
    *,
    strict: bool = False,
    max_examples: int = 20,
) -> Dict[str, Any]:
    """Return the verdict.

    ``fail``: a gold violation. ``review``: no violation but some word lost its parse
    (most parses have no human approval, so a loss is a question, not an error), or
    parsed in the baseline and is indeterminate now; ``strict`` turns ``review`` into
    ``fail``. ``pass``: neither.

    Words that hit a cap/timeout in either run are *indeterminate*: they are
    never counted as lost or gained. One that parsed before is also listed in
    ``newly_indeterminate`` (a grammar that makes words time out must not pass), and
    a gold word that is indeterminate fails the check (it could not be confirmed).
    """
    lost, gained, indet, newly_indet, more_ambiguous, lost_readings = [], [], [], [], [], []
    added_r = removed_r = 0
    for word in sorted(base):
        b, c = base[word], cand.get(word, _MISSING)
        if b.indeterminate or c.indeterminate:
            indet.append(word)
            if b.parsed:
                newly_indet.append(word)
        elif b.parsed and not c.parsed:
            lost.append(word)
        elif c.parsed and not b.parsed:
            gained.append(word)
        elif b.parsed and c.parsed and b.readings != c.readings:
            added_r += len(set(c.readings) - set(b.readings))
            removed = sorted(set(b.readings) - set(c.readings))
            removed_r += len(removed)
            if removed:
                lost_readings.append({"word": word, "removed": removed})
            if len(c.readings) > len(b.readings):
                more_ambiguous.append({"word": word, "before": len(b.readings), "after": len(c.readings)})

    violations: List[Dict[str, str]] = []
    for g in gold or ():
        c = cand.get(g.word, _MISSING)
        if c.indeterminate:
            violations.append({"word": g.word, "rule": "indeterminate", "detail": f"status={c.status}"})
        elif g.expect == MUST_PARSE and not c.parsed:
            violations.append({"word": g.word, "rule": "lost-parse"})
        elif g.expect == MUST_NOT_PARSE and c.parsed:
            violations.append({"word": g.word, "rule": "now-parses"})
        elif g.expect == MUST_PARSE:
            for pin in g.pinned:
                if not has_reading(pin, c.readings):
                    violations.append({"word": g.word, "rule": "pinned-reading-missing", "detail": pin})

    def by_morph(words: List[str], source: Results) -> List[List[Any]]:
        # Which morphemes recur across the affected words: the cheap "what broke these" signal.
        counts: Counter = Counter()
        for w in words:
            counts.update(_morphs(source[w].readings))
        return [[m, n] for m, n in counts.most_common(10)]

    verdict = "fail" if violations else ("review" if lost or newly_indet else "pass")
    if strict and verdict == "review":
        verdict = "fail"
    cap = lambda xs: xs[:max_examples]  # noqa: E731
    return {
        "verdict": verdict,
        "counts": {
            "words": len(base),
            "baseline_parsed": sum(r.parsed for r in base.values()),
            "candidate_parsed": sum(cand.get(w, _MISSING).parsed for w in base),
            "lost": len(lost),
            "lost_unambiguous": sum(len(base[w].readings) == 1 for w in lost),
            "gained": len(gained),
            "readings_added": added_r,
            "readings_removed": removed_r,
            "lost_readings": len(lost_readings),
            "more_ambiguous": len(more_ambiguous),
            "indeterminate": len(indet),
            "newly_indeterminate": len(newly_indet),
            "gold_checked": len(gold or ()),
            "gold_violations": len(violations),
        },
        "gold_violations": cap(violations),
        "lost": cap(lost),
        "gained": cap(gained),
        "lost_readings": cap(lost_readings),
        "more_ambiguous": cap(more_ambiguous),
        "indeterminate": cap(indet),
        "newly_indeterminate": cap(newly_indet),
        "lost_by_morph": by_morph(lost, base),
        "gained_by_morph": by_morph(gained, cand),
        "truncated": any(len(x) > max_examples for x in (
            violations, lost, gained, lost_readings, more_ambiguous, indet)),
        "_full": {"lost": lost, "gained": gained, "gold_violations": violations,
                  "lost_readings": lost_readings, "more_ambiguous": more_ambiguous,
                  "indeterminate": indet, "newly_indeterminate": newly_indet},
    }
