"""The gold list: words whose behaviour a change must not break.

TSV, one word per line, ``#`` comments allowed::

    word <TAB> must-parse | must-not-parse [<TAB> pinned reading ...]

Each extra column pins one reading signature that must stay among the word's
readings (the "preferred parse"); ``entry:*`` in a pin accepts any MSA of that
entry, and ``entry:*:inflType`` any MSA with that inflection type.
``seed-gold`` writes the human-approved analyses (the Test Bed equivalent); add ``must-not-parse`` lines by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Set, Tuple

from .corpus import norm
from .results import Results

MUST_PARSE, MUST_NOT_PARSE = "must-parse", "must-not-parse"


@dataclass(frozen=True)
class GoldEntry:
    word: str
    expect: str
    pinned: Tuple[str, ...] = ()


def load(path: Path) -> List[GoldEntry]:
    entries: List[GoldEntry] = []
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        f = raw.split("\t")
        if len(f) < 2 or f[1] not in (MUST_PARSE, MUST_NOT_PARSE):
            raise ValueError(f"{path}:{n}: expected '<word><TAB>must-parse|must-not-parse[<TAB>reading...]'")
        if f[1] == MUST_NOT_PARSE and len(f) > 2:
            raise ValueError(f"{path}:{n}: a must-not-parse word cannot pin readings")
        entries.append(GoldEntry(norm(f[0]), f[1], tuple(x for x in f[2:] if x)))
    return entries


def _morph_matches(pin: str, morph: str) -> bool:
    if pin == morph:
        return True
    entry, msa, *infl = pin.split(":")
    m_entry, _, *m_infl = morph.split(":")
    return msa == "*" and entry == m_entry and (not infl or infl == m_infl)


def matches(pin: str, reading: str) -> bool:
    """Does ``reading`` satisfy ``pin``? ``entry:*`` accepts any MSA of that entry;
    ``entry:*:inflType`` also requires the inflection type."""
    ps, rs = pin.split("+"), reading.split("+")
    return len(ps) == len(rs) and all(_morph_matches(p, r) for p, r in zip(ps, rs, strict=True))


def has_reading(pin: str, readings: Iterable[str]) -> bool:
    return any(matches(pin, r) for r in readings)


def from_approved(
    base: Results, approved: Dict[str, Set[str]], must_not_parse: Iterable[str] = ()
) -> Tuple[List[GoldEntry], List[GoldEntry]]:
    """The Test Bed equivalent: human-approved analyses, pinned to their readings.

    Returns ``(gold, todo)``. An approved reading the baseline already produces is a
    regression guard (gold). One it does not produce is a current failure, a fix
    target rather than a regression, so it goes to ``todo`` and never into gold.
    ``must_not_parse`` words (never ones with an approved analysis) follow the same
    rule: guarded if the baseline already rejects them, otherwise a todo. A missing or
    indeterminate (capped, timed out) result confirms neither, so it is a todo too.
    """
    gold_entries: List[GoldEntry] = []
    todo: List[GoldEntry] = []
    for word in sorted(approved):
        have = base[word].readings if word in base and base[word].parsed else ()
        keep = tuple(sorted(p for p in approved[word] if has_reading(p, have)))
        miss = tuple(sorted(p for p in approved[word] if not has_reading(p, have)))
        if keep:
            gold_entries.append(GoldEntry(word, MUST_PARSE, keep))
        if miss:
            todo.append(GoldEntry(word, MUST_PARSE, miss))
    for w in sorted(set(must_not_parse) - set(approved)):
        # Only guard what the baseline already gets right; a "must not parse" word that
        # parses today is an over-generation to fix, so it is a todo, not a gold line.
        rejected = w in base and not base[w].indeterminate and not base[w].parsed
        (gold_entries if rejected else todo).append(GoldEntry(w, MUST_NOT_PARSE))
    return gold_entries, todo


def seed(base: Results, pin_unambiguous: bool = False) -> List[GoldEntry]:
    """Snapshot guard: every word that parses in the baseline becomes must-parse.

    This freezes current behaviour, wrong parses included, so a fix for
    over-generation will trip it. Use ``from_approved`` for the real gold list;
    this is for refactors that must not change anything.
    """
    out = []
    for word in sorted(base):
        r = base[word]
        if r.parsed:
            out.append(GoldEntry(word, MUST_PARSE, r.readings if pin_unambiguous and len(r.readings) == 1 else ()))
    return out


def write(path: Path, entries: List[GoldEntry]) -> None:
    lines = ["# word<TAB>must-parse|must-not-parse[<TAB>pinned reading...]"]
    lines += ["\t".join((e.word, e.expect, *e.pinned)) for e in entries]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
