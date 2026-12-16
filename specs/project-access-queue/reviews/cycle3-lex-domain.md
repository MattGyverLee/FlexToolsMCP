# Cycle 3: lex-domain on filing and results with detached workers

Saved by the main session from lex-domain's returned text (condensed). Source only.

**Summary.** Accept with changes on all five; point 3 rests on inference. The one real
gap is the engine gate: the filing worker never re-checks the active parser.

**1. Filing during a batch: ACCEPT WITH CHANGES.**
- Row 12 (handlers/parse/filing.py:708-711) can be answered by the busy snapshot worker
  (runner.py:461-471). Its answer becomes the filing worker's `gate_reference` (778;
  worker_filing.py:471), and `_check_gate` (535-545) evaluates a FRESH grammar load
  against it at the first parse and after every reload. The fresh load must be no worse
  than the snapshot, which was no worse than the baseline (gate.py:243-274). A stale
  reference only causes extra refusals.
- Deletions and overwrites hold: classify.py:179-182 recomputes them from live facts and
  skips words outside the confirmed projection.
- GAP: `_resolve_hc_agent` (worker_filing.py:474-500) resolves the agent by GUID and never
  checks `active_engine()`. The engine gate (row 4) is answered by the same stale worker,
  so a parser switch made after the batch opened passes both.
- Smallest fix: there, raise `FilingRefusal` `parser_engine_mismatch` when
  `self.active_engine()` is not HC (`preflight_reads.agent_facts` builds that detail).
  Fallback: refuse at row 11 while `runner.read_worker_busy(project_name)`.

**2. Parser switched mid-batch: ACCEPT WITH CHANGE.** `_observe_engine`
(worker_loop.py:753-773) reads the snapshot, so it cannot fire for a detached worker. The
general warning does fire, but never mentions the parser. Mark the engine check as dead
for detached workers, and make the filing fix in 1.

**3. Writing system or custom field while a reader is attached: ACCEPT WITH CHANGES
(inference; peer-guard path not read).** The gate covers only `open_shared` and `unknown`
(exclusive_access.py:564); now the verdict is `free` and the writer becomes Master, which
does persist both. Remaining worry: the reader pins the log, schema changes are not in it
(exclusive_access.py:9-11), and FLEx might open against a log it cannot replay. Fix:
refuse exclusive-only scripts while our worker is busy, or test the real case first.

**4. Warning text: ACCEPT WITH CHANGES.** It gives no next step, and can fire falsely on
commits not yet flushed at open, so "may have changed". Suggested:

> Something may have changed in this project (for example an edit in FieldWorks) after
> this run opened it. This run keeps using the project as it was at that moment, so a rule
> or entry you fixed since then is not reflected here, and a word may still fail for that
> reason. To test your change, finish or cancel this run and start a new one.

**5. Commit log: ACCEPT WITH CHANGES (estimates, not measured).** 10% is about 41 MB.
Filing 5,000 words: 10-30 MB, borderline. An import of 30,000 entries: over 80 MB. A bulk
edit of 30,000 objects: 20-60 MB or more. These are realistic. The 50% guard at word
boundaries is right. Move T027 into CP1b only if T082 measures filing above 10%. Do not
claim imports are safe.

## Main session notes
- Point 5's text said the log is pinned "until it detaches or ends". It is the other way
  round: detaching is what starts the pinning (cycle 2 domain, g). The verdict is unaffected.
- The gap in 1 and the case in 3 are newly reachable BECAUSE of the #500 fix (both were
  refused while the worker held the project). So they bear on whether 420fa8b and 7935ddd
  can go to main alone. The user is to be told if the fix grows.
