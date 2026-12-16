# Cycle 4: lex-qc re-review of the queue fixes (T092)

Saved by the main session from lex-qc's returned text (condensed). Read only, nothing run.

**Verdict: FIX FIRST.**

- **P1 proved** project_queue.py:1353, 1262-1263, 1332-1338. The caller's string is always
  replaced by the on-disk stem, for both names. D4 says to use the string passed to
  OpenProject, and live test 8 showed LCM's names follow it. For an opener using another
  case, a BUSY mutex is looked up under a name that does not exist and reads "missing".
  tests/test_project_queue.py:1250 locks in the replacement. Fix: an `open_name` parameter on
  the wait functions and project_mutex_clear_decision; derive both names from it when given,
  otherwise resolve once. design.md:60-63 (every opener passes the on-disk spelling) holds
  only once execution.py is fixed.
- **P1 proved** 1353, 1381-1387. With a `project_mutex` override the section name still comes
  from the on-disk stem, so the mutex cleared and the section checked can be different
  objects, and the three-condition rule does not hold on that path.
- P2 proved: tests 875-879 are vacuous for the stray child (h2 is never inheritable); 864
  covers the real property.
- P2 minor, proved: 1292 uses a case-sensitive startswith for the .bak check.

Fine: P2-a, b, c, e fixed and the warnings reach the caller (1353, 1400-1409, 806, 957).
P2-c's approach (retry 6 s, QueueError, turn given back) is sound (814, 887-889).
queue_status needs a second reading (945-972). Old inheritance methods gone. Replaced tests
would fail without their fixes (734-757, 796-827).

Main session: tests/test_project_queue.py at fc39130: 59 passed, exit 0.
