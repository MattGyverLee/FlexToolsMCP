# Cycle 25: 1b close-out (lex-programmer)

Docs + gh only; no src/ or tests/ edits, no test runs. .gitignore not staged.

## Follow-up issue
#497 "preflight: deferred P2 follow-ups from 1b preflight-module (#484-#492)", label needs-triage.
- Kept: 30 items (A 19 code, B 2 ADR/spec text, C 2 cycle-24 comments, D 7 tests/evals).
- Dropped as already resolved: 20 (stateless host seam, dead writer + aliases, CHANGELOG, Gate N labels, auto-fix note wording, validate_only double parse, bare-body assert, invariant comments, helpers.py docstring names, corpus entries for the 4 new gates, gate->code map/first_reject, issue82 scans, patch_preflight shim, hvo golden, write_enabled test, would-auto-fix note, merge/casting+typo tests, write-run error_code, TOOL-CONTRACT/USAGE, ReadOnlySession docstring).
- Included: cycle 24 P2-a and P2-b, the ADR-0001 carve-out-seam residual, the casting+typo no-auto-fix behaviour. Not included: QC P2-c (harmless guard).
- Caveat: a few kept test-side items (issue303 membership, issue313 compat patch, ReadOnlySession record_* test) were confirmed by grep for existence but not deeply re-verified. The 487 QC "ADR phasing" P2 was not carried (no detail in the reviews).

## Step 3 cross-check
No HEAD or count mismatch. Verification header and live-1b-p1.md both say HEAD 74e77b8; 51ecf35 added only the two docs files after it. 6053 + 49 = 6102 and 1 + 3 = 4 skips are consistent; live was 4/0. The only oddities: empty "pushed sha" in the header, and the informational Target count 252 -> 0 (unattributed, TEST_ count 0 both sides). Recorded in AS-BUILT-1b.md.

## AS-BUILT
specs/arch-deepening-2026-12/AS-BUILT-1b.md (ticket->sha table, verdicts, evidence, carve-out, limits, link to #497).

## #491 close
See the pasted `gh issue view 491 --json state` output below.

`gh issue view 491 --json state` -> {"state":"CLOSED"}
