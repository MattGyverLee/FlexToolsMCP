# T006c lane C scoping (as of cdf1c83) -- candidates #5, #6

Delta c1c751f..9b0ecd2 over these paths = import-chain / sys.path / mcp-2.x fixes only (#423 #464 #440 #411 #409 #373). No structural change.

## #5 parse-worker-seam -- SCOPE CHANGED (still real, one premise wrong)
- The `_dispatch` override is NOT in runner.py. It is `FilingWorkerClient._dispatch @ src/flextoolsmcp/server/filing/client.py:41` (overrides `ParseWorkerClient._dispatch @ parse/worker_client.py:508`; call at :495). runner.py:1222 only mentions `_dispatch` in a comment.
- No Protocol exists for worker clients (only `WordSurface(Protocol) @ filing/classify.py:66`, unrelated).
- Clients: `ParseWorkerClient @ parse/worker_client.py:155` (pid @213, worker_pid @217, `_worker_pid` @204/286); `FilingWorkerClient @ filing/client.py:38`; `SandboxClient @ sandbox/client.py:241` (pid @308, worker_pid @312, delegates to inner `_worker`; it is NOT a ParseWorkerClient subclass); fakes `FakeReadWorker @ tests/filing_fakes.py:96`, `FakeFilingWorker @ :189`, `FakePool @ :261` -- fakes have NO pid/worker_pid, which is why the getattr fallbacks exist.
- pid fallbacks: `read_worker_pid @ parse/runner.py:393` (getattr worker_pid then pid, :398-400); `own_worker_role_for_pid @ runner.py:432` (same, :443-445); handler-side getattr duck-typing `handlers/parse/filing.py:209-215` (holder pid, `own_worker_role_for_pid`, `read_worker_pid` via getattr); `parse/own_worker.py:91`.
- `start_run @ parse/runner.py:606`: 18 keyword-only kwargs (project_name, wordforms, level, restricted_to, priority, grace_window, scope_fingerprint, engine_at_submission, vernacular_ws, project_state, worker_role, filing, filing_setup, observer, record_guard, spine, sandbox, sandbox_launch). Brief said ~20: close enough. Modes visible: single-word, batch (scope_fingerprint+engine_at_submission), measurement (worker_role), filing (filing/filing_setup/observer/record_guard), sandbox (sandbox/sandbox_launch).
- try_word runner.pool use: `runner.pool.peek(project_name) @ handlers/parse/try_word.py:513` inside `_propose_decomposition @ :486`, then `worker.resolve_morphs`. Other `runner.pool` users in handlers (outside brief, same seam): `handlers/parse/common.py:285` (`pool.get`), `handlers/parse/runs.py:520` (`pool.workers_for`).
- runner.py is 1,382 lines (confirmed).

## #6 filing-orchestration -- STILL REAL
- `_handle_filing_request @ handlers/parse/filing.py:463-838` = 376 lines; file is 880 lines (confirmed). Helpers above it: `_evaluate_filing_gate @ :255`, `_preview_plan @ :361`, `_confirmation_required @ :392`, `_take_filing_backup @ :841`. Inline `SHARED_ROLE` release at :662/:744 and `FILING_ROLE` import at :762.
- `_SandboxPlan @ handlers/parse/sandbox_checks.py:149` (dataclass "what the check-order steps learn"); consumers in `handlers/parse/sandbox.py` (:59, :89-129). sandbox_checks.py 742 lines, sandbox.py 769.
- `raising=False` count in tests/test_sandbox_handler.py = 15 (matches brief; e.g. :197, :201, :673 monkeypatch `parse_handler.sandbox_checks`/module attrs that don't exist at patch time).
- Role registration: `register_role(FILING_ROLE, ..., FilingWorkerClient) @ filing/client.py:71` runs at import; registry `_ROLE_CLIENTS @ parse/worker_client.py:94`, `register_role @ :95`. The only production import of `filing.client` seen is the lazy one at handlers/parse/filing.py:762 (inside the handler) -- so registration depends on that import having run before a FILING_ROLE pool.get. This confirms the import-order dependence.

## Revised lane-C file leases
Lease (write):
- src/flextoolsmcp/server/parse/worker_client.py, parse/runner.py, parse/own_worker.py
- src/flextoolsmcp/server/filing/client.py (ADDED: owns the _dispatch override and role registration), filing/__init__.py (new entry point)
- src/flextoolsmcp/server/sandbox/client.py (pid accessors / Protocol conformance only)
- src/flextoolsmcp/server/handlers/parse/filing.py, sandbox_checks.py, sandbox.py, try_word.py
- ADDED: handlers/parse/common.py and runs.py (runner.pool users) if the pool seam is closed in scope
- tests/filing_fakes.py, tests/test_sandbox_handler.py
Read-only: filing/observer.py, filing/classify.py, handlers/parse/__init__.py (re-exports from .filing; watch for breakage).
Lane-conflict note: any other lane touching parse/runner.py or handlers/parse/* must serialize behind C. All of this is write-path: full crew + live-LCM gate (FLEXLIBS_REQUIRE_LIVE=1) applies.
