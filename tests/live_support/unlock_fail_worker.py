# -*- coding: utf-8 -*-
"""
Test-only parse worker that makes the detach's unlock step fail (cycle 3, C7).

    ParseWorkerClient(name, module_path="unlock_fail_worker")

Patches `worker_real_backend._unlock_current_project` to raise, then runs the
real worker unchanged. The production code is not edited; the failure is
INJECTED, so any evidence from this worker is labelled "injected".
"""
from __future__ import annotations

import sys

from flextoolsmcp.server.parse import worker_real_backend as _b


def _boom(cache):  # noqa: ARG001
    raise RuntimeError("injected unlock failure (test)")


_b._unlock_current_project = _boom

from flextoolsmcp.server.parse import worker_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(worker_main.main())
