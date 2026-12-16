# Cycle 3: lex-qc re-review of project_queue.py (T086)

Saved by the main session from lex-qc's returned text (condensed). Read only, nothing run.
Proved from the code unless marked "suspect".

**Verdict: APPROVE AFTER FIXES.** No P0 or P1. Nothing clears a mutex when it should not
in any case traced.

## Cycle 2 findings
Fixed: P1.1 (413-426, 733, 737), P1.2 (662-668, 763-773), P2.4 (187-205), P2.5 (692-693,
774-781), P2.6 (697-701), P2.8 (887-888), P2.9 (388, 495, 508).
- P1.3 PARTLY: see P2-c.
- P2.7 fixed in `inherit_for_spawn` (526-550), but the old `inheritable_handle`,
  `spawn_kwargs`, `end_inheritance` (552-583) still leave a process-wide window.

## New findings
- **P2-a** 1326-1330: after the clear call, `STATE_ERROR` from the second check matches no
  branch; the wait succeeds with no warning. Fix: `_warn(pname, ...)`. Test: allow_clear=True
  returns "error"; expect a warning.
- **P2-b** 1102, 1108, 1118, 1121: if the listing fails or nothing matches, the caller's
  spelling is used. A wrong-case mutex name is then "missing", so a BUSY mutex is silently
  missed. Clearing stays safe. Fix: warn. Test: os.listdir raises; expect the warning.
  `test_on_disk_stem_falls_back_to_the_callers_string` asserts the silent fallback.
- **P2-c** 391-410: `_write_holder_atomic`'s result is ignored; if a reader holds
  holder.json over about 1.4 s, the old record stays readable as the new holder. Fix: check
  it, and drop holders whose token is neither live nor a placeholder. Test: hold the file 2 s
  across an acquire.
- **P2-d** (suspect) 861-888: loop closes after call_soon_threadsafe succeeded but before
  the callback runs: released only by `__del__`.
- **P2-e** 154-166: `project_key` swallows a discovery failure and hashes the name instead
  of the path, so two processes can get different queues and no exclusion, silently. Fix:
  warn. Test: get_project_fwdata_path raises; expect a warning.
- **P2-f** (minor) 774-781: `ahead_at_start` is wrong after a ticket is recreated.
- **P2-g** (minor) 852-859: a lambda or partial returning a coroutine is never awaited.
- **P2-h** (suspect) 1316-1326: a process can attach between decision and clear. Only a lost
  abandoned notice. Document; no fix.

## Checks
Turn closed on every exit path (683-807). A cancelled task or closed loop cannot leak a turn
except P2-d. No clear without all three conditions; failed checks block. Handles do not leak
to other children while the lock is held. Spelling: parse and filing covered; the run_module
and scan runners in execution.py are not.

## Tests that pass on broken code
- `test_p1_3_timeout_names_no_holder_unless_busy_was_sustained` (683): no record is written.
- `test_p2_7_window_hazard_is_what_the_context_closes` (789): asserts the hazard exists.
- `test_p2_5` (713): does not check that no tickets remain.
- `test_p2_8` (824): ends with `assert task is not None`.
- Missing: failed second mutex check, failed listing, leaked ticket after recreate.

## Before building on it
P2-a, P2-b, P2-c; delete the three old inheritance methods; call `on_disk_project_stem`
from execution.py.
