# Cycle 3 programmer report (T080, T087, T083)

Branch project-access-queue. Refs #499 / #500, nothing closed. Mock work only; no project opened.

## Commits
| Task | Commit | Main (on 144c844) |
|---|---|---|
| T080 detach | 420fa8b | e979fdd |
| T087 changed warning | 7935ddd | 06e5612 |
| T083 on-disk names | fe630b8 | not cherry-picked (queue file) |

None of 420fa8b/7935ddd touch a queue file, tests/conftest.py or execution.py.

## Files
- T080: parse/worker_real_backend.py (`detach_from_shared_project`, `open(detach=)`, `_close_project`, docstring), new parse/lcm_storer.py, tests/test_parse_worker_detach.py (17 tests, every branch), CHANGELOG.
- T087: parse/project_change.py (new), lcm_storer (commit-log read), worker_backend (default None), worker_loop, worker_main (protocol doc), worker_client (kind list), runner, record (RunMeta field), handlers/parse summary/try_word/runs/run_log, tests/test_parse_project_change.py (31), test_cp1_boundary.py, archived artifact.md, CHANGELOG.
- T083: project_queue.py (`on_disk_project_stem`, used for both names), handlers/parse/common.py, tests/test_project_queue.py (+5).

## Tests (shared .venv, PYTHONPATH = worktree src; pytest's own exit code)
- Whole mock suite after T083: PYTEST_EXIT=0. After T087 the full run had one failure (frozen meta.json contract), fixed in 7935ddd; the three affected files then exit 0. test_project_queue alone: 51 passed, exit 0.
- Main apply: worktree C:/tmp/paq-main-apply-5071 at origin/main 144c844, venv C:\tmp\paq-venv-4131 (pyflexicon 4.13.1 checked). 84 parse/filing/sandbox/worker/cp* test files: PYTEST_EXIT=0. git status there was clean (no index files rewritten). Worktree removed; nothing pushed from it.
- CHANGELOG conflict (only one): the #498 follow-up bullet (main) and my #500 bullet were both inserted after the #498 bullet; kept both, main's first.

## Opener table (spelling passed to OpenProject)
| Opener | Spelling | Status |
|---|---|---|
| read, measurement parse workers | `_resolve_project` -> folder name | fixed: now .fwdata stem (common.py) |
| filing worker (FilingBackend.open) | same resolved name | fixed, same place |
| sandbox-parse handlers | own `_sandbox_resolve_project`; no project open | not checked further |
| run_module runner (execution.py) | `resolve_or_explain` -> folder name, or caller's string if discovery is empty | GAP, report only |
| scan runner (execution.py) | same | GAP, report only |
| grammar_health handler | resolve_or_explain | not a queue opener; same gap if it opens |
Gap in execution.py: folder name is used, not the .fwdata stem; they differ only if the file's case differs from its folder. Fix there: call `project_queue.on_disk_project_stem(resolved)` once after resolve_or_explain.

## Departures and caveats
1. test_cp1_boundary.py edited (not forbidden, but a pinned guard): it bans every `.Invoke` tree-wide, and the commit-log read needs one `MethodInfo.Invoke` of LCM's private GetMetadata. Added a one-line exemption (same line as `GetMethod("GetMetadata"`), with a pin class. Needs your OK.
2. Frozen archived contract specs/_archive/parser-check-cp3/contracts/artifact.md got one added sentence: a test pins RunMeta fields to it.
3. Own-peer Generation (`Peers[peerID].Generation`) is read by reflection but was never run against real LCM (the probe read only Count). Any failure gives "unknown", so the worst case is a missing warning. T082 must confirm it live.
4. "Unknown" is logged once per run, not shown to the caller; absence of the warning says nothing either way.
5. Limits: if detach is skipped or fell back (unsaved, unknown backend, unlock failed), our timer keeps running, so the generations stay equal and no warning appears. Log commits not yet flushed at open read as "changed" (own Generation starts at FileGeneration).
6. Not covered: the bounded measurement response (`bound_seconds`) carries no warning; the sandbox path never sets the flag.
7. Contract: no response_models.py or TOOL-CONTRACT.md change needed (`warnings` already exists; success models ignore extras). A one-line TOOL-CONTRACT mention of `project_changed_since_open` is optional.
8. StopSaveTimer failure: logged, not detached, no reopen (the brief covers only unlock failure).

cycle3-user-decision-500.md is untouched and included as it was.
