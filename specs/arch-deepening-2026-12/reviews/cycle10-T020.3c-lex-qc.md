# Delta QC, 159e19b (tests/test_envelope_sweep.py)

The main session wrote this file from lex-qc's returned body, because lex-qc has no Write tool.

The review covered the current file with Read/Grep only. lex-qc did not run the tests or read the programmer's report or the tasks.md plan.

**Score: 91/100. Verdict: APPROVE.** No P0 or P1.

## Checks
1. **P1-a, redirect.** Sound, with the P2 caveats below.
   - `redirect_home_constants` (test_envelope_sweep.py:504) uses `getattr(mod, attr, None)`, which swallows only `AttributeError`.
     - A lazy module `__getattr__` that raises something else, or a module with an odd `__eq__`, could break it. That is unlikely: the attribute names are very specific, and a MagicMock module returns a MagicMock that compares unequal to a Path.
     - It only reads attributes, so it imports nothing as a side effect.
   - The `>=` assertion at :543 is weak on its own, because a stray same-named attribute in another module could satisfy it. `test_isolated_home_redirects_import_time_constants` (:566) closes the gap by checking `config`, `file_utils` and `backup` directly.
   - Derived constants: the only module-level derivation is `CONFIG_FILE = CONFIG_DIR / ...` (config.py:20), which is covered. `file_utils.py:68` reads `USER_DATA_DIR` inside a function, so the patch reaches it.
   - Every other `Path.home()` site is inside a function, which confirms the programmer's claim:
     - recipe_cli.py:79
     - update_check.py:81
     - workspace_check.py:199
     - offered_store.py:52
     - local_recipes.py:78, 134, 135
     - kernel.py:139
     - record.py:184
     - paths.py:133
     - diagnostic_health.py:581
   - server.py:32 sets a module-level `HF_HOME` default, but `hf` is pruned from the tripwire.
2. **P1-a, tripwire.**
   - Pruning `logs`, `old logs` and `hf` only at the root (:441-442) matches the real layout, and nested directories are still walked.
   - The lazy-snapshot docstring (:461-463) is accurate for a module-scoped fixture.
3. **P1-b.** `_assert_reemit` (:668-671) checks every extra at the top level and in `after["error"]`. The nested self-test (:785) would fail without the nested check: deleting a key from `broken["error"]` would then pass, so `pytest.raises` would fail.
4. **P1-c.** Every `assert_unchanged` caller passes a correct label (:194, 403/408, 467, 485).
5. **Cold-start test (:560).** Sound. `COLD_START_SAFE_TOOLS` is a frozenset in tool_definitions.py:109, imported by server.py:86.
6. **Docs.** The module docstring matches the code, no line numbers remain, and the run_module "ADAPTER CHECK" comment is clear.

## P2
- **:510-518. Only loaded modules are patched.** A dual-spelling module (`server.backup`) imported for the first time during a call would bind the real path. Consider a post-yield assertion, or importing both spellings with `importlib`.
- **:680-721. `next_step` is not checked in the nested `error` at site 1.** Site 1's `extra_expected` leaves out `next_step`, which the site adds. It is asserted at the top level only (:723).
- **:510-515. The walk is not hardened.** Catching `Exception` around `getattr` and `==` would protect it against unusual third-party modules.
