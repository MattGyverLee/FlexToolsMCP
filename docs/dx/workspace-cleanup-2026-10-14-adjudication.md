# Workspace cleanup archives (2026-10-14) — adjudication record

**Issue:** [#376](https://github.com/MattGyverLee/FlexToolsMCP/issues/376)

**Status:** Investigation complete (2026-12-29). Verdicts await Matthew's acceptance; **no bundles or loose files have been deleted** from the local VM.

**Location:** `~/workspace/archives/cleanup-2026-10-14/` and loose artifacts under `~/workspace/` on Matthew's FieldWorks VM (not present on cloud agent hosts).

**Verification baseline:** Full per-branch adjudication used `origin/main` at `8144709` (2026-12-29). Spot-check on repo `main` at adjudication publish time: `VERSION` remains `2.15.0`; `.github/workflows/test.yml` runs the `py` × `mcp 2.0.0/latest` matrix (amendment 2026-12-28: `ftmcp-369-workflows.patch` is moot).

## Method

Scratch clone of `origin/main`, bundle refs restored into `refs/archive/*`, per-branch `git cherry origin/main <branch>` (patch-id equivalence). Where squash merges make cherry report false positives, tip-tree diff and cumulative patch-id against the merged PR squash commit.

Cherry counts in the tables below are `+unique / −patch-equivalent`.

## Archived branches

| Branch | Bundle | In main? (evidence) | Verdict | Reason |
|--------|--------|---------------------|---------|--------|
| `feat/369-mcp-modernization` | `FlexToolsMCP-stale-refs.bundle` + `-2` (identical heads `1b2e5ec`) | Yes — cherry 9+/0− (squash artifact); tip tree identical to #373 squash `3121c8c`, cumulative patch-id identical | **drop** | Fully landed via #373 |
| `feat/369-refresh-tool` | stale-refs + `-2` (`e8969cb`) | Yes — cherry 0+/1−; #375 **merged** | **drop** | Fully landed via #375 |
| `fix/321-lock-warning-spam` | `FlexToolsMCP-recovery.bundle` | Yes — cherry 0+/1−; #358 | **drop** | Patch-equivalent in main |
| `fix/exclusive-access-gate-review` | recovery | Yes — cherry 2+/0− (squash); tip identical to #360 squash `6673a65` | **drop** | Fully landed via #360 |
| `fix/316-casting-hint-unrelated-interface` | recovery | Yes — cherry 0+/1−; #367 | **drop** | Patch-equivalent in main |
| `fix/318-start-unknown-args-session` | recovery | Yes — #362; stacked reindex commits explained in issue | **drop** | Fully landed via #362 |
| `fix/319-reflection-bypass-flexicon-wrapper` | recovery | Yes — landed via rebased #366 form | **drop** | See issue #376 comment |
| `fix/322-sandbox-unavailable-envelope` | recovery | Yes — tip identical to #361 squash `01f5d0e` | **drop** | Fully landed via #361 |
| `chore/archive-crew-reviews` | recovery | Yes — cherry 0+/1−; #363 | **drop** | Patch-equivalent in main |
| `chore/archive-exclusive-access-gate` | recovery | Yes — cherry 0+/1−; #368 | **drop** | Patch-equivalent in main |
| `fix/flexicon-floor-4.13.0` | recovery | Yes — #374; floor superseded on main (`pyflexicon>=4.14.0`) | **drop** | Landed, then superseded |
| `chore/reindex-flexicon-4.12.0` | recovery | Yes — #364 superset; index superseded | **drop** | Landed, then superseded |
| `chore/369-workflow-floor` | recovery | Yes — tip identical to `bc02a41` on main | **drop** | Workflow matrix on main |
| `feat/issue-218-backup-pruning` | `FlexToolsMCP-218-partial.bundle` + duplicate in `-leftover-branches.bundle` | Yes — #372 **merged** | **drop** | Fully landed via #372 |
| `fix-366-rebase` | `-leftover-branches.bundle` | Yes — patch-equivalent to #366 squash | **drop** | The form that landed |
| `fix/317-audit-recipe-warnings` | leftover | Yes — #359 | **drop** | Patch-equivalent in main |
| `fix/320-run-module-utf8` | leftover | Yes — #357 | **drop** | Patch-equivalent in main |
| `release-365-rebase` | leftover | Yes — tip identical to #365 squash `e7489b7` | **drop** | Fully landed via #365 |

**Bundle consequence (after acceptance):** all five FlexToolsMCP bundles may be pruned — no uniquely valuable commit. Flexicon / keyboard-studio bundles in the same folder are out of scope for #376.

## Loose artifacts (`~/workspace/`)

| Item | In main / superseded? | Verdict | Reason |
|------|----------------------|---------|--------|
| `ftmcp-369-workflows.patch` + `ftmcp-369-patched-workflows/` | Moot (2026-12-28 amendment) | **drop-moot** | Main `test.yml` already runs mcp 2.0.0/latest matrix |
| `ftmcp-216-release.patch` | No — 2.16.0 not cut | **keep** | Refresh headline/date when releasing; do not apply blind |
| `ftmcp-216-release-runbook.md` | No — sequence not run | **keep** | Release procedure record |
| `ftmcp-216-tier2-decision.md` | No — Tier-2 choice unmade | **keep** | Matthew's run/record decision |
| `FlexToolsMCP-modernization-roadmap-issue.md` | Yes — subset of #369 body | **drop** | Filed-issue draft |
| `ftmcp-369-issue-comment.md` | Yes — posted on #369 | **drop** | Comment draft |
| `ftmcp-369-pr-body.md` | Yes — #373 PR body | **drop** | PR draft |

## Summary

- **Drop (after acceptance):** all 18 archived branch refs → five FlexToolsMCP bundles; moot 369 workflow patch dir; three 369 drafts.
- **Keep:** `ftmcp-216-release.patch`, `ftmcp-216-release-runbook.md`, `ftmcp-216-tier2-decision.md` until the 2.16.0 release is executed.

## Human follow-up (out of agent scope)

1. Accept verdicts on [#376](https://github.com/MattGyverLee/FlexToolsMCP/issues/376).
2. On the FieldWorks VM, delete dropped bundles and artifacts per the table above.
3. Record final prune state in a short comment on #376 when done.