# #476 report
Rule: server/parse/wordform.py (wordform_key) from #475; store.py keys at seed and load now use it.
Red: 2 new tests failed (seed kept 2 assertions; load kept both " abc" and "abc").
Green: tests/test_sandbox_store.py 75 passed.
D2: load test asserts corpus.assertions == [{"word": " abc", ...}] (stored text, not stripped key); duplicates == [{"word": "abc", index 1, kept_index 0}]. Assertion word still written via _nfc (unchanged behaviour); nothing on disk rewritten.
_nfc kept: still used for the stored assertion word at both sites.
Mock suite: 5703 passed, 3 skipped, 119 deselected.
Index guard: clean after every run/commit.
sha: see handback.
