# cycle4 #475 lex-programmer (lane C)

- Rule: `src/flextoolsmcp/server/parse/wordform.py` `wordform_key(text: Optional[str]) -> str` (NFC + strip; None -> "").
- Routed: `handlers/parse/sandbox_checks.py` `_sandbox_read_words` key (unused `unicodedata` import removed).
- Red: `TestParseWordList::test_padded_and_bare_list_words_are_one_wordform` (words=[" abc","abc","abc\t"]) failed: `[' abc','abc','abc\t'] == ['abc']`. Asserts wordforms handed to the runner (feeds record/words.txt) and scope_fingerprint word_count == 1.
- Green: that test + 5 unit tests in `tests/test_wordform_key.py` (NFC, trim, internal spaces, empty, None).
- Mock suite (before rebase): 5699 passed, 3 skipped, 119 deselected. After rebase (already up to date): 135 passed on changed files.
- Pushed: see sha in return message (fast-forward to origin/main).
- Index guard: clean after every pytest run and commit; no index files staged.
- Note: the pre-commit hooks ran and passed. Worktree branch arch/4-wordform-identity not pushed.
