# Cycle 22 /code-review, Standards axis: item 1b (preflight-module)

**Range:** `git diff 1df777a^..2d3fc4f -- src tests`. The review ran read-only in worktree `arch-1b-7-contract-cleanup` at HEAD 2d3fc4f.

**Commits:** 1df777a, 3bc655b, 9d2a031, 747ad35, 062f315, 3d74da3, 0177167, dccf0ff, 75aee93, 2d3fc4f.

**Sources:** CONTRIBUTING.md, CLAUDE.md, docs/TOOL-CONTRACT.md and the Fowler smell baseline.

Skipped:
- anything ruff (B/E4/E7/E9/F) or pre-commit enforces;
- the `python3` shebangs (cycle 8 precedent);
- the em-dashes in helpers.py, which are moved text;
- the style guide (no code here generates scripts).

## Hard violations

**[P1] No CHANGELOG entry for any 1b commit.** dccf0ff (#489) adds the user-visible `would auto-fix` note to `checks[]`, and TOOL-CONTRACT.md documents it, but CHANGELOG.md is untouched. That breaks CONTRIBUTING PR rule 1. 1a (e6b7fb1) added its entry at close-out, and 1b needs the same before approval.

**[P1] Dead duplicate writer behind false comments.**
- `execution.py:1918` `_record_inline_discovery` is a verbatim copy of `session_updates.py:24`. Its only call was removed in this range.
- `test_issue340_inline_discovery_resubmit.py:23,169-187` unit-tests the dead copy. No test calls the live writer directly.
- `execution.py:175` says "nothing here re-binds its helpers", and `helpers.py:6` says "execution.py keeps no aliases". The aliases at `execution.py:1688` (`_RAW_UOW_PATH`) and `:1915` (`_inline_discovery_docs`) contradict both.
- Fix: delete the copy, retarget the test, and inline the aliases.

## Judgement calls

1. **[P1] Host-seam leak.** `_log_discovery_gate_notes` (`execution.py:2261`) calls `should_skip_discovery_gates` without `stateless=`, although `stateless` is its own parameter.
   - The call reads the environment, while the gates (`gates.py:780`) read the HostProbe.
   - Under `StaticHost(stateless=True)`, the log says "deferring to per-entity auto-discovery" while the gates skip discovery. 2d3fc4f claims to remove exactly this drift.
   - The fix is one keyword argument.
2. **[P2] Duplicated Code: the casting log format exists 4 times.**
   - Copies: `__init__.py:89-93` (re-inlines `_casting_debug_line`), `gates.py:689,715,755` and `execution.py:3369-3373`.
   - `diagnostic/render.py:146` parses `"Preflight casting:"`, so drift breaks diagnostic reports.
   - `getattr(api, "casting_index", None) if api else None` repeats at `__init__.py:86,121` and `gates.py:726`. It belongs on `_Ctx`.
3. **[P2] A render that mutates shared data.** `_casting_reject` (`gates.py:681-688`) enriches the shared `issues` dicts in place, against the "nothing here writes" docstring.
   - `check()` output then depends on whether `render()` ran first. The evals runner does exactly that (`preflight_runner.py:259-261`).
   - Fix: copy the dicts before enriching them.
4. **[P2] Duplicated plumbing and a Middle Man.**
   - `_run_validate_only_preflight` (`execution.py:2299`, typed `-> Any`) rebuilds `_preflight_env` (`:2205`).
   - `_build_validate_only_checks` (`:2274`) is test-only, and `:2469-2472` repeats its body.
   - `_log_discovery_gate_notes` re-reads `args["source"]` (`:2238`).
   - The redirect inline docs are computed twice: `session_updates.py:69` and `execution.py:3276`.
5. **[P2] Test-shaped production code.** `helpers.detect_casting_needs_compat` (`helpers.py:299`) exists only for 3-argument stubs.
   - Its last user, `test_diagnostic_report_reconstruction.py:685,713`, monkeypatches `pf_helpers`, which contradicts `helpers.py:10-12`.
   - Fix: give the fake `api_index=None` and drop the shim.
6. **[P2] Wrong hint.** `types.py:164` declares `fix_log: Tuple[str, ...]`, but the field holds `(level, text)` pairs.
7. **[P2] Stale docstrings.**
   - `helpers.py:40,42,89` name the removed `_inline_discovery_docs` and `_record_inline_discovery`.
   - `helpers.py:292` names `_build_validate_only_checks` as a gate caller.
   - `autofix.py:283` says "full preflight chain", but the function runs only the casting and chain checks.
8. **[P2] Speculative Generality.** `PreflightReport.failed_gates` (`types.py:188`) has no callers, and `__init__._first_reject` (`:75`) duplicates `first_reject` (`types.py:195`).
9. **[P2] Primitive Obsession (mild).**
   - Gate names are repeated string literals across `GATES`, each evaluator's `name =`, `_TYPO_TRIGGER_GATES` and `RM_WARNING_ORDER`.
   - `Rejection.kind` and `SessionUpdate.kind` are bare strings.
   - Private names cross modules: `__init__.py:34` (`_Ctx`) and `helpers.py:19` (`_accessor_to_ops_map`).
10. **[P2] Missing docstrings on public methods** (CONTRIBUTING Code Style): `GateOutcome.check`, `PreflightReport.passed`/`outcome`/`first_reject`, and the `ports.py` adapter methods.

## Test hygiene

- **[P2] `tests/preflight_pin_support.py`:**
  - `run_module` swaps `get_api_index` by hand (`:230-235`), not with monkeypatch.
  - `:206` clears the real `_SURFACE_CACHE` before patching it.
  - The `run_script_async` fakes at `:171` and `:323` have different signatures.
- **[P2]** `test_preflight_autofix.py:33` imports the private `_POS_MODULE` and `_FakeIndex`.
- **[P2]** `_FakeIndex` is defined in 12 test files, and `PinIndex` and the evals `_FakeAPIIndex` overlap.
- **[P2]** The evals `_FakeSession` (`preflight_runner.py:196`) returns live mutable sets. Wrap it in `ReadOnlySession`.

## Summary

3 P1 and 12 P2. The worst is the dead `_record_inline_discovery` copy, which a test pins while the comments say no aliases remain. It is followed by the missing CHANGELOG entry for #489 and the one-keyword-argument host-seam leak.
