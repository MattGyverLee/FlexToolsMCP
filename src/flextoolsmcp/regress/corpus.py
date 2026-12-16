"""Read words and human-approved analyses straight from a project's ``.fwdata``.

All words are NFD (FieldWorks' storage form) and keep their case: PanGloss
matches case itself, and ``str.lower`` is wrong for some languages (Turkish I).
"""

from __future__ import annotations

import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple

_JOINERS = "'’ʼ-"  # apostrophes and hyphen: word-internal only


def norm(text: str) -> str:
    return unicodedata.normalize("NFD", text)


def tokenize(text: str) -> Iterator[str]:
    """Words = letters and combining marks, with a joiner allowed *between* them."""
    word: List[str] = []

    def is_wordchar(ch: str) -> bool:
        return unicodedata.category(ch)[0] in "LM"

    chars = norm(text)
    for i, ch in enumerate(chars):
        if is_wordchar(ch):
            word.append(ch)
        elif ch in _JOINERS and word and i + 1 < len(chars) and is_wordchar(chars[i + 1]):
            word.append(ch)
        elif word:
            yield "".join(word)
            word = []
    if word:
        yield "".join(word)


def _runs(el: ET.Element) -> List[Tuple[str, str]]:
    s = el.find("Contents/Str")
    return [(r.get("ws") or "", r.text or "") for r in s.findall("Run")] if s is not None else []


def _vernacular(el: ET.Element) -> Optional[str]:
    toks = (el.findtext("CurVernWss/Uni") or "").split()
    return toks[0] if toks else None


def words(fwdata: Path, text_filter: Optional[str] = None) -> List[str]:
    """Sorted unique vernacular words; ``text_filter`` is a case-insensitive text-name substring."""
    texts: Dict[str, Tuple[str, Optional[str]]] = {}
    paragraphs: Dict[str, List[str]] = {}
    paras: Dict[str, List[Tuple[str, str]]] = {}
    vern: Optional[str] = None
    for _, el in ET.iterparse(str(fwdata), events=("end",)):
        if el.tag != "rt":
            continue
        cls, guid = el.get("class"), el.get("guid")
        if cls == "Text":
            c = el.find("Contents/objsur")
            texts[guid] = (el.findtext("Name/AUni") or "", c.get("guid") if c is not None else None)
        elif cls == "StText":
            paragraphs[guid] = [o.get("guid") for o in el.findall("Paragraphs/objsur")]
        elif cls == "StTxtPara":
            paras[guid] = _runs(el)
        elif cls == "LangProject":
            vern = _vernacular(el)
        el.clear()
    if not vern:
        raise ValueError(f"{fwdata}: no current vernacular writing system found")
    needle = (text_filter or "").lower()
    out: Set[str] = set()
    for name, content in texts.values():
        if needle and needle not in name.lower():
            continue
        for pg in paragraphs.get(content or "", []):
            for ws, txt in paras.get(pg, []):
                if ws == vern:
                    out.update(tokenize(txt))
    return sorted(out)


def human_approved(fwdata: Path) -> Dict[str, Set[str]]:
    """``{wordform: {reading signature}}`` for analyses a human (not a parser) approved.

    A reading signature is ``entry:msa+entry:msa...`` (the format PanGloss emits).
    A bundle approved without an MSA link pins as ``entry:*`` (any MSA). Analyses
    with no bundles, or a bundle with no morph, are skipped: nothing to pin.
    """
    agents: Dict[str, Tuple[bool, List[str], List[str]]] = {}
    form_owner: Dict[str, str] = {}  # MoForm guid -> LexEntry guid
    wf_forms: Dict[str, Dict[str, str]] = {}  # WfiWordform guid -> {ws: form}
    analyses: Dict[str, Tuple[str, Set[str], List[str]]] = {}  # guid -> (wordform, eval refs, bundles)
    bundles: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    vern: Optional[str] = None
    for _, el in ET.iterparse(str(fwdata), events=("end",)):
        if el.tag != "rt":
            continue
        cls, guid = el.get("class") or "", el.get("guid")
        if cls == "CmAgent":
            h = el.find("Human")
            agents[guid] = (h is not None and h.get("val") == "True",
                            [o.get("guid") for o in el.findall("Approves/objsur")],
                            [o.get("guid") for o in el.findall("Disapproves/objsur")])
        elif cls.startswith("Mo"):
            form_owner[guid] = el.get("ownerguid") or ""
        elif cls == "WfiWordform":
            wf_forms[guid] = {a.get("ws"): (a.text or "") for a in el.findall("Form/AUni")}
        elif cls == "WfiAnalysis":
            analyses[guid] = (el.get("ownerguid") or "",
                              {o.get("guid") for o in el.findall("Evaluations/objsur")},
                              [o.get("guid") for o in el.findall("MorphBundles/objsur")])
        elif cls == "WfiMorphBundle":
            m, a = el.find("Morph/objsur"), el.find("Msa/objsur")
            bundles[guid] = (m.get("guid") if m is not None else None, a.get("guid") if a is not None else None)
        elif cls == "LangProject":
            vern = _vernacular(el)
        el.clear()
    if not vern:
        raise ValueError(f"{fwdata}: no current vernacular writing system found")
    approved_evals = {e for human, ap, _ in agents.values() if human for e in ap}
    out: Dict[str, Set[str]] = {}
    for owner, evals, bund in analyses.values():
        if not (evals & approved_evals):
            continue
        text = wf_forms.get(owner, {}).get(vern, "")
        parts = []
        for b in bund:
            morph, msa = bundles.get(b, (None, None))
            entry = form_owner.get(morph or "")
            if not entry:
                parts = []
                break
            parts.append(f"{entry}:{msa or '*'}")  # '*': approved without an MSA link
        if text and parts:
            out.setdefault(norm(text), set()).add("+".join(parts))
    return out
