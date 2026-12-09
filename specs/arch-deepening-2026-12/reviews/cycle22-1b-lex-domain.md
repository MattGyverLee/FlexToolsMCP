# Domain review of 1b preflight module
The main session wrote this file from lex-domain's returned body, because lex-domain has no Write tool.

**Verdict: CONDITIONAL.** One P1, a wording fix. The rest are follow-ups. I traced the gate loop, the fix functions and the exclusive-access reuse, and read the live-489 evidence. I did not run anything.

**Q1 (verdict and note truth).** validate_only and run_module now use one request factory and one `preflight()`. The live-489 probe showed the same verdict and the same fix (kind, line, original, replacement) in both. The note is attached only to a gate that passes on the patched code (types.py:240-248). That is correct: a "would auto-fix" claim on a gate that still fails would be false. The weak point is how the note is presented, which is the P1 below.

**Q2 (fix safety).** Both fixes run only on read-only runs (`__init__.py:149`). A wrong guess can raise a runtime TypeError or AttributeError, but it cannot write anything. Both fixes recheck the patched code from the first gate. A typo fix must also introduce no unprotected write (autofix.py:122-146). A typo fix needs a match ratio of at least 0.9 and exactly one candidate. These guards are adequate for LCM safety. The gap is the follow-up: a typo corrected to a mutating name inside `if modifyAllowed:` is allowed, and the user is then told to copy it into the source. The later write run goes through the normal write gates, but nobody has reviewed that corrected name.

**Q3 (exclusive access).** Reusing the one certification is correct today. Auto-fix is read-only only, and `_exclusive_access_report` computes matches only when `write_enabled` is true (execution.py:2425). So the gate never sees patched code.

**Q4 (casting plus typo).** Confirmed. The casting gate is first, and `validate_patched_code` declines a casting patch while a chain typo remains (autofix.py:306-308). The typo fix is never tried, so the user gets two rejection round trips. validate_only does list both failures. This is a P2.

**Q5 (wording).** See findings 4 and 5.

**Findings**

1. **P1: the auto-fix note misleads.** `build_auto_fix_note` says that without a source edit "you will see this auto-fix note every time you run this code" (autofix.py:244-247). It does not say that a `write_enabled=True` run gets no auto-fix and is rejected. The validate_only text "would auto-fix: ..." (autofix.py:275) has the same gap, and the gate shows `passed: true` while the overall status is "validated". An assistant will reasonably conclude the code is fine and submit a write run. That run rejects with casting_issues_detected or invalid_api_chain. Fix: add "read-only runs only; write runs are rejected until the source is edited" to both strings. Optionally add a top-level `would_auto_fix` flag in validate_only.

2. **P2: the fixes replace the first match on the line, not the flagged column.** autofix.py:84 and :195 use `str.replace(..., 1)`, although the fix record carries `col_offset`. A hit earlier in the line (a string, a comment, or a longer identifier) gets patched instead. The recheck usually catches this and declines the fix, so the cost is a missed fix, not a wrong run. Use the column or the AST span. Typos also lack the (line, found_at) collision guard that casting has.

3. **P2: mutating typo corrections should be flagged.** If a typo is corrected to a mutating method (for example `MovUp` to `MoveUp`, or a Remove/Add pair), the note should say so and advise review before the source is edited. Alternatively, decline the fix when the replacement is mutating.

4. **P2: the hvo and AddCustomField advisories are partly inaccurate.**
   - gates.py:610-614 says the integer was "typed from the FLEx UI". FLEx does not show hvos to users.
   - gates.py:580-581 says "may corrupt the project". The live-gate record in SHARED-MODE.md describes a silent loss, not corruption.
   - gates.py:587-588 offers `project.CustomFields.CreateField`, which SHARED-MODE.md says fails today with FP_TransactionError.
   - Step 1 (create the field in the FLEx GUI) is right, but it should also say that FLEx must be closed afterwards, or that the change needs exclusive access.

5. **P2: the exclusive-access report mixes the original tree with the final-code certification.** execution.py:2458 and :2473 combine the two. It is harmless today, but a future write-path auto-fix would break it silently. Use `_pf_report.code_tree` and `_pf_report.code`, and add a test.

6. **P2: prepending imports shifts line numbers.** autofix.py:117 puts the imports ahead of the user's code. Runtime tracebacks then differ from the "Line N" numbers in the note, and the prepended line lands before any module docstring or `__future__` import. The recheck rejects the `__future__` case, so only the line-number mismatch needs a mention in the note.

Files: `<WT>` is `D:/Github/_Projects/_LEX/FlexToolsMCP/.claude/worktrees/arch-1b-7-contract-cleanup`.
- `<WT>/src/flextoolsmcp/server/preflight/autofix.py`
- `<WT>/src/flextoolsmcp/server/preflight/gates.py`
- `<WT>/src/flextoolsmcp/server/preflight/types.py`
- `<WT>/src/flextoolsmcp/server/handlers/execution.py`
