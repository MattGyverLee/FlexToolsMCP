# Cycle 9 G2 - lex-programmer report (T020.3b)

Commit: 159e19b on main, pushed. Only tests/test_envelope_sweep.py changed.
Message uses "refs #479". CHANGELOG not touched: CONTRIBUTING requires it under
"PR Rules" only; this is a direct-commit test-only change.

## P1 items
- P1-c: assert_unchanged(before, after, label). Labels: "src/flextoolsmcp/index/",
  "isolated index copy", "real ~/.flextoolsmcp". Self-test checks the label shows up.
- P1-b: new self-test test_selftest_reemit_check_detects_extra_dropped_from_nested_error.
  _assert_reemit now checks each extra at top level AND in after["error"]
  (message "extra field not kept in nested error"); applies at both re-emit sites.
  Duplicate-key hook, helper (parse_recording_duplicates) and its self-test deleted.
- P1-a: isolated_home calls redirect_home_constants, which patches by value
  (so dual imports are covered) these import-time constants into tmp home:
  - flextoolsmcp.config.CONFIG_DIR
  - flextoolsmcp.config.CONFIG_FILE
  - flextoolsmcp.file_utils.USER_DATA_DIR
  - flextoolsmcp.server.backup.BACKUP_ROOT
  Other Path.home() sites resolve at call time and follow HOME/USERPROFILE.
  New test test_isolated_home_redirects_import_time_constants asserts it.
  Tripwire NOT narrowed (still covers config, recipes, backups, session state);
  so a concurrent live server can still trip it; it is a backstop only.
  logs/old logs/hf are pruned during os.walk (dirnames[:] at the root).
  server.py's HF_HOME setdefault is an env var set at import, left as is
  (semantic search is disabled, no HF writes).
- Spec gap: test_success_checked_tools_are_all_cold_start_safe.
- Docs: lazy-snapshot note on home_tripwire; run_module case labelled adapter
  check; line-number citations replaced with symbol names; module docstring updated.
- Skipped: server.sandbox.store sys.modules teardown (not trivial).

## Red-step evidence
Added the nested-extra self-test first, ran it against the OLD _assert_reemit:
  pytest -k nested_error -> "Failed: DID NOT RAISE AssertionError" (1 failed).
After the _assert_reemit change it passes.

## Test counts
- tests/test_envelope_sweep.py: 99 passed, 1 skipped.
- Full `-m "not requires_flex" tests` (default order): 5830 passed, 4 skipped,
  120 deselected, 0 failed (21m39s).
- git status --porcelain src/flextoolsmcp/index: empty.
- git diff --stat: tests/test_envelope_sweep.py only (128+/62-).
- Pre-commit hooks all passed; no files changed by hooks.
