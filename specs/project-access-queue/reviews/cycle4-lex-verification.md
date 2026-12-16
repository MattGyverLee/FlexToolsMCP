# Cycle 4 live verification (#500, tree for main)

Tree: C:\tmp\paq-500-main, HEAD 9b10ee5e70cb4c8028a2a759ced2b54e0f22b899 (detached, not touched, not pushed).
Probe: branch tests/live_support/detach_probe.py (commit 8c2e0d2+), run with DP_SRC = PYTHONPATH = main tree src;
every run printed `SRC_CHECK flextoolsmcp from C:\tmp\paq-500-main\src\...` and every child logged its own path.
Python C:\tmp\paq-venv-4131, FLEXLIBS_REQUIRE_LIVE=1. Disposable Sena 3 copies, sharing ON, HermitCrab active.

(partial, being filled in as tests finish)

| Test | Expected | Observed | Result | Reps |
|---|---|---|---|---|
| 5a raw reads, real LCM, no fakes | log_size 409600000, log_length grows | detach=detached, storer SharedXMLBackendProvider; log_size 409600000 all reads; log_length 0 -> 8041 (1 edit) -> 24123 (3 edits); read_commit_state never None | PASS | 3 |
