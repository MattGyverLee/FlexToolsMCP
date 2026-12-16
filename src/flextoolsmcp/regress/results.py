"""Batch results as plain data: load from PanGloss output, persist as one JSON file."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

# A word PanGloss refused to spell in the project's sound inventory is simply
# "no parse"; a cap/timeout is "unknown" and must never count as either.
_DEFINITE_STATUSES = {"ok", "SKIPPED"}


@dataclass(frozen=True)
class WordResult:
    status: str
    readings: Tuple[str, ...]  # sorted reading signatures ("entry:msa[:inflType]+...")
    indeterminate: bool = False

    @property
    def parsed(self) -> bool:
        return self.status == "ok" and bool(self.readings) and not self.indeterminate


Results = Dict[str, WordResult]


def load_batch(tsv: Path, jsonl: Path) -> Results:
    """Merge the batch TSV (status per word) with the analyses JSONL (readings)."""
    rows: Dict[str, dict] = {}
    with open(jsonl, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                row = json.loads(line)
                rows[row["word"]] = row
    out: Results = {}
    with open(tsv, encoding="utf-8") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 4 or not f[0].isdigit():
                continue  # PanGloss also prints LOADTIME/PARSEELAPSED lines to the TSV stream
            word, status = f[1], f[3]
            row = rows.get(word, {})
            readings = tuple(sorted({a["signature"] for a in row.get("analyses", []) if a.get("signature")}))
            capped = bool(row.get("capped") or row.get("timedOut"))
            out[word] = WordResult(status, readings, capped or status not in _DEFINITE_STATUSES)
    return out


def save(path: Path, results: Results, meta: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"meta": meta, "words": {w: [r.status, r.indeterminate, list(r.readings)] for w, r in results.items()}}
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def load(path: Path) -> tuple[Results, dict]:
    body = json.loads(path.read_text(encoding="utf-8"))
    return ({w: WordResult(s, tuple(rd), ind) for w, (s, ind, rd) in body["words"].items()}, body["meta"])
