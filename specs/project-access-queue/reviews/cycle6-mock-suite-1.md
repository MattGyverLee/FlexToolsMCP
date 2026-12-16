# Cycle 6, full mock suite after group 1 (refs #499)

Run by lex-verification at 25788a6, clean tree, no file changed.

- `-m pytest -q -m "not requires_flex" tests`: 6568 passed, 4 skipped, 159 deselected, 0 failed,
  43 subtests passed, 66 warnings, 993.79 s. Pytest's own exit code 0 (C:\tmp\paq-c6-full.rc).
- One warning worth a look: "Event loop is closed" (RuntimeError,
  PytestUnraisableExceptionWarning). It failed nothing.
- `scripts/validate_integrity.py server`: passed, read from its output (32 tools registered and
  documented).
- Leftovers: none of this round's worktrees. Two python.exe processes (11040, 16388) were not
  identified and not touched.
