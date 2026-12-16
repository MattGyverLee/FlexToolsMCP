# Cycle 3: mock suite on merged code (main session)

At be4b7db (includes origin/main 144c844), C:\tmp\paq-venv-4131 (pyflexicon 4.13.1),
`-m "not requires_flex"`, whole suite, while lex-verification was also running:
**pytest exit 1: 1 failed, 6335 passed, 4 skipped, 128 deselected (13:32).**

- Failed: `tests/test_project_queue.py::test_p1_1_status_is_not_held_under_probe_collisions`
  (`assert 1 == 0`: one of 300 `queue_status` reads said held on a free turn).
- Repeated with its sibling, 5 runs: failed 1, passed 4. The acquire-side test
  (`test_p1_1_probe_collisions_do_not_read_as_busy`) passed every time.
- Cause, from the code: `_try_open_turn` gives up after 4 attempts. Against a probe loop
  with no pause, 4 collisions in a row sometimes happen. Acquire needs two such readings
  before it times out; `queue_status` accepts one.
- Effect: status only, advisory, and only under constant probing. But the test will fail
  CI at random, and cycle 2 called this P1.1 fixed after 5 clean runs.
- To decide: give `queue_status` the same second reading, or make the probe in the test
  pause like a real waiter. Do not just raise the retry count or loosen the assertion.
- Not part of the #500 commits; project_queue.py does not go to main with them. No parse,
  filing or worker test failed.
