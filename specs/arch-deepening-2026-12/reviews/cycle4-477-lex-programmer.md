# cycle4-477 lex-programmer
- Sites migrated (scope.py): genre name + abbreviation, text name (match + candidate list), wordform form, words-scope; worker_backend.py stub words scope. All via wordform_key(str(x or "")) (str() preserves old _nfc coercion).
- Helper deleted: grep "_nfc" in scope.py + worker_backend.py = 0 hits; unused unicodedata import removed.
- Tests: existing assertions unchanged. No test pinned strip on words/forms, so added test_words_and_wordform_forms_are_stripped_but_internal_space_kept (tests/test_parse_scope.py), green on the new code (semantics identical).
- Mock suite: 5711 passed, 3 skipped, 119 deselected.
- Index guard: clean after pytest and commit.
- Sha 16001bb pushed to main (closes #477). Hook fix: f-string inner quotes use single quotes (py3.10 ruff). Full mock suite ran before that one-char quote change; changed tests rerun after rebase: 48 passed.
