# live-run-module-output: flextools_run_module reports saved writes truthfully (cycle 3 code)

- run_mode: live
- date: 2026-12-15
- project: disposable copy CP4-Scratch-rmo-12152151, made from Sena 3 with tests/live_support/make_disposable.py
- tests/live_status.json: does not exist in this repo (flexlibs convention). What shows the run was live instead:
  FLEXLIBS_REQUIRE_LIVE=1 turns a skip or mock fallback into a failure; 0 skipped; every test printed an EVIDENCE line
  with real sense GUIDs and gloss values read back from the project; entry_count 1462 read from the copy; ~375 s runtime.
- flextoolsmcp.__file__ = <worktree>\src\flextoolsmcp\__init__.py in the parent and in a child process.
  PYTHONPATH=C:/Users/thoua/.paseo/worktrees/0a7xmgfx/run-module-output-followup/src
- Interpreter: D:/Github/_Projects/_LEX/FlexToolsMCP/.venv/Scripts/python
- Programmer report (cycle3-programmer.md): no failing tests, no unfinished items.

## Commands
    python tests/live_support/make_disposable.py --from "Sena 3" --as CP4-Scratch-rmo-12152151
    FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=CP4-Scratch-rmo-12152151 python -m pytest -v -s -rs -m requires_flex tests/test_run_module_output_live.py
    FLEXLIBS_REQUIRE_LIVE=1 FLEXTOOLSMCP_E2E_SCRATCH_PROJECT=CP4-Scratch-rmo-12152151 python -m pytest -v -rs -m requires_flex tests/test_issue92_write_path_e2e.py
    python D:/tmp/rmof/repro.py
    python tests/live_support/make_disposable.py --delete CP4-Scratch-rmo-12152151

## Check 1: tests a-g: [PASS]  (exit 0, 7 passed, 0 skipped, 375 s)
"Gloss before" is the seed, asserted by the test after reading by GUID. "Read back" is read by GUID in a separate run
(_read_back in the test file). Entry count 1462 before and after every test.

| test | sense GUID | gloss before | gloss written | gloss read back | success | writes_committed |
|---|---|---|---|---|---|---|
| a non-JSON refs keep the write a success | e55e9322-9362-4487-85bb-0ea74158eb7f | TEST_seed_69339a33 | cp2-19611d3601 | cp2-19611d3601 | True | None (absent) |
| b write then raise | 9b4c3e2f-0e7d-4355-8e1c-58ea1d344f59 | TEST_seed_22bac4ac | cp2-9464d87d7e | cp2-9464d87d7e | False | True |
| c sys.exit(0) | 0721d3ac-ec02-45e0-b399-525366153f76 | TEST_seed_4e7c1be3 | cp2-d629850f15 | cp2-d629850f15 | True | None |
| d SaveChanges then raise | 984ed2b8-43d8-48cb-9bc1-cbb1992ee02c | TEST_seed_5360f085 | cp2-758fd2b488 | cp2-758fd2b488 | False | True |
| e os._exit after sleep (hard exit) | 695f9df4-2bbb-4e9d-986e-115d8bdedbda | TEST_seed_583e592f | cp2-f6224bd945 | cp2-f6224bd945 | False | None (unknown, by design) |
| f closed stdout | bfad947e-d93d-4792-b8f9-cf4c8e4da80a | TEST_seed_9ecb4c14 | cp2-14cd951427 | cp2-14cd951427 | True | None |
| g wrapped then restored stdout | f2262072-594b-47ab-8c4a-4a4c60eb4da3 | TEST_seed_348f80d0 | cp2-e548da7d3a | cp2-e548da7d3a | True | None |

## Check 2: autosave: [PASS] (information)
AUTOSAVE_PERSISTED=True. In test e the write survived os._exit after a ~20 s sleep with no CloseProject, so liblcm
saved mid-run. The response correctly gave writes_committed null (not false). Only the ~20 s window was tested.

## Check 3: regression, tests/test_issue92_write_path_e2e.py: [PASS]  (exit 0, 4 passed, 0 skipped, 194 s)

## Check 4: D:/tmp/rmof/repro.py (real stdio server + client, fake flexicon): [PASS]
Server child imports the worktree (srv.py puts <worktree>/src first on sys.path; PYTHONPATH carries the fake flexicon).
Output D:/tmp/rmof/after3.txt compared with cycle 2 D:/tmp/rmof/after2.txt: identical, except the repr memory address
in row "1 obj ref" and the trailing "exit=0" line that after2.txt had. closes=1 on every row that ran a script.
Limit: the fake flexicon cannot show writes_committed True; only the live tests (b, d) do.

## NOT run live
- "Script never started gives writes_committed false" was NOT run live. It is covered only by the fake-flexicon tests
  (tests/test_run_module_output.py). No live result is claimed for it.
- Not exercised: autosave windows shorter or longer than ~20 s; mocks-only suite (not part of this task).

## Clean-up: [PASS]
make_disposable.py --delete CP4-Scratch-rmo-12152151 printed "Deleted", exit 0; the folder under
C:\ProgramData\SIL\FieldWorks\Projects is gone.
Sena 3.fwdata before and after: 56116281 bytes, 2026-12-08 11:14:42.7016623 -0600 (identical).
git status unchanged by this run (no source or test edits; only this evidence file added).

## Result
[PASS] for checks 1-4 and clean-up, with the "never started" case not run live.
