# Cycle 8 T020.3 verification (mock; envelope sweep, no LCM touched)

Scope: 8d5a105, #479 commit, resolve_property status fix (2d78609). Not an LCM write path.

1. Full mock suite x2, random order: PARTIAL / FAIL as run.
   pytest-randomly is NOT installed and the repo configures no randomization. I used a
   throwaway full-shuffle plugin (scratchpad, not in repo), seeds 1111 and 2222.
   - seed 1111: 5 failed, 5823 passed, 4 skipped, 120 deselected
   - seed 2222: 8 failed, 5820 passed, 4 skipped, 120 deselected
   Failures are all outside test_envelope_sweep.py: test_preflight_parity
   (validate_only_does_not_mutate_discovery_state, 4 params, both seeds),
   test_canonical_intents::test_rows_are_flagged_and_ready_to_import (both),
   test_list_recipes source_all / source_local_only (seed 2222 only).
   Those three files pass in default order (47 passed). So: cross-module order
   dependence under full shuffle. Not shown to be caused by T020; not bisected against
   the pre-T020 tree. Recommend lex-lead decide whether to bisect.
   Default-order full run not repeated by me.
2. Module alone, -p no:randomly: PASS. 97 passed, 1 skipped, 0 failed, 0 xfailed
   (skip = zero-param tool, line 350, by design). Strict xfail gone.
3. Index guard: PASS. `git status --porcelain src/flextoolsmcp/index` empty before and
   after every run.
4. Self-tests: PASS (present and passing): selftest tripwire_detects_change,
   unclassified_dummy_tool, classification overlap/stale, duplicate_key_parser
   (object_pairs_hook), reemit_check_detects_lost_dup_and_dropped_extra,
   isolated_index_override_is_scoped.
5. resolve_property: PASS. test_resolve_property_every_success_branch_carries_status
   parametrized kclsid / not_found / found; each asserts status == "ok", _contract ==
   CONTRACT_VERSION, no error keys.
6. Teardown ERROR: none seen in 3 sweep-module runs and 2 full runs (0 ERRORs).
   Cycle-7 one-off not reproduced.

Overall: item 1's "0 failed" is not met under my ad-hoc shuffle (order-dependent
failures in unrelated modules); all T020-owned checks pass.
