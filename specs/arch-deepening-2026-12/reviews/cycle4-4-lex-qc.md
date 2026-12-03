# Cycle 4: item 4 QC (lex-qc), with main-session verification

lex-qc has no Bash or Write tool. It reviewed the working tree only and did not run /code-review. The main session wrote this file from lex-qc's returned report and then checked each finding against the three commits.

**lex-qc score:** 78/100 (provisional). **P0:** 0.

## Findings as returned, with the main session's verdict on each

**P1-1 (D2 FAIL at store.py:690 and :587; the assertion `word` is stored as `_nfc(word)`)**
**Verdict: NOT A REGRESSION.**
- Before 7b78918, both sites stored `{"word": key}` with `key = _nfc(word)`, so the in-memory word was already NFC.
- After 7b78918, the key is `wordform_key(word)` and the stored word is still `_nfc(word)`.
- So the stored text is exactly what it was before. The new rule does not strip it, which is what D2 requires. The NFC itself is older behaviour and outside #4.
- Possible follow-up, not a blocker: decide whether load should keep the raw text.

**P1-2 (store.py `_nfc` and `import unicodedata` left behind)**
**Verdict: NOT DEAD.** `_nfc` still has two callers: the stored-word sites above.

**P1-3 (red test at the tool seam unverified)**
**Verdict: VERIFIED.** 10e391d adds a test to tests/test_sandbox_handler.py that calls `_wordforms(..., words=[" abc", "abc", "abc\t"])`. tests/test_wordform_key.py adds unit tests for the rule. The #475 report records red, then green.

**P2-1 (scope.py applies `wordform_key(str(x or ""))` to genre/text names, not only wordforms; the `str(... or "")` is redundant)**
**Verdict: VALID, minor.**
- There is no behaviour change, because scope's old private `_nfc` stripped names the same way.
- A name-normalising call that borrows the wordform rule is a naming smell. Options: a `name_key` alias, or a comment.
- Candidate cleanup for a later pass.

## Decision conformance (lex-qc, confirmed by the main session)

- One shared rule (wordform.py: NFC + strip, internal spaces kept): OK.
- Scope migrated: OK. No `_nfc` is left in scope.py, and the worker_backend stub uses `wordform_key`.
- Store build/load keys migrated: OK.
- D2: OK (see P1-1).
- Sandbox word-list input (sandbox_checks.py): OK.
- Untouched sites (record.py, classify.py, worker_real_backend.py, preflight_reads.py, worker_filing.py): OK.
- No edits under src/flextoolsmcp/index/**: OK. `git show --stat` of 10e391d, 7b78918 and 16001bb lists no index files.
- Red test at the tool seam: OK (see P1-3).

## Gap

/code-review did not run, because the agent lacks Bash. If a Standards+Spec pass is wanted, it needs an agent with Bash. Recommendation for lex-lead: either run it at 1a's G7 for both items, or accept item 4 on this review plus the mock-suite verification.
