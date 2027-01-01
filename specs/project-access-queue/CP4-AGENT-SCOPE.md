# CP4 filing turn -- agent scope closed (#514)

**Status:** Agent-deliverable work merged in PR #974 (`5f7fb6a`). Issue #514 tracked
the queue integration for the filing worker; mock/offline proof lives in
`tests/test_filing_queue.py` and `tests/test_filing_claims.py` (T034 refusal).

## Done (automated)

| Task | Evidence |
|------|----------|
| T030 Filing worker takes the turn | `FilingWorker` + `WorkerTurn(kind="filing")` in `worker_filing.py` |
| T031 Confirmed gate short turn + fresh reopen | `handlers/parse/filing.py` + `runner.py` `fresh=True` |
| T032 No-deadlock concurrent test | `tests/test_filing_queue.py` |
| T034 HermitCrab at each gate pass | `FilingBackend._check_gate`, claims refusal test |

## Not done (human / #515)

- **T033** Live filing on Target and a sandbox -- requires a person with FieldWorks;
  folded into #515 final live gate (T042) and the real-window check (T044).

## lex-lead triage (2027-01-01)

| Item | Assessment |
|------|------------|
| Severity | P2 -- cross-session filing could collide before #974; mitigated on main. |
| Root cause | Filing worker bypassed `project_queue` while parse/`run_module` did not. |
| Risk | Closing #514 does not claim T033/T042 live proof; #515 remains the human tail. |
| Follow-up | Matthew or delegate runs live filing smoke on Target + sandbox when convenient. |