"""Parse-regression module (flextoolsmcp.regress): pure logic, no PanGloss binary needed."""

import hashlib
import json

import pytest

from flextoolsmcp.regress import cli, corpus, diff, gold, pangloss, results
from flextoolsmcp.regress.results import WordResult


def R(*readings, status="ok", indet=False):
    return WordResult(status, tuple(sorted(readings)), indet)


A, B, C = "e1:m1", "e2:m2+e3:m3", "e4:m4"


def test_load_batch_merges_tsv_status_and_jsonl_readings(tmp_path):
    tsv, jl = tmp_path / "b.tsv", tmp_path / "a.jsonl"
    tsv.write_text(
        "LOADTIME\tengine=default\n"
        "0\tgood\t3\tok\t+|x\n1\tnone\t0\tok\t-\n2\txyzzy\t0\tSKIPPED\t-\n3\tslow\t9\tTIMEOUT\t-\n",
        encoding="utf-8",
    )
    rows = [
        {"word": "good", "analyses": [{"signature": A}, {"signature": B}, {"signature": A}]},
        {"word": "none", "analyses": []},
        {"word": "xyzzy", "analyses": []},
        {"word": "slow", "analyses": [], "timedOut": True},
    ]
    jl.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    res = results.load_batch(tsv, jl)
    assert res["good"].parsed and res["good"].readings == tuple(sorted({A, B}))
    assert not res["none"].parsed and not res["none"].indeterminate
    assert not res["xyzzy"].parsed and not res["xyzzy"].indeterminate  # unspellable == no parse
    assert res["slow"].indeterminate and not res["slow"].parsed


def test_results_roundtrip(tmp_path):
    res = {"a": R(A, B), "b": R(status="SKIPPED"), "c": R(status="TIMEOUT", indet=True)}
    results.save(tmp_path / "x.json", res, {"k": 1})
    back, meta = results.load(tmp_path / "x.json")
    assert back == res and meta == {"k": 1}


def test_compare_identical_passes():
    base = {"a": R(A), "b": R()}
    v = diff.compare(base, dict(base))
    assert v["verdict"] == "pass" and v["counts"]["lost"] == v["counts"]["gained"] == 0


def test_lost_gained_and_morph_attribution():
    base = {"a": R(B), "b": R(B), "c": R(), "d": R(A)}
    cand = {"a": R(), "b": R(), "c": R(C), "d": R(A)}
    v = diff.compare(base, cand)
    assert v["lost"] == ["a", "b"] and v["gained"] == ["c"]
    assert v["lost_by_morph"][0][1] == 2 and v["lost_by_morph"][0][0] in ("e2:m2", "e3:m3")
    assert v["gained_by_morph"] == [[C, 1]]
    assert v["verdict"] == "review" and v["counts"]["lost_unambiguous"] == 2  # a and b each had exactly one reading
    assert diff.compare(base, cand, strict=True)["verdict"] == "fail"


def test_reading_changes_and_ambiguity():
    base = {"a": R(A), "b": R(A, B)}
    cand = {"a": R(A, C), "b": R(B)}
    v = diff.compare(base, cand)
    assert v["counts"]["readings_added"] == 1 and v["counts"]["readings_removed"] == 1
    assert v["more_ambiguous"] == [{"word": "a", "before": 1, "after": 2}]
    assert v["counts"]["lost"] == 0


def test_indeterminate_is_never_lost_or_gained():
    base = {"a": R(A), "b": R()}
    cand = {"a": R(status="TIMEOUT", indet=True), "b": R(A)}
    v = diff.compare(base, cand)
    assert v["indeterminate"] == ["a"] and v["lost"] == [] and v["gained"] == ["b"]


def test_gold_rules():
    base = {"a": R(A), "b": R(A, B), "c": R(), "d": R(A)}
    cand = {"a": R(), "b": R(B), "c": R(C), "d": R(status="TIMEOUT", indet=True)}
    g = [
        gold.GoldEntry("a", gold.MUST_PARSE),
        gold.GoldEntry("b", gold.MUST_PARSE, (A,)),
        gold.GoldEntry("c", gold.MUST_NOT_PARSE),
        gold.GoldEntry("d", gold.MUST_PARSE),
        gold.GoldEntry("gone", gold.MUST_PARSE),  # not in the candidate run at all
    ]
    v = diff.compare(base, cand, g)
    rules = {(x["word"], x["rule"]) for x in v["gold_violations"]}
    assert rules == {("a", "lost-parse"), ("b", "pinned-reading-missing"), ("c", "now-parses"),
                     ("d", "indeterminate"), ("gone", "indeterminate")}
    assert v["verdict"] == "fail"


def test_examples_are_capped_but_full_list_kept():
    base = {f"w{i}": R(A) for i in range(30)}
    cand = {f"w{i}": R() for i in range(30)}
    v = diff.compare(base, cand, max_examples=5)
    assert len(v["lost"]) == 5 and v["counts"]["lost"] == 30 and v["truncated"]
    assert len(v["_full"]["lost"]) == 30


def test_gold_file_roundtrip_seed_and_errors(tmp_path):
    base = {"a": R(A), "b": R(A, B), "c": R()}
    entries = gold.seed(base, pin_unambiguous=True)
    assert [e.word for e in entries] == ["a", "b"] and entries[0].pinned == (A,) and entries[1].pinned == ()
    p = tmp_path / "g.tsv"
    gold.write(p, entries + [gold.GoldEntry("c", gold.MUST_NOT_PARSE)])
    assert gold.load(p)[-1] == gold.GoldEntry("c", gold.MUST_NOT_PARSE)
    p.write_text("a\tmaybe\n", encoding="utf-8")
    with pytest.raises(ValueError):
        gold.load(p)
    p.write_text("a\tmust-not-parse\te1:m1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        gold.load(p)


FWDATA = """<?xml version="1.0" encoding="utf-8"?>
<languageproject version="7000072">
<rt class="LangProject" guid="lp"><CurVernWss><Uni>sw en</Uni></CurVernWss></rt>
<rt class="Text" guid="t1"><Name><AUni ws="en">Alpha text</AUni></Name><Contents><objsur guid="s1" t="o"/></Contents></rt>
<rt class="Text" guid="t2"><Name><AUni ws="en">Beta</AUni></Name><Contents><objsur guid="s2" t="o"/></Contents></rt>
<rt class="StText" guid="s1"><Paragraphs><objsur guid="p1" t="o"/></Paragraphs></rt>
<rt class="StText" guid="s2"><Paragraphs><objsur guid="p2" t="o"/></Paragraphs></rt>
<rt class="StTxtPara" guid="p1"><Contents><Str><Run ws="sw">Watoto wa-pendao, ngʼambo.</Run><Run ws="en"> English words</Run></Str></Contents></rt>
<rt class="StTxtPara" guid="p2"><Contents><Str><Run ws="sw">Kitabu WATOTO</Run></Str></Contents></rt>
</languageproject>
"""


def test_corpus_words_vernacular_only_case_kept_unique(tmp_path):
    f = tmp_path / "p.fwdata"
    f.write_text(FWDATA, encoding="utf-8")
    nfd = corpus.norm
    assert corpus.words(f) == sorted(nfd(w) for w in ["Watoto", "WATOTO", "wa-pendao", "ngʼambo", "Kitabu"])
    assert corpus.words(f, "alpha") == sorted(nfd(w) for w in ["Watoto", "wa-pendao", "ngʼambo"])
    assert "English" not in corpus.words(f)


def test_corpus_joins_a_word_split_by_formatting(tmp_path):
    f = tmp_path / "p.fwdata"
    runs = ('<Run ws="sw">walk</Run><Run ws="sw" italic="invert">ing</Run>'
            '<Run ws="en">x</Run><Run ws="sw">ed</Run>')
    f.write_text(FWDATA.replace('<Run ws="sw">Kitabu WATOTO</Run>', runs), encoding="utf-8")
    assert corpus.words(f, "beta") == ["ed", "walking"]  # another writing system still separates words


def test_corpus_requires_vernacular_ws(tmp_path):
    f = tmp_path / "p.fwdata"
    f.write_text("<languageproject></languageproject>", encoding="utf-8")
    with pytest.raises(ValueError):
        corpus.words(f)


def test_fetch_verifies_sha256(tmp_path, monkeypatch):
    monkeypatch.delenv(pangloss.ENV_VAR, raising=False)
    payload = tmp_path / "asset.bin"
    payload.write_bytes(b"not really pangloss")
    url = payload.as_uri()
    good = hashlib.sha256(payload.read_bytes()).hexdigest()
    root = tmp_path / "home"
    dest = pangloss.fetch(root=root, url=url, sha256=good)
    assert dest.read_bytes() == payload.read_bytes() and pangloss.locate(root) == dest
    bad_root = tmp_path / "home2"
    with pytest.raises(pangloss.PanglossError, match="sha256 mismatch"):
        pangloss.fetch(root=bad_root, url=url, sha256="0" * 64)
    assert not pangloss.install_path(bad_root).exists()
    assert not list(pangloss.install_path(bad_root).parent.glob("*.part"))


def test_release_manifest_pins_both_platforms():
    rel = pangloss.release()
    for key in ("win-x64", "linux-x64"):
        assert len(rel["assets"][key]["sha256"]) == 64 and rel["version"] in rel["assets"][key]["url"]


def test_missing_pangloss_is_a_clear_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(pangloss.ENV_VAR, raising=False)
    monkeypatch.setattr(pangloss, "locate", lambda root=None: None)
    store = tmp_path / "store"
    words = tmp_path / "w.txt"
    words.write_text("a\n", encoding="utf-8")
    g = tmp_path / "g.fwdata"
    g.write_text("x", encoding="utf-8")
    rc = cli.main(["--store", str(store), "baseline", "--name", "n", "--grammar", str(g), "--words", str(words),
                   "--no-approved"])
    assert rc == 2 and "regress fetch" in capsys.readouterr().err


def test_check_cli_with_fake_engine(tmp_path, monkeypatch, capsys):
    """Drive baseline -> seed-gold -> check through the CLI with the engine stubbed out."""
    state = {"drop": False}

    def fake_run(grammar, words, without, snapshot, word_timeout_ms):
        return {w: (R() if (state["drop"] and w == "b") else R(A)) for w in words}

    monkeypatch.setattr(cli, "_run", fake_run)
    g = tmp_path / "g.fwdata"
    g.write_text("x", encoding="utf-8")
    words = tmp_path / "w.txt"
    words.write_text("a\nb\n", encoding="utf-8")
    base = ["--store", str(tmp_path / "s")]
    assert cli.main(base + ["baseline", "--name", "n", "--grammar", str(g), "--words", str(words),
                            "--no-approved"]) == 0
    gp = tmp_path / "gold.tsv"
    assert cli.main(base + ["seed-gold", "--name", "n", "--out", str(gp), "--from-baseline"]) == 0
    capsys.readouterr()
    assert cli.main(base + ["check", "--name", "n", "--gold", str(gp)]) == 0
    state["drop"] = True
    assert cli.main(base + ["check", "--name", "n", "--gold", str(gp)]) == 1
    saved = json.loads((tmp_path / "s" / "n" / "last-check.json").read_text(encoding="utf-8"))
    assert saved["verdict"] == "fail" and saved["full"]["lost"] == ["b"]


def test_pin_wildcard_matches_any_msa_of_the_entry():
    assert gold.matches("e1:*", "e1:m9") and not gold.matches("e1:*", "e2:m9")
    assert gold.matches("e1:*+e2:m2", "e1:m1+e2:m2") and not gold.matches("e1:*", "e1:m1+e2:m2")
    assert gold.has_reading("e1:*", ["e5:m5", "e1:m1"]) and not gold.has_reading("e1:*", [])


def test_from_approved_guards_only_what_baseline_already_gets_right():
    base = {"ok": R(A), "wild": R("e4:m4"), "wrong": R(A), "bad": R(), "fine": R()}
    approved = {"ok": {A}, "wild": {"e4:*"}, "miss": {B}, "bad": {B}}
    entries, todo = gold.from_approved(base, approved, must_not_parse=["wrong", "fine", "ok"])
    got = {(e.word, e.expect, e.pinned) for e in entries}
    assert got == {("ok", gold.MUST_PARSE, (A,)), ("wild", gold.MUST_PARSE, ("e4:*",)),
                   ("fine", gold.MUST_NOT_PARSE, ())}
    assert {(e.word, e.expect) for e in todo} == {("miss", gold.MUST_PARSE), ("bad", gold.MUST_PARSE),
                                                 ("wrong", gold.MUST_NOT_PARSE)}
    # by construction the baseline satisfies its own gold list
    assert diff.compare(base, dict(base), entries)["verdict"] == "pass"


def test_from_approved_keeps_unconfirmed_results_out_of_gold():
    capped = R(A, status="TIMEOUT", indet=True)  # a capped parse can still carry the approved reading
    base = {"capped": capped, "capped_no": R(status="TIMEOUT", indet=True), "skipped": R(status="SKIPPED")}
    entries, todo = gold.from_approved(base, {"capped": {A}, "missing": {A}}, ["capped_no", "missing_no", "skipped"])
    assert entries == [gold.GoldEntry("skipped", gold.MUST_NOT_PARSE)]
    assert [e.word for e in todo] == ["capped", "missing", "capped_no", "missing_no"]


def test_tokenizer_keeps_combining_marks_and_normalizes_nfd():
    import unicodedata
    turkish = unicodedata.normalize("NFC", "İstanbul'da \u0131\u015f\u0131k")
    assert list(corpus.tokenize(turkish)) == [unicodedata.normalize("NFD", "İstanbul'da"),
                                              unicodedata.normalize("NFD", "\u0131\u015f\u0131k")]
    nfd = "e\u0301le"  # e + combining acute must stay one word
    assert list(corpus.tokenize("a " + nfd + ", -x- 'y")) == ["a", nfd, "x", "y"]
    assert "İ" not in "".join(corpus.tokenize("İ")).lower()  # case is preserved, never lower()-ed


APPROVED_FWDATA = """<?xml version="1.0" encoding="utf-8"?>
<languageproject version="7000072">
<rt class="LangProject" guid="lp"><CurVernWss><Uni>sw</Uni></CurVernWss></rt>
<rt class="CmAgent" guid="hum"><Human val="True"/><Approves><objsur guid="evA" t="o"/></Approves></rt>
<rt class="CmAgent" guid="par"><Human val="False"/><Approves><objsur guid="evP" t="o"/></Approves></rt>
<rt class="MoStemAllomorph" guid="f1" ownerguid="E1"/>
<rt class="MoAffixAllomorph" guid="f2" ownerguid="E2"/>
<rt class="WfiWordform" guid="w1"><Form><AUni ws="sw">watoto</AUni></Form></rt>
<rt class="WfiWordform" guid="w2"><Form><AUni ws="sw">kitabu</AUni></Form></rt>
<rt class="WfiAnalysis" guid="a1" ownerguid="w1"><Evaluations><objsur guid="evA" t="r"/></Evaluations>
 <MorphBundles><objsur guid="b1" t="o"/><objsur guid="b2" t="o"/></MorphBundles></rt>
<rt class="WfiAnalysis" guid="a2" ownerguid="w2"><Evaluations><objsur guid="evP" t="r"/></Evaluations>
 <MorphBundles><objsur guid="b1" t="o"/></MorphBundles></rt>
<rt class="WfiAnalysis" guid="a3" ownerguid="w2"><Evaluations><objsur guid="evA" t="r"/></Evaluations></rt>
<rt class="WfiMorphBundle" guid="b1"><Morph><objsur guid="f1" t="r"/></Morph><Msa><objsur guid="M1" t="r"/></Msa></rt>
<rt class="WfiMorphBundle" guid="b2"><Morph><objsur guid="f2" t="r"/></Morph></rt>
</languageproject>
"""


def test_human_approved_uses_human_agent_only_and_wildcards_missing_msa(tmp_path):
    f = tmp_path / "p.fwdata"
    f.write_text(APPROVED_FWDATA, encoding="utf-8")
    # w1: human-approved, second bundle has no MSA -> entry:*.  w2: only a parser approval, or no bundles -> absent.
    assert corpus.human_approved(f, {}) == {"watoto": {"E1:M1+E2:*"}}
    f.write_text(APPROVED_FWDATA.replace('"True"', '"true"'), encoding="utf-8")  # projects store either case
    assert corpus.human_approved(f, {}) == {"watoto": {"E1:M1+E2:*"}}


def test_human_approved_pins_match_the_engine_signature(tmp_path):
    """Inflection types are kept (also on a missing MSA) and merged MSAs become their representative."""
    f = tmp_path / "p.fwdata"
    infl = '<InflType><objsur guid="T" t="r"/></InflType></rt>'
    xml = APPROVED_FWDATA.replace('<Msa><objsur guid="M1" t="r"/></Msa></rt>',
                                  '<Msa><objsur guid="M2" t="r"/></Msa>' + infl)
    f.write_text(xml.replace('<objsur guid="f2" t="r"/></Morph></rt>', '<objsur guid="f2" t="r"/></Morph>' + infl),
                 encoding="utf-8")
    approved = corpus.human_approved(f, {"M2": "M1"})
    assert approved == {"watoto": {"E1:M1:T+E2:*:T"}}
    entries, todo = gold.from_approved({"watoto": R("E1:M1:T+E2:M9:T")}, approved)
    assert [e.word for e in entries] == ["watoto"] and not todo
    assert not gold.matches("E1:M1:T+E2:*:T", "E1:M1:T+E2:M9:U")


def _snapshot(**params):
    # The shape `pangloss import` v0.41.0 writes (pg-snapshot lexicon.rs / morphology.rs).
    return {"morphology": {"parserParameters": params}, "lexicon": {
        "entries": [{"guid": "E", "msas": [{"kind": "stem", "guid": g} for g in ("M0", "M1", "M2", "M3")],
                     "senses": [{"guid": "s1", "msa": "M1"}, {"guid": "s2", "msa": "M2"}, {"guid": "s3"}]}],
        "msaEquality": [{"msa": "M0", "equalTo": ["M1", "M2"]}, {"msa": "M1", "equalTo": ["M0", "M2"]},
                        {"msa": "M2", "equalTo": ["M0", "M1"]}]}}


def test_msa_representative_is_the_first_equal_msa_a_sense_uses():
    # M0 comes first but no sense uses it; M3 equals nothing and stays itself.
    assert pangloss.representatives_of(_snapshot()) == {"M0": "M1", "M2": "M1"}
    assert pangloss.representatives_of(_snapshot(mergeMsas=False)) == {}


def test_baseline_seeds_gold_for_a_merged_msa_approval(tmp_path, monkeypatch):
    f = tmp_path / "p.fwdata"
    f.write_text(APPROVED_FWDATA.replace('guid="M1"', 'guid="M2"'), encoding="utf-8")
    words = tmp_path / "w.txt"
    words.write_text("watoto\n", encoding="utf-8")

    def fake_exec(cmd, *outputs):
        assert cmd[1] == "import"
        outputs[0].write_text(json.dumps(_snapshot()), encoding="utf-8")

    monkeypatch.setattr(pangloss, "require", lambda root=None: tmp_path / "pangloss")
    monkeypatch.setattr(pangloss, "_exec", fake_exec)
    monkeypatch.setattr(cli, "_run", lambda grammar, ws, *_: {w: R("E1:M1+E2:M9") for w in ws})
    base = ["--store", str(tmp_path / "s")]
    assert cli.main(base + ["baseline", "--name", "n", "--grammar", str(f), "--words", str(words)]) == 0
    assert cli.main(base + ["seed-gold", "--name", "n", "--out", str(tmp_path / "g.tsv")]) == 0
    assert gold.load(tmp_path / "g.tsv") == [gold.GoldEntry("watoto", gold.MUST_PARSE, ("E1:M1+E2:*",))]


def _cli_env(tmp_path, monkeypatch, behaviour):
    monkeypatch.setattr(cli, "_run", lambda grammar, words, without, snapshot, t: {
        w: behaviour(w, tuple(without)) for w in words})
    g = tmp_path / "g.fwdata"
    g.write_text("x", encoding="utf-8")
    words = tmp_path / "w.txt"
    words.write_text("a\nb\n", encoding="utf-8")
    base = ["--store", str(tmp_path / "s")]
    cli.main(base + ["baseline", "--name", "n", "--grammar", str(g), "--words", str(words), "--no-approved"])
    return base, g


def test_review_then_accept_makes_candidate_the_baseline(tmp_path, monkeypatch):
    state = {"drop": False}
    base, g = _cli_env(tmp_path, monkeypatch, lambda w, wo: R() if (state["drop"] and w == "b") else R(A))
    state["drop"] = True
    assert cli.main(base + ["check", "--name", "n"]) == 3  # b lost, no gold word: review
    assert cli.main(base + ["check", "--name", "n", "--strict"]) == 1
    assert cli.main(base + ["accept", "--name", "n"]) == 0
    assert cli.main(base + ["check", "--name", "n"]) == 0  # the reviewed state is now the baseline


def test_accept_refuses_a_without_whatif(tmp_path, monkeypatch, capsys):
    base, g = _cli_env(tmp_path, monkeypatch, lambda w, wo: R() if wo else R(A))
    assert cli.main(base + ["check", "--name", "n", "--without", "guid1"]) == 3
    assert cli.main(base + ["accept", "--name", "n"]) == 2 and "what-if" in capsys.readouterr().err


def test_accept_refuses_a_candidate_from_a_replaced_baseline(tmp_path, monkeypatch, capsys):
    base, g = _cli_env(tmp_path, monkeypatch, lambda w, wo: R(A))
    assert cli.main(base + ["check", "--name", "n"]) == 0
    words = tmp_path / "w2.txt"
    words.write_text("c\n", encoding="utf-8")
    assert cli.main(base + ["baseline", "--name", "n", "--grammar", str(g), "--words", str(words),
                            "--no-approved"]) == 0
    assert cli.main(base + ["accept", "--name", "n"]) == 2 and "replaced" in capsys.readouterr().err
    assert set(results.load(tmp_path / "s" / "n" / "baseline.json")[0]) == {"c"}
    assert cli.main(base + ["check", "--name", "n"]) == 0 and cli.main(base + ["accept", "--name", "n"]) == 0


def test_without_refuses_when_grammar_drifted_unless_allowed(tmp_path, monkeypatch, capsys):
    base, g = _cli_env(tmp_path, monkeypatch, lambda w, wo: R(A))
    g.write_text("changed after the baseline", encoding="utf-8")
    assert cli.main(base + ["check", "--name", "n", "--without", "guid1"]) == 2
    assert "changed since the baseline" in capsys.readouterr().err
    other = tmp_path / "other.fwdata"
    other.write_text("x", encoding="utf-8")
    for explicit in (g, other):  # naming the edited file, or a different one, is drift too
        assert cli.main(base + ["check", "--name", "n", "--grammar", str(explicit), "--without", "guid1"]) == 2
    assert cli.main(base + ["check", "--name", "n", "--without", "guid1", "--allow-drift"]) == 0
    assert cli.main(base + ["check", "--name", "n"]) == 0  # plain check of a changed file is the normal flow
    saved = json.loads((tmp_path / "s" / "n" / "last-check.json").read_text(encoding="utf-8"))
    assert saved["candidate"]["grammar_changed_since_baseline"] is True
