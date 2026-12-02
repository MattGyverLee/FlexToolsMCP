# Cycle 2 T002 - Candidate #4 wordform-identity (lex-programmer, read-only)

Anchors as of cdf1c83. Delta c1c751f..9b0ecd2 on the four dirs = 6 commits (#423, #464, #440, #411, #409, #373), all import-chain / sys.path / mcp-2.x modernization; none touches NFC/strip logic. Cycle-1 sites are only line-shifted.

## (1) Site table (server/ only; recipe_library/*.py has ~40 own `_nfc` copies, out of scope - generated-script text, not server)

| site | NFC | strip | persisted key | write path |
|---|---|---|---|---|
| `ParseRunRecord` words writer (`unicodedata.normalize` @ parse/record.py:825) | yes | no | yes: words.txt | yes (refuses \n) |
| `_nfc` @ sandbox/classify.py:167 (used :414-416 in `_as_pairs`, form+gloss of morphs) | yes | no | no (compare only) | no |
| `_nfc` @ sandbox/store.py:496; keys @ :571 (`build corpus from record`), :684 (`load`) | yes | no | YES: corpus `assertions[].word = key` (NFC, unstripped) at :687; dedupe `seen`/`kept` | yes (corpus file) |
| `_sandbox_read_words` form @ handlers/parse/sandbox_checks.py:478 | yes | only truthiness (`form.strip()` @:479; key stays unstripped) | no (counts -> ordered words -> run) | no |
| `_nfc` @ parse/scope.py:156 (strip INSIDE helper; used :214,:215,:252,:255,:321,:351) | yes | yes | no | no |
| `_wordform_index` form @ parse/worker_real_backend.py:604 | yes | yes | no (in-memory index) | no |
| `_human_analyses` form @ parse/worker_real_backend.py:665 | yes | yes | no | no |
| `_wordform_for` @ filing/worker_filing.py:504 (:510 build, :513 lookup) | yes | yes | no | filing write (target resolution) |
| `_fresh_wordform_index` @ filing/preflight_reads.py:95 (:112 build, :135 lookup) | yes | yes | no | preflight read |
| `_stub_scope` word loop @ parse/worker_backend.py:335 (imports scope `_nfc`) | yes | yes (via scope) | no | no |

New vs cycle 1: preflight_reads.py:112/:135 (strip) and worker_backend.py:335 (imports scope._nfc) - 3 distinct `_nfc` definitions (classify, store, scope) with two behaviours (scope strips; classify/store do not) plus 4 inline normalize sites. Duplicate `_now_iso`: parse/record.py:217, sandbox/store.py:142, sandbox/cache.py:231, filing/claims.py:111, diagnostic/offered_store.py:67, local_recipes.py:204, handlers/parse/filing.py:293 (7 copies; separate trivial cleanup, not identity).

## (2) Can a padded form reach the NFC-only sites; persisted keys

- Word-list inputs given as string or word_file go through `split_words` (`[,\s]+` split, `_WORD_SPLIT_RE` @ sandbox_checks.py:110): cannot be padded. A `words` LIST (`return list(words or [])` @ sandbox_checks.py:461) is NOT split: `[" abc"]` reaches :478 as key " abc" (strip used only to drop blanks). That key goes to the word-list/record unstripped; the real worker then strips on lookup (worker_real_backend :604/:665), so the padded form parses but the record/words.txt carry the padded text -> the same word can appear twice as "abc" and " abc" in counts.
- record.py:825 only receives already-resolved words (scope.py strips for real runs; sandbox path does not) so padding reaches words.txt only via the sandbox list path.
- store.py:571 keys come from record `wordform` (echo of what was submitted, may be padded); :684 keys come from hand-authored corpus JSON (only checks non-empty str, :640) - padded words can legally exist in corpora on disk.
- classify.py:414 pairs are morph form/gloss, not wordforms; strip there would be a semantic change (glosses), keep it out of the wordform rule.
- Persisted: corpus `assertions[].word` (NFC, unstripped), words.txt, results.jsonl `wordform`. Nothing is persisted STRIPPED.
- Would comparison-time strip break stored-form matching? No: stripping both sides only widens matches (padded stored " abc" now matches "abc"). The one behaviour change: two stored assertions differing only by padding now dedupe at store.py:684 (second becomes `duplicates`, changing count) and build :571 (`excluded` duplicate). Rare, and visible, not data loss. D2 (never rewrite stored data) holds because `Corpus.assertions[].word` would be left as-is; note store.py:687 currently WRITES the NFC key into the in-memory assertions (not file, `load` path) - D2 must say the identity function is used for dedupe key only and `word` stays as stored, else load would silently change normalization semantics (it already NFCs; adding strip there would "rewrite" in-memory forms).

## (3) Verdict

- #4 still REAL: scope unchanged by the delta; the real inconsistency is concrete (scope/worker/filing strip; sandbox_checks:478, store:571/684, classify do not; padded list element reproduces a double-count).
- D2 default HOLDS, no reopen. Add one clarification: shared helper (e.g. `wordform_key(text)=NFC+strip`) used for keys/dedupe/lookup only; `Corpus.assertions[].word` and words.txt content stay as-is. Decision for implementer: whether sandbox_checks:478 should key on stripped form (behaviour change: record then holds stripped words) - recommend yes, it is an input-time key, not stored data.
- D7a CONFIRMED: worker_filing.py:504-513 and worker_real_backend.py:584/604/665 already NFC+strip (target resolution against live LCM, same rule as the helper). They need no behaviour change; at most import the shared helper, but they sit on the write/transaction path (`_wordform_for` feeds filing writes) so keep them OUT of #4 and into lane C; do not touch in the fast path.

## (4) Refreshed lane-C anchors

- `_wordform_for` @ src/flextoolsmcp/server/filing/worker_filing.py:504 (NFC+strip @ :510, :513) (as of cdf1c83)
- `_Wordform...` result class ctor `__init__` @ worker_filing.py:206; `parse` @ worker_filing.py:655 (as of cdf1c83)
- `_wordform_index` @ src/flextoolsmcp/server/parse/worker_real_backend.py:584 (strip @ :604) (as of cdf1c83)
- `parse_raw` @ worker_real_backend.py:460; `_batch_parse` @ :610; `_human_analyses` @ :653 (strip @ :665) (as of cdf1c83)
- `_sandbox_read_words` @ src/flextoolsmcp/server/handlers/parse/sandbox_checks.py:463 (NFC @ :478, truthiness strip @ :479); `_sandbox_raw_words` @ :425; `split_words` @ :113 (as of cdf1c83)
- Related: `_fresh_wordform_index` @ filing/preflight_reads.py:95; `_nfc` @ parse/scope.py:156, sandbox/store.py:496, sandbox/classify.py:167 (as of cdf1c83)
