# Static QC of #489 VO would-auto-fix
The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

Verdict PASS, 90/100. No P0 or P1 found.
Four P2 items (none blocking), mostly missing test coverage and a doc line.

**Safety (focus 1)**
- `begin_submission` runs at `execution.py:3182`, before the validate_only branch at `:3253`. It is unconditional, so `current_code_sha256` and `current_code_size_bytes` are set on every call, whatever the outcome.
- `project_name` is set by `adopt_resolved_project` (`:3234`) only `if resolved`. The comment "on every call" in `test_preflight_vo_autofix.py:132` is slightly loose. Excluding it is harmless: it is handler bookkeeping, not preflight.
- `begin_submission` also writes `current_is_identical_resubmit` and `current_previous_error_code`. These are not excluded from the snapshot. They are deterministic from the fresh state, so this is not a false red. The test would turn red if a seeded `last_rejected_code_sha256` were ever used.
- The deep-copied `vars(session)` snapshot compares every other field. The guard test `test_real_run_does_change_the_session_so_the_test_can_fail` shows the comparison can detect a real change. The test is sound.
- `preflight()` stays pure: it only returns `session_updates` as data, and the session is wrapped in `ReadOnlySession`.
- Both read-only and write modes are parametrized.

**Write runs (focus 2)**
- `_effective_auto_fix` returns `... and not write_enabled`, and `preflight` also guards on `not request.write_enabled`. This is double-guarded.
- `test_write_runs_are_unchanged_no_autofix_no_note` checks that VO rejects at the gate and carries no note. It also checks the real run has no `auto_fixes_applied`. The real run's `error_code` is only checked against the pair `("casting_issues_detected", "invalid_api_chain")`, not against VO's gate for that fixture (P2-3).

**Parity (focus 3)**
- VO and run_module share the factory, the loop, `_try_casting_fix` and `_try_typo_fix`. That covers the typo whole-script unprotected-write decline, partial-typo decline and the `validate_patched_code` re-check. A path where VO says "would auto-fix" but the real run declines can only come from a difference in inputs. I found none in the code.
- `describe_fixes` reads the same `fix_records` that `build_auto_fix_note` renders, so it names exactly the fix applied.
- Residual risk: if the trigger gate still fails on the patched code (for example a stricter casting recheck, D1), `checks()` appends "would auto-fix" to a `passed: False` entry. The real run would apply the fix and then reject at that gate. This is consistent but misleading, and no test covers it (P2-1). I could not confirm the case is reachable.

**Note plumbing (focus 4)**
- `types.py:245` copies with `dict(entry)`, so the cached entry is never mutated. Merging uses `"; "` and handles an empty or absent note.
- Casting and typo notes land on distinct gates (`casting`, `invalid_api_chain`), so they cannot collide. `would_fix.setdefault(...).extend` is safe, since each kind is applied at most once.
- No test covers the merge with an existing note, nor a combined casting plus typo script (P2-2).

**Contract (focus 5)**
- `docs/TOOL-CONTRACT.md:43` defines `note` generically. `USAGE.md` has no `checks[]` text.
- The existing `hvo_literal_write_risk` rows describe read-only passes carrying a `note`. A one-line mention of "would auto-fix" there is warranted (P2-4).

**Test quality (focus 6)**
- `test_vo_verdict_matches_the_real_runs_outcome` is a real parity check. It maps `casting` to `casting_issues_detected` and compares the first failing gate.
- `test_note_names_the_fix` asserts concrete fix text, so it is not a tautology.
- Coverage is all PinIndex with `skip_api_check=True`, as expected.
- Not covered:
  - typo triggered at `unknown_method`;
  - typo decline through the unprotected-write check;
  - partial typo fixes.
- These are structurally shared code paths, but VO-versus-real parity for them is unpinned.

**P2-4 docstring and P2-5 comment (focus 7)**
- `autofix.py:133-137` "Scope note" is present and accurate: the whole script is checked, so it can only over-decline.
- `preflight/__init__.py:168-171` states that the re-run from gate 1 is the write-gate guard. It is accurate.

**P2 list and routes**
1. `types.py:238-247`: no test for the trigger gate still failing after a fix (misleading note on a failed entry). Route: fix now. Add a test, or skip the note when `not o.passed`.
2. `test_preflight_vo_autofix.py`: add tests for a note merge with an existing note and a combined casting plus typo script. Route: #491.
3. `test_preflight_vo_autofix.py:128`: the write-run test does not compare the real run's `error_code` to VO's failing gate. Route: #491.
4. `docs/TOOL-CONTRACT.md` and `USAGE.md`: mention that a read-only validate_only pass may carry a "would auto-fix: ..." note. Route: fix now, one line.
