# -*- coding: utf-8 -*-
"""
Test-only parse worker that LOWERS the commit-log limit (cycle 4, test 5).

    ParseWorkerClient(name, module_path="commit_limit_worker")

Sets `lcm_storer.COMMIT_LOG_LIMIT` from env DP_COMMIT_LIMIT, then runs the real
worker unchanged. The real LCM reads (m_settings, LogLength, ...) stay real; only
the threshold constant is changed. Production code is not edited.
"""
from __future__ import annotations

import os
import sys

from flextoolsmcp.server.parse import lcm_storer as _s

_s.COMMIT_LOG_LIMIT = float(os.environ["DP_COMMIT_LIMIT"])
print(f"[commit_limit_worker] COMMIT_LOG_LIMIT={_s.COMMIT_LOG_LIMIT} src={_s.__file__}", file=sys.stderr, flush=True)

from flextoolsmcp.server.parse import worker_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(worker_main.main())
