# Cycle 18 - #490 (1b/6) evals runner calls shared preflight

- Commit: 0177167 on main (pushed, worktree and branch removed). closes #490.
- Files changed (tests/evals only; nothing under src/):
  - tests/evals/preflight_runner.py (-277/+62 net): hand-copied gate chain deleted; builds PreflightRequest and calls preflight() with the fake API index, a fake session satisfying SessionView (adds get_discovered_apis, was_auto_discovered, auto_discovered_apis; corpus may set session.auto_discovered_apis), and StaticHost(healthy=not force_server_unhealthy). Auto-fix off. First failing outcome in production order becomes the result; gate names map to error codes (syntax->syntax_error, server_state->server_state_error, casting->casting_issues_detected, others identical). Advisories derived from passing outcomes (module_scaffold, casting_warning, getall_unsafe_idiom). project_name_required stays in the runner as a handler precondition (not a preflight gate). Docstring TODO(#49) resolved.
  - tests/evals/test_corpus.py: docstring TODO(#49) updated only.
- Corpus expectation changes: none. Every entry keeps its outcome/error_code under the shared module, so no YAML was edited. The four new gates (reflection_bypass, nested_unit_of_work, hvo, addcustomfield) and real read-only auto-discovery are now active but no existing entry trips them. No new corpus entries were added for them (possible follow-up).
- Tests: tests/evals 45 passed, 3 skipped (pre-existing skips); test_preflight_goldens + parity + module: 197 passed. git diff --stat vs origin/main: only the two tests/evals files.
- Rebase onto #488: not needed; origin/main was still 4b86264 at fetch/rebase time just before push.
- src need: none hit.
- Note: the primary checkout still has uncommitted .gitignore (not touched); no rebase/merge in progress.
