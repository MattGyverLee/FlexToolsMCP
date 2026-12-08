# Static QC of #487 preflight module
The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

**QC REPORT, #487 (commit 747ad35). Static review only; no tests were run.**

**Score: 88/100. Verdict: PASS.** There are no P0 or P1 findings, and the Pattern-Audit and Live-LCM gates are not applicable (see the last two lines).

**P2 findings**
1. `handlers/execution.py:2361-2364` and `preflight/ports.py:139-143`. `LiveHost` is given late-bound `health` and `undoable` lambdas but no `stateless=`. validate_only therefore calls `kernel.is_stateless_client_mode()` directly. run_module uses `execution.is_stateless_client_mode` and `should_skip_discovery_gates` (lines ~4289 and ~4295). A test that patches `execution_mod.is_stateless_client_mode` would steer run_module but not validate_only. Fix: add `stateless=lambda: is_stateless_client_mode()` to the `LiveHost(...)` call.
2. `gates.py:302-314` versus `execution.py:4748-4768`. The read-only hvo and addcustomfield notes keep validate_only's old head text and join the findings with "; " into one string. run_module emits a longer `[hvo stability]` paragraph and one `  line N: detail` entry per finding. The five-finding cap is correctly gone, and the getall wording matches run_module exactly (`gates.py:476-478` versus `execution.py:4741`). The criterion says run_module's wording wins, so either use its text or record the divergence in the ADR.
3. `ports.py:41-48`. `ReadOnlySession.__slots__` still lets `view._session` return the raw `SessionState`. The docstring claims no other attribute is reachable, which is false. This is private by convention only. Soften the docstring.
4. `test_preflight_module.py:364-392`. The "changes nothing" test runs only with `write_enabled=False`, so write-path gates are never snapshotted. It also has no check for module-level caches. The `StrictSession` `AssertionError` could be swallowed by a broad `except Exception` inside a detector. Fix: parametrize it over write mode, and add a `report.passed`-style assertion that the session was never read when it should not be.
5. `test_preflight_module.py:118-125`. `verdict()` treats any `note` or `advisory` as "warn", so the warn cases are loosely pinned. Lines 420-425 test the test double itself, which is tautological but harmless. The `# type: ignore[misc]` at line 423 is fine because `__setattr__` raises first; the trailing parenthetical is non-standard and could be a plain comment.
6. `docs/adr/0001...md:19-21`. The ADR describes `request.auto_fix` and `render(op_id, session_summary)` without marking them as phased to #488. `HostProbe.per_operation_uow` is unused by any gate. None of the three is in #487's acceptance criteria, so it is not a #487 finding, but the ADR should note the phasing.

**Judged items**
1. run_module is unchanged. The execution.py wrappers `_detect_casting_needs_compat`, `_compute_casting_decision` and `_defer_chain...` (`:2286-2321`, `:3086-3094`) pass execution's own detector names at call time, so `mock.patch` on those names still works. The aliases at `:215-222` are the helpers' pure functions with no detector dependency. I found no import-time aliasing hazard.
2. The write/read severity rule is written once, in `_rejects_on_write_only` and `_casting_rejects` (`gates.py:74-87`). All gates that need it call one of the two. The nested_uow and undiscovered gates branch on `write_enabled` directly, but those are different semantics and not a restated copy.
3. `SessionView` and `ReadOnlySession` expose no write path, apart from the `_session` caveat in P2-3. The index-mutation snapshot covers four attributes; see P2-4 for the gaps.
4. Lazy rendering is safe. Closures capture immutable `check` dicts and `ctx`, and `cud_info` and `cert` are set before any render. After a syntax failure `ctx.tree` is None, so `writeability()` returns a constant (`gates.py:513-518`). The exclusive-access report returns `required: False` when the tree is None (`execution.py:2479`). One small risk: `check()` returns the cached dict itself, so a caller that mutates it alters the cache.
6. The kernel `stateless=None` default reads the environment, so existing callers behave as before.
7. Every gate has both read-only and write cases except the always-pass shapes. See P2-5 for assertion strength.
8. `preflight/` and `execution.py:205` use relative `..` imports with no `server.` fallback. This matches the other relative imports at `execution.py:58` and `:225`, but differs from the try/except fallback blocks used for `kernel` and `validators`. This is low risk. `gates.py:20-45` imports `..kernel` and `..validators` directly; confirm the dual-path loader maps these to the same module objects.

**Acceptance criteria**
- (a) OK. validate_only output is unchanged apart from check order, and the order-pinning test is updated (`test_preflight_parity.py:499`).
- (b) The parity and caller tests (issues 49, 142, 279, 303, 306 x2, 313) were not run. Their updated files are in the commit.
- (c) OK. Fakes are used, and gate order and the syntax early stop are covered (`test_preflight_module.py:289-350`).
- (d) Partial. The test exists but has the gaps in P2-4.
- (e) OK. Gate names are kept and `GATE_ORDER` pins them.
- P2 (1) is done: multi-gate parity tests pin `passed` through `_passed_by_gate` and `_passed_with` (`test_preflight_parity.py:405-491`).
- P2 (2) is done: goldens import from `preflight_pin_support` (`test_preflight_goldens.py:40`).

Pattern audit: N/A (refactor, not a bugfix). Live evidence: N/A (static review requested; live verification is run separately).
