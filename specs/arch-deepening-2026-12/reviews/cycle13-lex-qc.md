# QC report, cycle 13: #485 (1df777a) and #486 (3bc655b)

The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

**Limits:**
- lex-qc had no diffs, so it reviewed the current file contents only.
- It did not read every golden, the timing evidence, or conftest.py:137-170 in full.

**Score: 84/100. Verdict: CONDITIONAL.**
- Gate 1 (pattern audit): N/A. These are test-only commits, not a bugfix.
- Gate 2 (live evidence): left to the verifier, which was running in parallel.

## P0

None.

## P1

- **tests/test_issue92_write_path_e2e.py:179. The entry-count check is fragile on a shared Target.** The `count_after == count_before` assertion fails whenever any other writer, such as FieldWorks or another session, changes Target during the run. The fixture also has no recovery path after an interrupted run.
- **tests/test_issue92_write_path_e2e.py:158-167. Cleanup runs once, with no retry.** If it fails, the TEST_seed_ entry stays in Target permanently.

## P2

- **tests/test_preflight_goldens.py:173-175. A regenerating run proves nothing.** Regeneration only happens when the env var is set, which is safe. But it rewrites a golden and then compares the output with that new golden, so the regenerating run always passes. The orphan/missing check at :200-203 still applies, because it compares against `EXPECTED_GOLDENS`.
- **tests/test_preflight_parity.py:474-483. The multi-gate pin checks gate names only.** That is weak.
- **tests/test_preflight_goldens.py:48 imports from `test_preflight_parity`.** Many existing tests use this pattern, but it couples the two files. Moving the shared items to `preflight_pin_support` would be cleaner.
- **tests/test_preflight_goldens.py:206-212 produces each output twice (2N runs).** Slow, but acceptable.

## Answers

1. **The #474 test's replacement assertion.** Mostly faithful.
   - The test asserts `status == "validated"` and `project_lock.probed is True`, and the comment at e2e:402-409 explains the choice.
   - That shows the real project was reached, but it is a stand-in, not a literal `run_mode` check.
   - It would be stronger if it also read `tests/live_status.json`, or relied on the `require_live_flexicon` skip.
   - Acceptable as is; P2 at most.
2. **The interface casts in `lookup_lines`.** Correct and idiomatic.
   - admin.py:294 says to cast with `ILexEntry(obj)` before raw property access.
   - `project.Object(guid)` is stable across a reopen.
   - The import inside the code string is right, because that code runs inside the module under test.
   - No flaw seen.
3. **The multi-gate case for #487/#489.** Not strong enough.
   - Checking gate names only will not catch a reorder, a changed `passed` flag, or changed note text.
   - The isolated tests partly cover this: the order test is exact, and the #489 test checks `passed` for each gate.
   - Recommendation (P2): add one more pin on the multi-gate case's `passed` values.
4. **Golden regeneration.** Mostly safe.
   - The env var must equal "1", and the orphan check still holds.
   - Because regeneration writes before it asserts, that one run gives a false green. Reviewing the diff is the safeguard.
   - `* -text` is correct. It stops CRLF conversion, which keeps the byte-for-byte comparison valid on Windows. lex-qc only checked the first line of that file.
5. **The count check on a shared Target.** Fragile; P1.
   - Replace the global count with a check that the run's own entries are gone: after cleanup, assert that no `TEST_seed_` entry with this run's uuid remains, and that the seeded GUID is gone. That removes the flakiness from the shared state.
   - Add a guarded sweep at session start that deletes only `TEST_seed_*` entries. That repairs Target after a crashed run.
   - Add one cleanup retry (P2).
6. **The three isolated intended-change tests.** Yes, each isolates one change.
   - They are separately named, and each pins one thing:
     - the checks order (#487);
     - `passed` on the fixable gates (#489);
     - the narrow recheck after a fix (#488).
   - Their fixtures are independent.
   - The #488 test has extra scaffolding (`_D1Index`) but is self-contained.
   - The multi-gate test at :474 mentions the #489 behaviour in its docstring, but does not assert it.
7. **conftest placement and private imports.** Correct.
   - `require_scratch_project` sits after `require_live_clr` (conftest:137 and :155), and `_load_server_module` is at the end of the file (:395).
   - All four callers now import `_load_server_module` from conftest, so none takes it from another test file.
   - Older cross-file imports remain, such as `test_issue49_validate_only._parse`, but these commits did not add them.
