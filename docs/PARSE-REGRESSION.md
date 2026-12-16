# Parse regression (fast, deterministic, no model tokens)

`python -m flextoolsmcp.regress` answers "did this grammar change break
anything that used to parse?" in seconds, over every word in a project's texts.
It reads the project's `.fwdata` directly and runs the optional **PanGloss**
HermitCrab engine. It needs no FieldWorks DLLs, pythonnet or MCP session.

PanGloss is not a Python dependency. It is a single pinned binary
(`regress/pangloss-release.json`, sha256-verified) that you download only when
you first want this: `python -m flextoolsmcp.regress fetch`. Set `PANGLOSS_EXE`
to use your own copy, of any version. A `pangloss` on `PATH` is used only if it
reports the pinned version, because other tools (SIL.Motif) install their own.
Baselines and checks record the version that the binary reports (`null` if it
reports none); `check` shows `engine_changed_since_baseline`, so re-run `baseline`
after you change engines.

## Engine fidelity

The design assumes PanGloss and FLEx's HermitCrab (the engine behind Try A Word
and `flextools_parse_sandbox`) give the same parse results. A calibration on
one 26,000-word Bantu-language project found no parse/no-parse disagreement over 1,660
words (all texts' small paradigms plus 1,500 random words), and one
analysis-count difference (3 vs 2, caused by MSA merging; see below). Treat any disagreement you find as
a PanGloss bug to file, not something to work around here. For a final
confirmation of a single decision, `flextools_parse_sandbox` on the few
changed words is still the authority.

## The loop

```
fetch                                    # once
words     --fwdata P.fwdata --out w.txt  # unique vernacular words of the texts
baseline  --name sw --grammar P.fwdata --words w.txt
seed-gold --name sw --out gold.tsv [--must-not-parse-text "(No Parse)"]
check     --name sw --gold gold.tsv --without <guid,guid>      # what-if delete
check     --name sw --gold gold.tsv --grammar edited.fwdata    # an edited copy
check     --name sw --gold gold.tsv                            # the project as it is now
accept    --name sw                                            # adopt the reviewed candidate as the baseline
```

Measured on a large project (105 MB `.fwdata`, 26,621 unique words incl. case
variants): each step takes about 4 to 9 s, including the snapshot copy.

`check` prints one JSON verdict (counts, capped example lists, and
`lost_by_morph` / `gained_by_morph`: the morphemes the affected words share,
which usually names the cause). Full lists go to `<store>/<name>/last-check.json`
(UTF-8). When stdout is not UTF-8, as in most Windows pipes, the printed JSON has
`\uXXXX` escapes for non-ASCII letters.

## Verdicts and exit codes

| Verdict | Exit | Meaning |
|---|---|---|
| `pass` | 0 | no gold violation, and no word that parsed lost its parse or became indeterminate |
| `fail` | 1 | a gold violation (see below); with `--strict`, also anything that would be a `review` |
| `review` | 3 | no gold violation, but some words lost their parse, or parsed before and are indeterminate now: read `lost` (`lost_unambiguous` counts those that had a single reading, the likelier good parses) and `newly_indeterminate`, then fix the change or `accept` it |
| error | 2 | PanGloss missing, bad input (including a malformed `.fwdata`), drift refusal |

Gold violations: a `must-parse` word that stopped parsing, a `must-not-parse`
word that now parses, a pinned reading that went missing, or a gold word whose
result is indeterminate (cap or timeout). Gained parses and extra readings
(`more_ambiguous`) are reported, never failed: they are the over-generation signal.
A word that still parses but lost a reading is listed in `lost_readings` with the
readings it lost. That alone does not change the verdict; pin a reading in gold to guard it.

Indeterminate words (cap/timeout) are never counted lost or gained. If such a word
parsed in the baseline, it is in `newly_indeterminate` and the verdict is at least
`review`: the change may have made the grammar too slow. Raise `--word-timeout-ms` to
tell slow from broken. Do not `accept` timeouts you have not looked at: an accepted
word has no parse on record, so later checks no longer guard it. A word that was
already indeterminate in the baseline, or had no parse there, does not change the
verdict. A word PanGloss cannot spell in the sound inventory counts as no parse.

## Gold file: what is trusted

Most parses in a real project have no human approval, so gold is deliberately
small and the baseline carries the rest:

* **Gold** (`seed-gold`): human-approved analyses (the Test Bed equivalent),
  pinned to their readings, plus any `--must-not-parse-text` words. Only
  expectations the baseline *already meets* are written, so a check against the
  unchanged baseline always passes.
* **Todo** (`<gold>.todo.tsv`): approved readings the grammar does not produce,
  and `must-not-parse` words that parse. These are current failures (cycle step 1),
  not regressions. Words whose baseline result is missing or indeterminate (cap or
  timeout) also land here: nothing was confirmed either way.
* **Everything else** is guarded by the baseline diff: a loss is a `review`.
  After you decide a loss was intended (say, a wrong parse removed), `accept`
  moves the baseline forward, so the frozen set tracks reviewed decisions.
* `seed-gold --from-baseline` freezes every current parse as must-parse (wrong
  ones included): only for refactors that must not change anything.

TSV: `word<TAB>must-parse|must-not-parse[<TAB>pinned reading...]`. A reading is
`entry:msa[:inflType]+...` (guids); an approved analysis with no MSA link pins as
`entry:*` (any MSA), or `entry:*:inflType` if it names an inflection type. MSAs the
parser merges are pinned as the one it reports (read from `pangloss import`).
Analyses with no morph bundles cannot be pinned and are skipped.

Words are NFD (FieldWorks' storage form) and keep their case.

`words` keeps only letters and combining marks, plus an apostrophe or hyphen between
them. It splits a word at anything else, including digits, tone letters such as `˥`
(U+02E5) and the modifier colon `꞉` (U+A789). If the orthography uses those, do not use
`words`: write the word list yourself, one word per line, and pass it to
`baseline --words`, which takes each line as it is. `--must-not-parse-text` splits
texts the same way, so write those gold lines by hand too.

## MergeMSAs and FieldWorks version

FieldWorks reads `<HC><MergeMSAs>` from the project, defaulting to true when
absent: same-entry, content-identical MSAs are merged (FieldWorks PR #1148;
present in 9.3.15.2900, absent in 9.3.10). PanGloss defaults to merge on,
matching 9.3.15+. There is no PanGloss `--merge-msas` flag; we decided not to
pursue one.

Against an older, non-merging FieldWorks, reading counts for entries with twin
MSAs differ (parse/no-parse is unaffected). Workaround: run PanGloss on a copy
of the `.fwdata` with `<MergeMSAs>false</MergeMSAs>` inside `<HC>`.

Timing observed: HermitCrab 3.9.6 ~39 ms/word; PanGloss ~1 ms/word.

## Notes

* `check` parses a frozen copy of the grammar file (FLEx may rewrite it
  mid-run); it sees only what FLEx has saved to disk. `--no-snapshot` skips the copy.
* `--without` with a grammar that is not the baseline's file, or that changed since
  the baseline, is refused (the verdict would mix that change with the what-if); re-run `baseline` or pass
  `--allow-drift`. A plain `check` of a changed file is the normal flow and just
  records `grammar_changed_since_baseline`. `accept` keeps any words that the check
  added from its gold list. It cannot adopt a `--without` run, or a
  candidate checked before the baseline was last replaced.
* Baselines live under `~/.flextoolsmcp/regress/<name>/` (`--store` to move).
* `--without` takes entry, allomorph, phonological-rule, compound-rule,
  affix-template or ad hoc co-occurrence-rule guids. "Add or change" edits need
  an edited copy of the project passed with `--grammar`.
