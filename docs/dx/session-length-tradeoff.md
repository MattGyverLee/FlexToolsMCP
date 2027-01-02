# Session-length tradeoff (issue #299)

**Status:** Measured on Cursor cloud-agent cron transcripts (2027-01-02 sample). Policy decision remains with Matthew.

## Question

Fresh sessions pay orientation cost (rules, specs, queue triage). Long sessions pay re-read tax after compaction. Which dominates for this repo’s one-phase-per-session model?

## Method

`scripts/measure_agent_session_cost.py` ingests exported `transcript.json` files (from `cursor-cloud` `batch-fetch-details` with `includeTranscripts`).

| Metric | Definition |
|--------|------------|
| **Startup tool chars** | Inbound tool-result character weight accumulated before the first write/edit tool (`search_replace`, `Write`, `StrReplace`, …). Proxy for “context loaded before making changes.” |
| **Duplicate read chars** | Tool-result chars from `read_file` / `Read` on a path already read earlier in the same session. |
| **Re-read count** | Per-path read count minus one, summed over paths. |

Compaction is only flagged heuristically (message text mentioning “compact” / “context window”); none appeared in the sampled cron runs.

### Sample

Ten **automations** runs on `FlexToolsMCP` (Dec 2026 – Jan 2027), one issue per session, branch `cursor/issue-<N>`. These are **short** sessions (170–315 messages), not multi-hour cp5 crew sessions from the original issue text.

## Results (n = 10)

| Stat | Startup tool chars | Duplicate read chars |
|------|-------------------:|---------------------:|
| min | 98,756 | 680 |
| median | 152,470 | 6,613 |
| max | 211,501 | 65,763 |
| sum | 1,430,620 | 166,579 |

Interpretation for this sample:

- **Startup dominates per session.** Median ~152k tool-result chars land before the first edit—mostly issue/PR queue scans, `MEMORIES.md`, ratchet greps, and handler reads.
- **Re-reads are material but smaller at this session length.** Median ~6.6k duplicate-read chars (~4% of startup). The worst cron run still had ~66k duplicate reads (~31% of its startup), usually from revisiting the same handler after grep hits.

## Comparison to cp5 premise

The issue’s cp5 note (51 same-file re-reads; 13 MB transcript) targets **long Claude Code crew sessions** on a single feature branch. That population was **not** in the cloud export (no `desktop` agents with code changes in this environment). Re-run the script on local `user-logs/` or exported crew transcripts when available:

```bash
python scripts/measure_agent_session_cost.py /path/to/transcript.json
```

## Provisional recommendation (agent; not policy)

Aligns with the issue’s expected outcome, pending Matthew’s ruling:

1. **Keep one bounded work item per session** (cron / phase crews)—startup cost is real and mostly fixed per pick.
2. **Invest in lowering startup**, not longer sessions: slimmer automation memories, AS-BUILT entry points over archived specs, handoffs below.
3. **Treat long-session compaction re-reads as a separate measurement** once desktop/crew transcripts are exported.

## Handoff block for `tasks.md` (optional)

See `.specify/templates/tasks-template.md` — copy the **Session handoff** section when closing a phase so the next session does not re-explore.