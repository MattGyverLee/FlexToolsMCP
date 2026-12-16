"""``python -m flextoolsmcp.regress`` -- baseline a grammar, then check a change against it.

Typical loop (seconds per run, no model tokens)::

    fetch                                   # once: pinned, sha256-verified PanGloss
    words    --fwdata P.fwdata --out w.txt  # the words of the project's texts
    baseline --name sw --grammar P.fwdata --words w.txt
    seed-gold --name sw --out gold.tsv      # existing good parses become must-parse
    check    --name sw --gold gold.tsv --without <guid,guid>     # what-if delete
    check    --name sw --gold gold.tsv --grammar edited.fwdata   # an edited copy

Exit code: 0 pass, 1 fail (gold violation; or a lost parse with --strict), 2 error,
3 review (words lost their parse, or now time out, but no gold word: look at `lost`
and `newly_indeterminate`, then fix or `accept`).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Optional, Sequence

from . import corpus, diff, gold, pangloss, results
from .corpus import norm

DEFAULT_STORE = pangloss.USER_DATA_DIR / "regress"


def _run(grammar: Path, words: Sequence[str], without: Sequence[str], snapshot: bool,
         word_timeout_ms: int) -> results.Results:
    exe = pangloss.require()
    with tempfile.TemporaryDirectory(prefix="regress-") as tmp:
        tmpd = Path(tmp)
        g = grammar
        if snapshot:  # FLEx may rewrite the file mid-run; parse a frozen copy
            g = tmpd / grammar.name
            shutil.copyfile(grammar, g)
        wf = tmpd / "words.txt"
        wf.write_text("\n".join(words) + "\n", encoding="utf-8")
        tsv, jsonl = pangloss.run_batch(exe, g, wf, tmpd / "out", without=without,
                                        word_timeout_ms=word_timeout_ms)
        return results.load_batch(tsv, jsonl)


def _meta(grammar: Path, without: Sequence[str]) -> dict:
    st = grammar.stat()
    exe = pangloss.locate()
    return {"grammar": str(grammar.resolve()), "grammar_size": st.st_size, "grammar_mtime": st.st_mtime,
            "without": list(without), "pangloss": pangloss.version(exe) if exe else None}


def _read_words(path: Path) -> List[str]:
    return [norm(w) for w in path.read_text(encoding="utf-8-sig").splitlines() if w.strip()]


def _print_verdict(verdict: dict) -> None:
    # A Windows pipe is usually cp1252 and cannot encode most vernacular words; \u escapes always print.
    utf8 = (sys.stdout.encoding or "").lower().replace("-", "") == "utf8"
    print(json.dumps(verdict, ensure_ascii=not utf8, indent=1))


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m flextoolsmcp.regress", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", type=Path, default=DEFAULT_STORE, help="where baselines live")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("accept", help="make the last `check` candidate the new baseline (after reviewing it)")
    p.add_argument("--name", required=True)
    sub.add_parser("fetch", help="download the pinned PanGloss release (sha256-verified)")
    p = sub.add_parser("words", help="write the unique vernacular words of a project's texts")
    p.add_argument("--fwdata", type=Path, required=True)
    p.add_argument("--text", help="only texts whose name contains this")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("baseline", help="parse the words with the current grammar and save the result")
    p.add_argument("--name", required=True)
    p.add_argument("--grammar", type=Path, required=True)
    p.add_argument("--words", type=Path, required=True)
    p.add_argument("--gold", type=Path, help="gold words are added to the word list")
    p.add_argument("--no-approved", action="store_true", help="do not read human-approved analyses from the .fwdata")
    p.add_argument("--no-snapshot", action="store_true")
    p.add_argument("--word-timeout-ms", type=int, default=pangloss.DEFAULT_WORD_TIMEOUT_MS)
    p = sub.add_parser("seed-gold", help="write a gold list (default: the project's human-approved analyses)")
    p.add_argument("--name", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--must-not-parse-text", action="append", default=[], metavar="SUBSTR",
                   help="words of texts whose name contains SUBSTR become must-not-parse (e.g. '(No Parse)')")
    p.add_argument("--from-baseline", action="store_true",
                   help="instead freeze everything that parses now (refactor guard; wrong parses included)")
    p.add_argument("--pin-unambiguous", action="store_true", help="with --from-baseline: pin single readings")
    p = sub.add_parser("check", help="parse with a candidate grammar and diff against the baseline")
    p.add_argument("--name", required=True)
    p.add_argument("--grammar", type=Path, help="candidate grammar (default: the baseline's grammar, as it is now)")
    p.add_argument("--without", action="append", default=[], metavar="GUIDS",
                   help="comma-separated guids to parse as if deleted (repeatable)")
    p.add_argument("--gold", type=Path)
    p.add_argument("--strict", action="store_true", help="treat 'review' (lost or newly timed-out parses) as a failure")
    p.add_argument("--allow-drift", action="store_true",
                   help="allow --without when the grammar differs from the baseline's")
    p.add_argument("--max-examples", type=int, default=20)
    p.add_argument("--no-snapshot", action="store_true")
    p.add_argument("--word-timeout-ms", type=int, default=pangloss.DEFAULT_WORD_TIMEOUT_MS)
    a = ap.parse_args(argv)

    try:
        if a.cmd == "fetch":
            print(json.dumps({"pangloss": str(pangloss.fetch())}))
            return 0
        if a.cmd == "words":
            ws = corpus.words(a.fwdata, a.text)
            a.out.write_text("\n".join(ws) + "\n", encoding="utf-8")
            print(json.dumps({"words": len(ws), "out": str(a.out)}))
            return 0

        root = a.store / a.name
        if a.cmd == "baseline":
            words = set(_read_words(a.words))
            if a.gold:
                words |= {e.word for e in gold.load(a.gold)}
            meta = {**_meta(a.grammar, ()), "baseline_id": uuid.uuid4().hex}
            approved = {} if a.no_approved else corpus.human_approved(
                a.grammar, pangloss.msa_representatives(pangloss.require(), a.grammar))
            words |= set(approved)
            ordered = sorted(words)
            res = _run(a.grammar, ordered, (), not a.no_snapshot, a.word_timeout_ms)
            root.mkdir(parents=True, exist_ok=True)
            (root / "words.txt").write_text("\n".join(ordered) + "\n", encoding="utf-8")
            results.save(root / "baseline.json", res, meta)
            (root / "approved.json").write_text(
                json.dumps({w: sorted(r) for w, r in approved.items()}, ensure_ascii=False), encoding="utf-8")
            print(json.dumps({"name": a.name, "words": len(res), "approved_words": len(approved),
                              "parsed": sum(r.parsed for r in res.values()),
                              "indeterminate": sum(r.indeterminate for r in res.values())}))
            return 0

        if a.cmd == "accept":
            cand, cmeta = results.load(root / "last-candidate.json")
            if cmeta["without"]:
                raise ValueError("the last check was a --without what-if: no grammar file to adopt. "
                                 "Apply the change, then run `baseline`.")
            _, meta = results.load(root / "baseline.json")
            if cmeta.get("baseline_id") != meta.get("baseline_id"):
                raise ValueError("the baseline was replaced after the last check, so that candidate no longer "
                                 "matches its word list. Run `check` again, then `accept`.")
            # The candidate also holds words that came only from the gold list; later checks must parse them too.
            (root / "words.txt").write_text("\n".join(sorted(cand)) + "\n", encoding="utf-8")
            results.save(root / "baseline.json", cand, {**cmeta, "baseline_id": uuid.uuid4().hex})
            print(json.dumps({"accepted": a.name, "words": len(cand)}))
            return 0

        base, meta = results.load(root / "baseline.json")
        if a.cmd == "seed-gold":
            if a.from_baseline:
                entries = gold.seed(base, a.pin_unambiguous)
                gold.write(a.out, entries)
                print(json.dumps({"gold_entries": len(entries), "out": str(a.out)}))
                return 0
            approved = {w: set(r) for w, r in json.loads(
                (root / "approved.json").read_text(encoding="utf-8")).items()}
            no_parse = {w for sub_ in a.must_not_parse_text for w in corpus.words(Path(meta["grammar"]), sub_)}
            entries, todo = gold.from_approved(base, approved, no_parse)
            gold.write(a.out, entries)
            todo_path = a.out.with_name(a.out.stem + ".todo.tsv")
            gold.write(todo_path, todo)
            print(json.dumps({
                "approved_words": len(approved),
                "approved_readings": sum(len(r) for r in approved.values()),
                "reproduced_by_baseline": sum(len(e.pinned) for e in entries if e.expect == gold.MUST_PARSE),
                "gold_entries": len(entries), "must_not_parse": sum(e.expect == gold.MUST_NOT_PARSE for e in entries),
                "not_reproduced_words": len(todo), "out": str(a.out), "todo": str(todo_path)}))
            return 0

        # check
        without = [g for chunk in a.without for g in chunk.split(",") if g]
        grammar = a.grammar or Path(meta["grammar"])
        cmeta = {**_meta(grammar, without), "baseline_id": meta.get("baseline_id")}
        changed = any(cmeta[k] != meta[k] for k in ("grammar", "grammar_size", "grammar_mtime"))
        if changed and without and not a.allow_drift:
            raise ValueError("the grammar is not the file the baseline was made from, or it changed since the "
                             "baseline, so --without would mix that change with the what-if. "
                             "Re-run `baseline`, or pass --allow-drift.")
        entries = gold.load(a.gold) if a.gold else []
        words = sorted(set(_read_words(root / "words.txt")) | {e.word for e in entries})
        cand = _run(grammar, words, without, not a.no_snapshot, a.word_timeout_ms)
        verdict = diff.compare(base, cand, entries, strict=a.strict, max_examples=a.max_examples)
        full = verdict.pop("_full")
        results.save(root / "last-candidate.json", cand, cmeta)
        engines = (meta["pangloss"], cmeta["pangloss"])
        verdict["candidate"] = {**cmeta, "grammar_changed_since_baseline": changed,
                                "engine_changed_since_baseline": None if None in engines else engines[0] != engines[1]}
        (root / "last-check.json").write_text(
            json.dumps({**verdict, "full": full}, ensure_ascii=False, indent=1), encoding="utf-8")
        verdict["full_report"] = str(root / "last-check.json")
        _print_verdict(verdict)
        return {"pass": 0, "fail": 1, "review": 3}[verdict["verdict"]]
    except (pangloss.PanglossError, ET.ParseError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
