# T010.6b - lex-programmer report (refs #474)

Commit: 6ac1be0 on main (pushed). Test-only change to tests/test_issue92_write_path_e2e.py.

Change: new `seeded_entry` pytest fixture (+ `_Seeded` handle) seeds one TEST_ entry+sense via handle_run_module (write_enabled), tracks entry/sense by GUID, exposes GUID-based `lookup_lines`, and in teardown deletes the entry and asserts cleanup succeeded and that the entry was actually found/deleted. Both old tests and the #474 test use it; no `entries[0]` and no Hvo markers remain; all persistence/validate_only assertions unchanged.

Red (before): 2 failed, 1 passed in 43.44s (IndexError: list index out of range)
Green (after): 3 passed in 77.58s (0 skipped, 0 failed; FLEXLIBS_REQUIRE_LIVE=1, Target)
Mock check: 2 passed, 3 deselected

Target lexical-entry count: before 0, after 0 (TEST_ entries: 0). No debug leaks.
Index guard: git status --short src/flextoolsmcp/index empty after every run.

Note: first commit attempt was blocked by the ruff pre-commit hook (unused import); fixed and recommitted. Report/evidence files are uncommitted.
