# Original-author review of 1b refactor
The main session wrote this file from lex-author's returned body, because lex-author has no Write tool.

# Original Author Review: item 1b (preflight-module), WT at 2d3fc4f

**Score: 8.5/10. Status: APPROVED with P2 concerns. No P1 found.**

I read the ADR, all of `preflight/` except most of `gates.py` and `helpers.py`, the `execution.py` seams, the evals runner and `preflight_pin_support.py`. I read `gates.py` lines 1-180 and 1055-1116 and only grepped the signatures of the rest. I did not read the three programmer reports or run any tests.

## Strengths
- **The three original guarantees survive.**
  - Gate order is one tuple, `GATES` (`gates.py:1079`), and it is run_module's production order.
  - The only early stop is a syntax failure (`__init__.py:66`), so every other gate always runs.
  - The auto-fix loop re-runs from gate 1 via `_evaluate` (`__init__.py:172`), and the comment there says never to short-circuit it. That is the write-gate guard I cared about. Auto-fix stays limited to read-only runs (`__init__.py:149`) and to one casting fix plus one typo fix (the `done` set).
- **It matches ADR-0001 closely.**
  - It has one entry point, lazy rendering, session updates returned as data, and `apply_session_updates` as the only session writer.
  - Ports are limited to the read-only `SessionView` and the three-method `HostProbe`. The API index stays a plain value.
  - There is no gate table with per-consumer views, no fixer registry and no gate filter. That is the restraint the ADR asked for.
- **The test seam is honest.** Production code is unchanged and tests inject a `StaticHost`.

## Concerns

**P2-1: Gate knowledge is still copied in the callers, keyed by gate name strings.**
- `execution.py:3249-3263` hard-codes `"reflection_bypass"`, `"casting"` and `"api_discovery_required"` for telemetry and log notes.
- `_log_discovery_gate_notes` (`execution.py:2215-2272`) restates the discovery skip rules that `_discovery_skipped` in `gates.py:780` already holds.
- `preflight_runner.py:264-273` maps gate names to advisories, for example `outcome.gate == "casting" and "issues" in check`.
- The evals runner's old gate-to-error-code map is gone, which is the right fix. A newcomer adding a gate still has to touch the runner and the handler if the gate has side effects. Moving the log lines and advisory tags onto the outcome, for example `GateOutcome.data["log_lines"]` and `data["advisory"]`, would make "add a gate in one place" true.

**P2-2: There are two env builders.**
- `_preflight_env` (`execution.py:2205`) and `_run_validate_only_preflight` (`execution.py:2306`) both build a `PreflightEnv` and read `_host_factory()`. Collapse them into one.

**P2-3: `types.py:164` types `fix_log` as `Tuple[str, ...]`, but it holds `(level, text)` pairs** (`__init__.py:89`). The handler then does `getattr(logger, _level)` on a string (`execution.py:3237`). Use a typed pair, and ideally an enum for the level.

**P2-4: `__init__.py` imports a private name from another module.**
- `_Ctx` is imported from `gates` (`__init__.py:34`), and `_try_casting_fix` / `_try_typo_fix` take it as an argument. Rename it to `GateContext`, or move the two fixers next to the loop with a narrower input.

**P2-5: The evals runner is not tracking production auto-fix.**
- It builds a request with `auto_fix=False` (`preflight_runner.py:246`), while run_module passes `auto_fix=True`.
- The docstring says auto-fix is not simulated, but the ADR makes the runner a consumer of production behaviour. It should say outright that read-only auto-fix cases are skipped by design.
- `PreflightResult(gate=code)` (line 261) puts the error code in the gate field. That is confusing even if the corpus expects it.

**P2-6: `_handle_validate_only` parses the code twice** (`execution.py:2457`; the gates parse again). The report already carries `code_tree`, so use `_pf_report.code_tree` for the exclusive-access report.

**P2-7: `ReadOnlySession` is not a sandbox.**
- The `_session` slot is reachable (`ports.py:51`). The docstring admits this and it is acceptable.
- Whether it stays acceptable depends on a test asserting that no gate calls `record_*`. I did not check that such a test exists.

## Test seam
- One module global plus `install_host` is the smallest honest seam.
- I would not use a constructor parameter, since the handler is a module-level function. A `_host_factory` global is fine for that shape.
- Two small weaknesses: `install_env` still monkeypatches many other globals (`pin_support:158-177`), and `run_module` swaps `get_api_index` by hand (`pin_support:230-235`).
- Putting the API index behind the same kind of factory would make the seam uniform. That is optional.

**Would I have done it this way?** Mostly yes. Approve. Do P2-1 and P2-2 before the next gate is added.
