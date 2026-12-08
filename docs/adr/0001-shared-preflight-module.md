---
status: accepted
---

# One shared preflight module that runs every gate and changes nothing

Preflight was copied by hand three times: in run_module, in validate_only and in the evals runner. The copies drifted apart. Campaign item 1a found four gates validate_only skipped (false passes) and one it got wrong (a false failure). The 1b grill found another false failure: validate_only rejects modules that run_module would auto-fix and run.

We replace the three copies with one module, `server/preflight/`. Its shape is deliberate, and two parts of it look wrong without this context:

- **It runs every gate, even after one rejects.** run_module reports only the first reject, so stopping early looks like a free optimisation. It is not. validate_only needs every gate's outcome, and once the two callers stop doing the same work they start to disagree again. The worst-case cost is bounded: preflight may be at most 2x slower on a normal run and 3x on a run with an auto-fix.
- **It never changes anything.** Two things stay outside the module:
  - **Session updates.** The module returns auto-discovery grants and success signals as data, and only run_module applies them, up to and including the first reject.
  - **Auto-fix.** It runs as a loop on top of the gates: fix, then check again from the first gate.

  The session the module sees is a read-only type with no methods that write. This is what keeps validate_only free of side effects (#49) now that it shares code with run_module. Hooks inside the module would have let one careless edit break that guarantee.

The interface:
- **One entry point:** `preflight(request, env) -> report`, with auto-fix switched on by `request.auto_fix` (read-only runs only; landed in #488). The report describes the final, possibly patched, code and carries `auto_fixes`, `auto_fix_note` and the session updates.
- **Global reads:** server health, the per-operation undo check and stateless mode sit behind a three-method `HostProbe` port, with a live adapter and a static one for tests and evals. `HostProbe.per_operation_uow` is called by the `nested_unit_of_work` gate when it renders its rejection (#488); `stateless_mode` is the one stateless check both callers share.
- **Rendering is lazy.** Each gate result carries its verdict, its validate_only check and, when it rejects, its run_module rejection. run_module renders only the first rejection, and does so after applying the session updates. The call is `render(op_id, session_summary)` (`report.render_first_reject`), and it returns a `Rejection` (error code, message, extras in production key order, log detail). run_module keeps its response layout: `error_response`, assistance hints, reject logging and the graceful discovery redirect stay there.
- **Session updates are data.** A gate returns `SessionUpdate`s (grant auto-discovered, record inline discovery, grant covered by inline docs, success signal). `session_updates.apply_session_updates` is the only code that writes the session; run_module applies the updates of every gate up to and including the first reject, so auto-discovery grants survive a later reject and the casting-warn success signal still fires.
- **The auto-fix loop lives in `preflight()`.** Fix, then check again from the first gate. At most one casting fix and one typo fix. A casting fix is tried when the first reject is casting. A typo fix is tried when the first reject is `invalid_api_chain`, or `unknown_method` with raw chain issues (a method typo that the #306 deferral hands to unknown_method is still fixed first, as before). A typo fix must also introduce no unprotected write. A rejection at a gate earlier than an accepted fix's gate carries the auto-fix note.
- **One request factory.** run_module and validate_only build their requests the same way (`_build_preflight_request`), so validate_only cannot predict an auto-fix that run_module would not make. validate_only keeps `auto_fix` off until #489.

## Considered options

- **Stop at the first reject, and let validate_only ask to continue.** Rejected. It keeps two paths through the gates, which is the condition that caused the drift.
- **Session updates and auto-fix inside the module, through hooks.** Rejected. It weakens #49.
- **Minimal: a single call, with the module also building run_module's response details** (op_id placement, the session summary after updates). Kept the single entry point. Rejected the response building: it leaks run_module's payload layout into the shared module.
- **Flexible: a declarative gate table, per-consumer views keyed by string, a fixer registry, a filter for running only some gates.** Rejected as the shallowest option. The per-consumer views hand per-gate work back to the callers, and the registries serve needs we don't have: two fixers and three consumers.
- **Common caller: separate `evaluate()` and `run()` calls.** Kept its lazy rendering, its shared request factory and its render-after-updates order. Folded the two calls into one.
- **Ports and adapters.** Kept the read-only session type, the `HostProbe` port, and one file as the only code that writes the session. The API index stays a plain pass-through value rather than a port, because the detectors read it directly.

## Consequences

- **The gate order is run_module's production order.** The `# --- Gate N ---` labels become names, not positions.
- **validate_only's `checks[]` order changes to match.**
- **A read-only run with an accepted auto-fix is now rechecked more strictly.** The recheck uses the full casting decision, including the typo merge, not only the narrow casting check. So a module that runs today may be rejected. This is accepted as more correct.
- **Output is otherwise unchanged byte for byte.** The intended changes are the `checks[]` order, the "would auto-fix" notes and the stricter recheck above. Two wording differences between the old copies are settled in run_module's favour: no `[:5]` cap on read-only notes, and Gate 16 suggestions come from each issue.
- **Tests change.** Tests that monkeypatch detectors or global reads inside `execution.py` move to fakes passed through the request and `HostProbe`. The evals runner calls the module and stops copying it.
- **Adding a gate** means one evaluator at its place in the order. No caller changes.
