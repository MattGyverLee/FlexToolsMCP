# #472 getall_unsafe_idiom Gate 16 (lane A)
- Red: getall_unsafe_idiom_stable (read_only, write) failed: "validate-only reported no 'getall_unsafe_idiom' gate"; 14 other rows passed.
- Green: tests/test_preflight_parity.py 16 passed.
- Mock suite: 5720 passed, 3 skipped, 119 deselected, 43 subtests passed.
- Change: Gate 16 after Gate 15 in _build_validate_only_checks; passed:true + note; no entry when detector silent (flexicon). Parity Row gained api_mode / vo_silent; test sets session api_mode per row.
- Commit 2539841, pushed to origin main, closes #472.
- Index guard: clean after every run and commit.
