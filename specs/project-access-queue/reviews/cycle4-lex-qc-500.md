# Cycle 4: lex-qc review of the #500 additions

Saved by the main session from lex-qc's returned text (condensed). Read only, nothing run.
Tree: C:\tmp\paq-500-main at 9b10ee5.

**Verdict: APPROVE FOR MAIN.** No P0, no proved P1. The guard commit is approved, but
may do nothing until the live test (T090) shows that it fires.

- **P1 suspected, guard only:** lcm_storer.py:142-147, 89-90. m_settings,
  SharedXMLBackendCommitLogSize and LogLength were never checked live. A wrong name gives
  None, so the guard silently does nothing, while the CHANGELOG (115-119) states the stop as
  fact. Wait for T090, or drop the commit (self-contained).
- **P2 proved:** an unreadable value is silent (100-104). Log once per worker, as
  _observe_project_change does. About 4 lines.
- **P2 proved:** 77 lines against a guide of 60. Still simple; keep it.
- **P2 proved:** tests/test_filing_claims.py:244-258 uses a fake worker and would not fail
  without preflight(). test_issue239_filing_holds_project.py:92-108 covers it.

Checks 1-6 pass: parser check runs before anything is bound and ends as refused_midrun with
the claim released; false is never stored or shown; older records load; warning text true in
all three cases; guard runs on every word, only when shared and detached, keeps results, no
retry; no project_queue reference; tests tied to their fixes.

Main session: handlers/execution.py is unchanged against origin/main (git diff).

Main session, source check of the three guard names (still needs T090):
m_settings is `protected readonly` on BackendProvider (BackendProvider.cs:42), so GetField
with NonPublic | Instance finds it on the derived type; SharedXMLBackendCommitLogSize is a
public property (LcmSettings.cs:55); LogLength is a public field (CommitLogMetadata.cs:45).
