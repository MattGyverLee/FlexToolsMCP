# Cycle 5 /code-review: items 1a and 4

**Range:** `git diff 49fff44 6ac1be0 -- src tests` (14 files, +776/-125). Docs-only commits in the range are ignored.

**Commits:**
- 1a: 84c2286, 775ecbc, 2cc2b61, 2539841, 1fd3c0f, 867e8b1, 6ac1be0
- item 4: 10e391d, 7b78918, 16001bb

**How it ran:** the main session ran the two axes as parallel sub-agents.
- Standards checked against CONTRIBUTING.md, CLAUDE.md, docs/TOOL-CONTRACT.md, docs/FLEXTOOLS-STYLE-GUIDE.md and the Fowler smell baseline.
- Spec checked against issues #469-#477 and the CAMPAIGN.md grill sections.

Each finding is tagged [item, severity], where severity is the main session's triage: P1 = fix before closing the item, P2 = follow-up. The two axes are reported separately and not reranked.

## Standards

### Hard violations

1. **[1a, P1] PEP 8 E225 at execution.py:3072.** `writeability =build_writeability_payload(` breaks CONTRIBUTING "Code Style: Follow PEP 8". Ruff selects only B/E4/E7/E9/F, so it does not catch this.
2. **[1a, P1] No CHANGELOG entry** (CONTRIBUTING, PR Rule 1). validate-only's `checks[]` gained four gates and a new `note` on `undiscovered_entity`.
3. **[1a, P1] docs/TOOL-CONTRACT.md is not updated.**
   - The rows for other preflight codes say "(and the `validate_only` gate of the same name)". The `nested_unit_of_work` and `hvo_literal_write_risk` rows don't.
   - The hvo row still says "write-enabled runs only", but validate-only now reports a read-only warn.

### Judgement calls (Fowler baseline)

**[1a, P1] Duplicated Code: the severity rule is copied into validate-only.** This confirms QC (a). The write-reject / read-warn rule is re-coded at execution.py:3014-3056; the real run's version is at :4722/:4754 and :5484-5505. The message text is reworded rather than copied, so the two will drift. Drift has already started:
- **Ordering:** VO checks hvo (14) before acf (15); the real run checks acf first.
- **Truncation:** VO truncates findings to `[:5]`; the real run does not.
- **Gate 16:** VO reads `getall_check["suggestion"]`; the real run loops over `issues[].suggestion`.

**[4, P2] Duplicated Code: `str(x or "")` at every `wordform_key` call site.** It appears 8 times, although `wordform_key` already handles `None`. Fix: have it accept `Any` and call `str()` inside.

**[4, P1] Mysterious Name / contract breach: `wordform_key` is used for display text.** This confirms QC (e), and it is worse than reported. wordform.py's docstring says the key is "for KEYS only", yet scope.py uses it to build displayed genre and text names and the ambiguity message. store.py also keeps its own `_nfc`, so two normalisers now sit side by side.

**[1a, P2] Duplicated Code: `_missing()` in test_issue92_write_path_e2e.py.** It is the third verbatim copy, after test_parse_live_cp4.py:95 and test_parse_live_cp5.py:155. It belongs in conftest. The old e2e tests also still call `handle_run_module` by hand instead of using `seeded_entry.run`.

**[1a, P2] Feature Envy: test_issue92_write_path_gate.py imports another test module** and reaches into its privates (`e2e._SCRATCH_PROJECT_ENV`, `e2e._scratch_project_name`). This goes away once `_missing` moves to conftest.

**[1a, P2] `_Seeded.lookup_lines` scans `LexEntry.GetAll()` for a GUID.** The server's own hvo advisory says to use `project.Object(guid_str)`.

**[1a, P2] Teardown asserts inside `finally`.** When the test body fails and cleanup fails too, the cleanup error hides the real one.

**[1a, P1/P2] test_preflight_parity.py:**
- **P2:** the assertion at :266 is implied by `vo == real`. `expected_reject` (:274) and `vo_verdict_entry` (:317) are defined after their use, and `vo_verdict_entry` returns an entry, not a verdict.
- **P2:** `tag in json.dumps(data)` is a loose substring match.
- **P1:** `_fresh_session` changes the module-global `session_state` with no teardown, so state leaks into later tests. Use monkeypatch.
- **P2:** `get_api_index` is patched twice.
- **P2:** the `Row` docstring lists only "reject" and "pass", but rows also use "warn" (Primitive Obsession: use an Enum).
- **P2:** `_run(row, False, True)` takes two bare booleans.

**[1a, P2] A comment was lost in the extraction.** The reason sticky auto-discovery is not re-qualified (doing so could reopen a write gate) is missing from `_plan_read_only_auto_discovery`'s docstring.

### Style guide

No violations. The fixtures are bare snippets, which the guide allows, and their writes are guarded by `if modifyAllowed:`.

## Spec

The key binding decisions all hold:
- `tests/evals/` and validators.py are untouched.
- Gates 13-16 are appended, with no renumbering.
- `undiscovered_entity` is edited in place in Gates 6+7.
- The warn tier is `passed: true` plus a `note`.
- Gate 16 is silent in flexicon mode.
- Store D2 holds.

No blocker.

### (a) Missing or partial

1. **[4, P2] #475 doesn't check the record or words.txt.** The ticket says the word "appears once (as `abc`) in the run record and words.txt". The test only checks `runner.last["wordforms"]` and `word_count`.
2. **[4, P2] #476 doesn't check D2 on the seed path.** `test_seed_padding_only_duplicates_keep_first` never checks that the kept assertion's `word` is still `" abc"`. Only the load test does.
3. **[1a, P2] #474 never asserts `run_mode: live`.** The evidence file shows it, but that file still has 5 uncommitted lines.

### (b) Scope creep (minor, defensible)

1. **[1a] #473 extracted `_plan_read_only_auto_discovery` from `handle_run_module`.** This changes the real-run path, but the logic is the same: it is the agreed shared-helper route, not a restructure.
2. **[1a] #469 grew from one file to two.** It added `tests/test_issue92_write_path_gate.py`, a new mock test, which contradicts the ticket's "one file" and "mock suite unchanged".
3. **[1a] 6ac1be0 seeds entries named `TEST_TEST_seed_*`.** The doubled prefix is cosmetic.

### (c) Implemented but looks off

1. **[1a, doc] #473's issue text** says to use the next Gate label. The code correctly follows the campaign decision to edit in place; the issue text needs correcting.
2. **[1a, P1] Write-run gate order differs.** The real run checks raw_addcustomfield (:4722) before hvo_literal (:4754); VO orders hvo (14) before acf (15).
   - Per-gate verdicts match.
   - But for a module that trips both, VO reports two rejects while the real run reports only addcustomfield.
   - The parity harness's one-gate-per-fixture rule hides this. It is the same root cause as the Standards duplicated-rule finding.
3. **[4, P1] #477 applies the wordform rule to non-wordforms.** Genre names, abbreviations and text titles now go through `wordform_key`. Behaviour is the same, but "Same wordform" now covers text that isn't a wordform. Same finding as Standards.
4. **[1a, P1] E225 at execution.py:3072.** Same finding as Standards.

## Summary

- **Standards:** 3 hard violations plus 9 judgement-call groups. Worst: the copied severity rule and message text in VO Gates 14-16 (already drifting in order, truncation and suggestion source).
- **Spec:** 3 partial, 3 creep, 4 off. Worst: the write-run order mismatch between Gates 14 and 15, which the one-gate-per-fixture harness hides.
