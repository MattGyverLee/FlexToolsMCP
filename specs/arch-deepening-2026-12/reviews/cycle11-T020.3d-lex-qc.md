# Cycle 11 delta QC, T020.3d (fa1a90f, d721275)

The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

Both fixes hold up: the #482 opt-out and the #479 site-1 nested `next_step` check.

**Score 93/100. APPROVE.** No P0 or P1; two minor P2s.

## Checks
1. **The opt-out is set before every early return.** PASS.
   - tests/conftest.py:52 sets the variable before the `LOG_DIR` early return at :53.
   - The FakeTool env loop (:221) deletes only names that start with its own prefix (FAKE_GEN_ etc.), so it cannot remove the variable.
2. **The update-check tests see the right setting.** PASS.
   - tests/test_update_check.py:24 removes the variable with `delenv` in an autouse fixture.
   - The tests that set it again (:172, :178, :186, :192) share the same monkeypatch instance, so their `setenv` always runs after the `delenv`, and teardown restores "1".
   - The other tests monkeypatch `ensure_background_refresh`. The remaining two (:216, :225) do nothing harmful with the variable unset.
3. **Nothing hides the leak.** PASS, with limits.
   - `update-check.json` is not in `_HOME_TRIPWIRE_SKIP`. tests/test_envelope_sweep.py:431 lists only `logs`, `old logs` and `hf`.
   - Grep finds no `setenv` of the variable in the sweep. The only match under tests/ is conftest.py:52.
   - src/flextoolsmcp/update_check.py:46-61 has no opt-out logic beyond the existing env check.
   - lex-qc could not confirm that src/ has no diff, because it cannot run git. The programmer's report says there is none.
4. **No test needs a real update notice.** PASS. tests/test_refresh_indexes.py:121 only removes `update_notice` as a precaution, so it works with or without the notice. No test requires `update_notice` in an envelope.
5. **The nested `next_step` check would catch a missing value.** PASS.
   - `_assert_reemit` (tests/test_envelope_sweep.py:678) asserts `nested.get("next_step") == value`.
   - The test passes `next_step=added` (:733), and :732 asserts that `added` is not empty.
   - If `next_step` were removed from `after["error"]`, the nested value would be None and the assertion would fail.
   - The test at :577 only checks that `opted_out()` is True. That is enough, because the tripwire is the real guard.

## P2
- **tests/conftest.py:52 uses `setdefault`.** A developer shell with `FLEXTOOLSMCP_NO_UPDATE_CHECK=0` or "false" turns the thread back on, along with the real-home write. Either assign the value outright, or keep the override on purpose and say so in the comment.
- **tests/test_envelope_sweep.py:733 compares the nested `next_step` only to the top-level value.** It has no independent expected value, so it would pass if both were wrong in the same way. Acceptable as it stands.
