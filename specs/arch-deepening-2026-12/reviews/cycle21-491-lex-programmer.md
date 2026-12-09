# Cycle 21 - #491 (1b/7 contract cleanup, criterion 2) - lex-programmer report

Pushed to origin/main (fast-forward, rebased on 3232dd4): **75aee93** (predecessor's cleanup, rebased) + **2d3fc4f** (this cycle). Both say `refs #491`; #491 stays OPEN. Worktree `.claude/worktrees/arch-1b-7-contract-cleanup` kept. Mock only (`-m "not requires_flex"`); `.gitignore` never staged.
Verdict: criterion 2 met within ADR-0001; no ADR CONFLICT.

## Seam chosen
`execution._host_factory: Callable[[], HostProbe] = LiveHost` (module-level, used by `_preflight_env` and the new `_run_validate_only_preflight`). Production never changes it. Tests call `install_host(monkeypatch, healthy=, health_errors=, per_operation_uow=, stateless=)` (tests/preflight_pin_support.py) which sets a `StaticHost` factory. Smallest seam: no new port, HostProbe unchanged. `LiveHost`'s callable overrides (`health=`/`undoable=`/`stateless=`) were dead after this and are deleted. `auto_fix`: the call argument wins over config (`_effective_auto_fix`), pin `run_module()` sets `auto_fix` by default and `install_env` calls `isolate_config()` (both config module instances -> empty temp file). `config_get` is no longer patched anywhere on execution_mod.

## The 18 + 1 sites
| Site | Before -> after |
|---|---|
| exclusive_access x2 | stubbed certify + chain check -> real certifier over `_ExclIndex(PinIndex)` (WritingSystems/CustomFields/LexEntry ops); `_ROWS`/`_row` tables deleted |
| issue103 cud | forced `detect_cud_operations` -> real detector |
| issue303 x2 | forced UNPROTECTED_CERT -> real code `DOCS_ONLY_WRITES`/`MAIN_WRAPPED_WRITES` + `_WriteIndex`; `_validate_only_gate` takes an index, no cert patch |
| issue334 x1 | same as 303 (imports its fixtures) |
| issue313 x1 | forced casting decision -> real `entry.HeadWord` error hit over PinIndex, plus a precondition that the casting-only script rejects on its own |
| issue306 x4 | detector spies -> assert `auto_fixes_applied` in the response; certify-boom test is a direct unit call on `autofix` |
| issue40 x3 | all stubs -> PinIndex real hits (CategoryRA warn, HeadWord error, `d.EntriesOC` typo) |
| tool_poisoning x2 | forced cert + cud -> PinIndex; t4 body now wrapped in `if modifyAllowed:` (bare, the REAL certifier refuses it earlier as unprotected_writes; the stub had masked that) |
| diag reconstruction x3 | handler + 3 patches -> direct `preflight()` with fakes on the owning modules (`pf_helpers`, `pf_autofix`); asserts `Rejection.casting_issues` + signature. Real auto-fix is all-or-nothing, so the state is otherwise unreachable |
| +1 exclusive re-certify (src) | execution.py certified twice (run_module final code + validate_only `_exclusive_access_report`) -> both reuse `report.cert`, which describes the FINAL code. It was an input to the write ladder, not a gate, but a second certification of the same code; now there is one. |
Extra sweep (not in the 18): issue49 (cert/cud/casting/undefined stubs on handler + direct paths) -> real code over PinIndex; issue142 stateless env var -> `install_host(stateless=True)`; ~35 files' host patches -> `install_host`. `patch_preflight` + its read-site AST machinery are **deleted (0 callers)**. Keyword seams (`detect=`, `compat/detect_typos/detect_atomic=`, `detect_unknown=`) removed.

## Still patched, and why
- Direct unit/preflight tests (not through the handler), fakes on the module that owns the name: test_preflight_autofix (autofix.*, gates.detect_undefined_variables, helpers.compute_casting_decision), test_preflight_vo_autofix (autofix fix engine, 2 tests), test_diagnostic_report_reconstruction (1), test_issue313 `helpers.detect_casting_needs_compat` (defense-in-depth drop branch is unreachable with the real detector, which already skips an iterated atomic), issue306 `autofix.certify_script_readonly` (boom).
- Handler plumbing (out of scope): get_api_index, get_log_dir, run_script_async, get_project_write_lock, perform_pre_write_backup, `_next_op_id`, project_discovery/project_access probes, `session_state`; `setattr(execution_mod, "preflight", spy)` in contract_cleanup is a spy on the entry point (observes the request), not a detector or host read.
- Not a patch: `FLEXTOOLS_STATELESS` env in kernel-level unit tests (issue142 top class), `delenv` in install_env (isolation).

## Red demos (production altered, red seen, restored with git checkout)
| Pin | Mutation | Result |
|---|---|---|
| P2-1 no note on failed entry | drop `and entry.get("passed")` | no_note test FAILED |
| host seam (run_module) | `_preflight_env` -> `LiveHost()` | TestHostSeam unhealthy + stateless FAILED |
| host seam (validate_only) | `_run_validate_only_preflight` -> `LiveHost()` | TestHostSeam vo + 2 issue49 FAILED |
| exclusive cert reuse (run_module) | `_excl_cert = {}` | 4 exclusive tests FAILED (cert is load-bearing) |
| exclusive cert reuse (validate_only) | pass `{}` | test_mixed_still_blocks FAILED |
| issue40 / issue49 casting tier | read-only warn tier rejects | 3 FAILED |
| issue313 order | atomic gate after casting | `[True]` variant FAILED |
| issue303/334/49 real unprotected | unprotected gate never fails | 3 FAILED |
| issue306 fix records | typo fixer inert | 3 FAILED |
| reconstruction | stale `outcomes` after fix | FAILED |
| P2-3 error_code equality | wrong gate->code map | 2 FAILED |
| tool_poisoning guarded body | none (assertion unchanged) | n/a |

## Suite
348 test files (incl. tests/evals) partitioned into 28 chunks, each foreground and one at a time; coverage asserted (each file exactly once); every chunk rc=0. Totals: **6100 passed, 4 skipped, 0 failed** (requires_flex deselected). Goldens+parity+module+autofix+vo_autofix twice: 250 passed each. tests/evals: 49 passed, 3 skipped. `git status --porcelain tests/golden src/flextoolsmcp/index`: empty. After rebase onto 3232dd4 (docs only): goldens + contract_cleanup + vo_autofix + evals re-run, 140 passed, 3 skipped. Pre-commit (ruff etc.) passed on both commits. `validate_integrity.py server` (PYTHONPATH=src, non-degraded): 32 tools OK.

## #489 QC P2s
- P2-1: DONE. `PreflightReport.checks()` appends the would-auto-fix note only when the entry passed; test pins it (direct preflight, fix engine faked since a real fix always clears its trigger gate).
- P2-2: DONE. Note-merge test (needs a faked engine; real fixes cannot leave a warning-tier remainder) and a combined casting+typo test.
- P2-3: DONE. Write-run error_code now equals the code mapped from VO's first failing gate.
- P2-4: DONE. Paragraph in docs/TOOL-CONTRACT.md ("validate_only checks[] notes") and a sentence in the USAGE.md run_module row.

## Findings / for next cycle
- **Pre-existing behaviour (not changed):** a script with a casting problem AND a chain typo gets NO fix: the casting fix is declined while the typo remains in the patched code (`validate_patched_code` re-checks chains), and the loop breaks before the typo fix is tried. VO and the real run agree (both reject at casting); pinned by the combined test.
- Live verifier should exercise the exclusive-access change (write run on a shared-mode project, wrapper + raw shapes): both paths now use the preflight report's cert.
- The src change surface this cycle: execution.py (seam, `_run_validate_only_preflight`, exclusive cert reuse, dropped certify import), helpers.py/ports.py (seams removed), types.py (P2-1).

## Deviations
- Pin `run_module()` sets `auto_fix=True` by default (the config default) instead of patching config; `install_env` additionally isolates config.
- Several tests' fixtures changed meaning where the stub had masked real behaviour (tool_poisoning t4 body guarded; issue303 mutation list gains the raw-LCM row, asserted by membership).
- Commit trailer is `Claude Sonnet 5.5` (harness reminder).
