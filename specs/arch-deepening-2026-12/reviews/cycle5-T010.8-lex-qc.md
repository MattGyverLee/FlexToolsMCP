# QC report: cycle5 T010.8, item 1a (preflight parity)

Written by the main session from lex-qc's returned body. lex-qc has no Write tool.

**Score: 88/100.** Status: ISSUES, no P0. Recommendation: approve after the P1 fixes, or approve and file them as follow-ups.

**Pattern-audit gate: PASS.** The commit bodies reference the sibling sweep (#471-#473), and the parity table serves as the audit.

**Live-LCM gate: PASS for #474.** The evidence file `live-1a-P-A2.md` is `run_mode: live` and has pre/post gloss values and cleanup.

What lex-qc did not do:
- open `tests/live_status.json`;
- re-run anything;
- check whether #470-#473 are mock-testable only or need live evidence of their own.

## Issues

### P1

**The severity rule is copied into validate-only for Gates 14-16** (`src/flextoolsmcp/server/handlers/execution.py:3013-3057` for Gates 14 and 15, `:3066` for Gate 16).
- The detectors are shared: `detect_hvo_literal_args`, `detect_raw_addcustomfield_risk`, `detect_getall_unsafe_idiom`. They cannot drift.
- What can drift:
  - The write/read split. The real run has its own `and write_enabled` conditions at `:4722` and `:4754`.
  - The note wording. The message text (`[hvo stability]`, `[raw AddCustomField]`) is duplicated in VO.
- The parity table only catches drift on its fixture rows.
- Fix: extract a shared `_classify_gate14/15(check, write_enabled)` helper, as was done for #473.

**A near-tautological assertion** (`tests/test_preflight_parity.py`, `test_validate_only_and_real_run_agree`, from the Gate 16 commit).
- `all(c["passed"] ...) or expected_reject(...)` adds no check beyond `vo == real`.
- `expected_reject` is defined after its use, at the bottom of the file.
- Fix: remove the assertion, or fold it into the table.

### P2

- `execution.py:3072`: `writeability =build_writeability_payload(` is missing a space (E225). It was introduced in the Gate 14 commit.
- `execution.py:4599`, `:4728`, `:4760`: `log_dir_fn=` is mis-indented. This predates 1a, so no action is needed.
- `real_verdict` detects a warning with `real_warning_tag in json.dumps(data)`. This is a loose substring match over the whole response, so the tag could match unrelated text. Scope it to the `warnings` field.
- Gate 16 is silent when the module is clean, so VO then emits no `checks[]` entry for it. The gate count therefore varies (20 or 21), which makes the "20" assertion fragile. Document this in `docs/TOOL-CONTRACT.md`.

## Checks

**1. Shared predicate: partly.**
- Gate 13 and the #473 helper are exact shared predicates.
- Gates 14-16 share the detector, but the severity split and the note text are duplicated (see P1).

**2. Parity harness: complete.**
- Each gate (13-16) and each #473 outcome (none, auto-discover, redirect) has a write row and a read-only row through `handle_run_module`, with execution faked and a fresh session per run. None escape it.
- The api_mode rows cover Gate 16's stable case and its silent case.
- It does not exercise several gates in one module. That is by design.

**3. VO mutation: none found.**
- `_plan_read_only_auto_discovery` and `_resolve_for_auto_discovery` only read the session and the index, and VO records nothing.
- `test_validate_only_does_not_mutate_discovery_state` snapshots the session state.
- The live #474 test checks the LCM across a reopen.

**4. Tests: OK.**
- The gate count is consistent: 17 -> 18 (#470) -> 20 (#471 adds two gates). Gate 16 is conditional, and the clean-module list correctly omits it.
- The old test changed by #473 asserted `validation_failed` for POSOperations on a read-only run. That was a false failure, and the new pass-with-note expectation is correct. The side-effect assertions are kept.
- In the issue92 fixture, `seeded_entry` selects by GUID, and no `entries[0]` remains. The `_seeded_entry` teardown asserts that cleanup succeeded and that the entry was found. No assertions were weakened. The `finally` block now sits inside the fixture teardown.

**5. Style and envelope: OK, with a complexity note.**
- The envelope shape is consistent: `passed`, `issues` and `note` are used as in the existing gates.
- `_build_validate_only_checks` keeps getting more complex. Consider splitting it per gate (item 1b).

Files reviewed: `src/flextoolsmcp/server/handlers/execution.py`, `tests/test_preflight_parity.py`, `tests/test_issue49_validate_only.py`, `tests/test_issue92_write_path_e2e.py`
