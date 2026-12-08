# QC #488 auto-fix + #490 runner
The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

# QC Report: #488 (3d74da3) and #490 (0177167), static review

**Score: 86/100. Verdict: CONDITIONAL.** There are no P0 and no P1 code findings. The condition is the Live-LCM evidence gate, which is a BLOCK on process grounds (G1 below). I read the code and tests only and ran nothing.

## Gates
- **Pattern audit:** N/A. This is a refactor, not a bugfix.
- **Live-LCM evidence (BLOCK, process only):** #488 touches the write path, so `specs/arch-deepening-2026-12/evidence/live-488.md` must exist. It does not: the evidence directory holds only `live-1a-P-A2.md`, a timing baseline and a timing script. The programmer report cites "entry_count 252, TEST_ headwords 0" before and after, plus "4 passed". Those are counts, not field values re-queried from the LCM. It also does not state `run_mode: live` or the exact command.
  - **Fix:** return to `/lex-verification` for `live-488.md` with `FLEXLIBS_REQUIRE_LIVE=1`, pre/post field values, and the `tests/live_status.json` cross-check.

## P0
None.

## P1
None.

## P2
1. **`tests/evals/preflight_runner.py:229-233, 267-268`.** The runner assumes the corpus error code equals the gate name, with three exceptions. The mapping is thin, not a second gate chain. Order comes from `report.outcomes`, which `preflight()` defines. The identity fallback is still hand-maintained and could silently diverge. The four new gates currently work only because their names equal their codes (so #491 must check each one).
   - **Fix:** derive the code from `outcome.reject(...).error_code`, or assert in a test that every `GATE_ORDER` name maps to its real code.
   - **Route:** #491, together with the known corpus gap for the 4 new gates.
2. **`tests/evals/preflight_runner.py:263-268`.** The loop re-implements `report.first_reject`. Use `report.first_reject` directly. Route: #491.
3. **`preflight/__init__.py:56, 156`, typo trigger on `unknown_method`.** This deviation from the ticket is bounded and safe (details in the next section), but it is only in the ADR (line 23) and the report, not in #488's text.
   - **Fix:** record it on #488 or in the ADR as an accepted scope change. The ADR already covers it.
4. **`autofix.py:137-140`, `typo_fix_introduces_unprotected_write`.** It checks whether the whole patched script has any unprotected mutation, not only a newly introduced one. This is conservative and safe, because the original had passed the write gate, so it only declines too much. A newly introduced guarded (protected) mutation is allowed. On a read-only run that is harmless, since the guard is false at runtime.
   - **Fix:** document this in the docstring. Route: #489, since validate_only's would-auto-fix reuses it.
5. **`autofix.py:122-140` and `validate_patched_code`.** Neither re-checks write classification. The safety comes only from `_evaluate` re-running every gate on the patched code. That is correct today but implicit. Add a comment in `preflight()` at lines 166-167 saying the recheck from gate 1 IS the write-gate guard, so nobody short-circuits it later. Route: #489.
6. **`tests/test_issue82_writeability_reject_logging.py:257-305`.** The handler wiring tests are still source-text scans (`"... in self._handler_body()"`). They are brittle to reformatting. The shape and behaviour tests above them are real. Route: #491.
7. **`tests/preflight_pin_support.py:269-289`, `patch_preflight`.** It patches every module that has the name, and raises `AttributeError` if none does, so there is no silent no-op. The raise is only for names owned by no module. A name patched in a module that has it but is not the one actually read would pass silently. I spot-checked: `gates.py:727` reads `helpers.compute_casting_decision` through the module attribute, `autofix.py:269` reads `helpers.detect_casting_needs_compat`, and `helpers.py:355` defaults `compat` late. The `execution._compute_casting_decision` wrapper (line 2205) passes execution's own names. Those paths are sound. The issue306 spy test (`test_issue306_unknown_method.py:304-328`) patches the right namespace and asserts on the last sighting. Route: #491.
8. **`gates.py:553-562`, P2-2 wording.** The ACF/hvo notes now use `head` plus `  line N: detail` lines. I could not diff this against the deleted run_module text. The programmer report asserts it matches. Spot-check by golden test. Route: #491.
9. **Missing coverage.** Not seen: a test that `_effective_auto_fix` with `write_enabled=True` yields `auto_fix=False` at the handler seam. `test_preflight_autofix.py:139` covers the preflight seam only. Add one handler-level test.

**Prior P2s routed to #488:** P2-1 is done (`execution.py:2266` passes `stateless=` as a late-bound lambda). P2-2 appears done (item 8). P2-6 is done (ADR lines 19-24 mark the phasing and #489).

## Focus items
- **Item 2, typo fix on `unknown_method`:** at most one typo fix, guarded by `"typo" not in done`. It works on the chain gate's raw issues and requires all issues to be fixable (`try_auto_fix_typos` rejects partial fixes). The patch must pass `validate_patched_code` plus the unprotected-write check, then the full gate chain re-runs. Safe and bounded.
- **Item 3, loop bounds:** each iteration either breaks or adds a kind to `done`, so there are at most 2 fixes and 3 evaluations. It terminates. The first-reject cut is in place: casting is the first reject for casting, and the two trigger gates for typo. Any other first reject breaks the loop. A declined fix breaks the loop, which prevents retrying.
- **Item 4, `session.summary()`:** a pure dict read (`session.py:882`) with no side effects, called once per reject. It is cheap. Slight waste on the redirect path only.
- **Item 5, rewrites:** issue313 is strengthened. Casting is forced to reject at the error tier, and the test asserts that atomic-iteration still wins and that casting does not. Issue80 now pins `GATE_ORDER` (write-safety gates before both discovery gates) plus behavioural cases for write-safety under provenance skip and for read-only discovery. That is stronger than a source scan. Issue82 keeps its behavioural log tests, and the three handler-wiring scans are weaker (P2-6).
- **Item 6:** see P2-7. No false-green found.
- **Item 7, left for #491:**
  - the re-exports at `execution.py:195, 2989-2992` and the aliases around line 205-222
  - the wrapper `_compute_casting_decision` (line 2205)
  - `_build_validate_only_checks` kwargs form
  - the `_log_discovery_gate_notes` helper
  - `patch_preflight` and its underscore-stripping shim
  - handler source-scan tests (issue82)
  - the remaining `execution_mod` patches of names no longer read there
- **Item 8, #490:** see P2-1 and P2-2.

## Suggested routing
- **To #489:** P2-4 and P2-5. They build on `autofix.py` and the would-auto-fix check.
- **To #491:** P2-1, 2, 6, 7, 8, 9 and the corpus entries for the 4 new gates.

## Safety property
An auto-fix cannot reach a write run. The switch is off twice over: `_effective_auto_fix` returns `... and not write_enabled` (`execution.py:2217`), and `preflight()` independently checks `request.auto_fix and not request.write_enabled` (`__init__.py:148`). `write_enabled` is computed once (`execution.py:3150`) and never reassigned. Test coverage at the preflight seam: `test_preflight_autofix.py:139` (write runs never auto-fix) and `:121` (request never mutated).

A fix cannot silently change the mutating classification, because every accepted fix triggers `_evaluate` on the patched code from gate 1. That recompute includes `reflection_bypass`, `nested_unit_of_work`, `unprotected_writes` (which recomputes `cud_info` and `cert` on the patched code, `gates.py:489-490`) and the hvo and addcustomfield gates. `report.cud_info`, `report.cert` and `report.code` all come from the final context, so `is_mutating_script`, `needs_lock` and the write certification describe exactly the code that runs. Execution.py also re-certifies on final code (`~4233`). The typo path adds an explicit decline for a newly unprotected write.

A read-only fix can turn a script into a protected-mutating one (a typo corrected to a mutating method inside a guard). The classification then reads "mutating" from the patched code, `needs_lock` stays False because `write_enabled` is False, and the guard is false at runtime. A fix cannot make a mutating script look read-only, because the pre-fix script already failed or passed the same gates. The reverse is not possible either, since casting rewrites only add casts and typo corrections go through the gate re-check. The remaining caveat is process, not code: no live-LCM field-value evidence yet (gate G1).
