# QC delta on 1b P1 fix commit
The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

# QC Delta Report: 8651794 (refs #491)

**Score: 93/100. Verdict: PASS.** No new P0 or P1. I could not run tests.

## Checklist

1. **Spec P1 (Gate N labels): MET.**
   - `gates.py:134-1059` restores every `# --- Gate N: name ---` label. Gates 1, 2, 3, 3a, 3a2, 3b, 3b2, 3c, 4, 5 and 8-16 match `gate-labels-1df777a-parent.txt` in number and name. The Gate 13 label is at l.411, Gate 15 at l.563 and Gate 14 at l.597. This reflects the non-positional order in `GATES`, and the module docstring says the numbers are historical ids, not tuple positions.
   - Gates 6 and 7 (`gates.py:792`, `:848`) are not in the grep file. I could not check them against the original; the doc cross-references are consistent with them.
   - `docs/workflow-detail.md:200` and `:321` now say entity typo is Gate 11. `:428` replaces "Gate 11 acquires the asyncio.Lock" with "exclusive-access ladder (not a numbered gate)".
   - `:428` and `:438` still say "gates 3-10", but this is a tree-reuse range and not a dangling ref.

2. **Domain P1 (auto-fix note): MET.**
   - `autofix.py:248-249` (`build_auto_fix_note`) adds "Auto-fix applies to read-only runs only: a write_enabled=True run is rejected until the source is edited."
   - `describe_fixes` (`autofix.py:277-281`) appends "(read-only runs only; a write_enabled=True run is rejected until the source is edited)".
   - Both goldens and `make_golden.py` carry the same text. `TOOL-CONTRACT.md:112-114` documents it.

3. **Standards P1a (dead copy and aliases): MET.**
   - A repo-wide grep (excluding specs/) finds no `_record_inline_discovery`, `_RAW_UOW_PATH` or `_inline_discovery_docs` in `src/`.
   - The only hits in `tests/` are the local import alias at `test_rejection_payloads.py:146-174` and a docstring at `:143` that still names the old helper. The docstring is cosmetic.
   - Callers now use `_pf_helpers.inline_discovery_docs` and `_pf_helpers.RAW_UOW_PATH` directly. The remaining comment hits are in CHANGELOG history (`CHANGELOG.md:2635`) and STATUS.md.
   - The comment at `helpers.py:89` now points to `session_updates.record_inline_discovery`, which exists (`session_updates.py:24`). The tests at `test_issue340_inline_discovery_resubmit.py:22,175,185` are retargeted to it.

4. **Standards P1b (CHANGELOG): MET.**
   - `CHANGELOG.md:54-63` covers #485-#492 and sits in the same list as the #480 entry. I did not read the section heading above it.
   - It also states the write-run rejection.

5. **Standards P1c (stateless=): MET.**
   - `execution.py:2230` passes `stateless=stateless`, and `:3230` supplies `env.host.stateless_mode()`.
   - `test_preflight_discovery_log_host_seam.py` is not tautological. The environment says "not stateless" and is asserted so. The host says stateless, and `stateless` is passed into the function.
   - Without the kwarg, the function would see not-skipped, would log "zero prior discovery", and `assert not any(_ZERO_DISCOVERY...)` (l.679) would fail. The second test (l.682) guards the other direction.

6. **Carve-out ruling on cycle 22 P1-1: ACCEPT.**
   - `test_exclusive_access_gate.py:427-430` carries the comment.
   - Spec #484 puts the exclusive-access gate out of scope, so `_read_active_writing_systems` and `_peer_schema_guard_available` are write-ladder plumbing. That is the same class as `project_discovery` and `project_access`, which I already allowed.
   - The comment makes the exception explicit.
   - Residual: ADR-0001 was left unedited. Leaving it unedited is acceptable, but it should be folded into the follow-up issue, because the ADR will not say a patch seam is permitted there.

7. **Regressions: MET, with one note.**
   - The `execution.py` removals are dead code, an alias swap, or a delete of an unreferenced function.
   - `validate_only` now takes `code_tree = _pf_report.code_tree` (`execution.py:2439-2440`).
   - `code_tree` can be None only if the syntax gate failed, because `ctx.tree` is set only by `ast.parse(ctx.code)`. The old pre-parse failed in exactly that case. I found no path where the old parse would succeed and the report's tree would be None.
   - With `auto_fix=True` the report's code and tree are the patched ones (`preflight/__init__.py:175-180`). The exclusive-access report matters only when `write_enabled`, and auto-fix is skipped then (`:152`), so the code is the submitted code in every relevant case.
   - Residual: the old pre-parse was unconditional, so a `validate_only` call with `write_enabled=False` and an auto-fixed typo now gets a patched tree. That path never reads it.

## New findings

- **P0/P1:** none.
- **P2-a:** `test_rejection_payloads.py:143` docstring still says `_inline_discovery_docs`.
- **P2-b:** `execution.py:1683-1688` comment ordering is awkward. The "(`_pf_helpers.RAW_UOW_PATH` below.)" prefix now sits above a comment block with no assignment under it, so it is a dangling comment.
- **P2-c:** the poisoning-regression addition (`test_tool_poisoning_regression.py:769-784`) is a scope extension beyond the five P1s. It is harmless and a legitimate guard.

I deducted 7 points: the Gate 6/7 labels could not be checked against the original, the carve-out leaves ADR-0001 undocumented, and the P2-a/P2-b leftovers.
