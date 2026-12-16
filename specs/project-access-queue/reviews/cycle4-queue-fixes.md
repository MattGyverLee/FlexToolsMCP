# Cycle 4: queue primitive fixes from the cycle 3 review (refs #499)

Files: project_queue.py, tests/test_project_queue.py, tests/_project_queue_child.py.
Python C:\tmp\paq-venv-4131, whole file: pytest exit 0, 59 passed. Each new or replaced
test was run with its fix removed: it failed (exit 1).

- P2-a: error from the clearing check now warns ("could not clear PM"). Test
  test_lcm_wait_failed_clearing_check_warns.
- P2-b: `on_disk_project_stem_checked` returns (stem, warning); the wait resolves the
  stem once, lazily, and hands it to the clear decision (`stem=`), so mutex and section
  names share it. Fallback kept. Tests: failed_listing_warns_in_the_wait_result,
  mutex_and_section_names_come_from_one_resolution, the stem fallback test (asserts
  the warning). A timeout detail now also carries `warnings`.
- P2-c: `_clear_stale_holder` retries unlink and placeholder for 6 s, then raises
  QueueError and acquire gives the turn back. Departure: the reviewer's "drop holders
  whose token is not live" was not done (a reader cannot know live tokens); failing
  safe was chosen instead. Tests: p2_c_record_held_open_for_two_seconds (fails at 1 s
  limit), p2_c_record_that_cannot_be_replaced_gives_the_turn_back.
- P2-e: `project_key_checked` returns the warning; it reaches `TurnHandle.warning` and
  `queue_status()["warning"]`. `project_key` still returns a bare string.
- queue_status: held only after a second reading 50-100 ms later; free case unchanged,
  retries unchanged. test_p1_1_status_is_not_held_under_probe_collisions: 20 runs, 20
  passed.
- Removed inheritable_handle, spawn_kwargs, end_inheritance; child uses
  inherit_for_spawn.
- Replaced: p1_3 timeout (now fails without the clear), p2_7 hazard (runner keeps the
  turn, stray child does not), p2_5 and p2_8 (assert no ticket left, turn free), plus
  the new leaked-ticket test.

Not done: P2-d, P2-f, P2-g, P2-h; the execution.py spelling gap.
