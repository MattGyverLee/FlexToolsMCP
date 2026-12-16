#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A stand-in MCP "server process" for tests/test_project_queue_live.py (#499, T017).

    python queue_server.py <spec.json>

Loads the API index (without it the gates pass wrongly), calls the REAL
handle_run_module / handle_flextools_grammar_health in-process, and writes
time-stamped lines to spec["log"] and the response text to spec["out"].
It never sets FLEXTOOLSMCP_LCM_MUTEX_CHECK: the real mutex check stays on.
Not collected by pytest.
"""
import asyncio
import json
import os
import sys
import time

spec = json.load(open(sys.argv[1], encoding="utf-8"))
NAME = spec["name"]


def st(what, extra=""):
    with open(spec["log"], "a", encoding="utf-8") as fh:
        fh.write("%s %s %.6f pid=%d %s\n" % (NAME, what, time.time(), os.getpid(), extra))


import flextoolsmcp  # noqa: E402
from flextoolsmcp.server import APIIndex, kernel  # noqa: E402

st("start", "src=%s exe=%s mutex_check_env=%r queue_dir=%s ppid=%d" % (
    flextoolsmcp.__file__, sys.executable,
    os.environ.get("FLEXTOOLSMCP_LCM_MUTEX_CHECK"),
    os.environ.get("FLEXTOOLSMCP_QUEUE_DIR"), os.getppid()))
kernel.initialize_kernel()
idx = APIIndex.load(kernel.get_index_dir())
kernel.set_api_index(idx)
if kernel.get_operations_logger() is None:
    kernel.init_operations_logger()
st("index_loaded", "entities=%d" % len(getattr(idx, "flexicon", {}).get("entities", {})))

from flextoolsmcp.server.handlers import execution as ex  # noqa: E402

try:
    # Stamps for acquired / mutex check / released (wrappers only observe, they change nothing).
    from flextoolsmcp.server import project_queue as pq  # noqa: E402

    _orig_acquire = pq.acquire_turn
    _orig_wait = pq.wait_for_lcm_mutexes
    _orig_one = pq._check_one_mutex
    _orig_release = pq.TurnHandle.release


    async def _acquire(project, **kw):
        h = await _orig_acquire(project, **kw)
        st("acquired", "waited=%s ahead=%s degraded=%s" % (h.waited, h.ahead_at_start, h.degraded))
        return h


    async def _wait(project, **kw):
        st("mutex_wait_begin", "open_name=%r custom_checker=%s" % (kw.get("open_name"), kw.get("mutex_checker") is not None))
        r = await _orig_wait(project, **kw)
        st("mutex_wait_end", "reason=%s" % (r.get("reason"),))
        return r


    def _one(name, allow_clear):
        r = _orig_one(name, allow_clear)
        st("mutex_probe", "name=%r state=%s cleared=%s" % (name, r.get("state"), r.get("cleared")))
        return r


    def _release(self):
        was = self.held
        r = _orig_release(self)
        if was:
            st("released")
        return r


    pq.acquire_turn = _acquire
    pq.wait_for_lcm_mutexes = _wait
    pq._check_one_mutex = _one
    pq.TurnHandle.release = _release

except ImportError:  # origin/main has no project queue
    st("no_project_queue", "origin/main-style tree")

st("queued")
try:
    if spec.get("tool") == "grammar_health":
        from flextoolsmcp.server.handlers.grammar_health import handle_flextools_grammar_health
        resp = asyncio.run(handle_flextools_grammar_health(spec["args"]))
    else:
        resp = asyncio.run(ex.handle_run_module(spec["args"]))
    text = resp[0].text
except BaseException as exc:  # noqa: BLE001
    text = json.dumps({"harness_exception": "%s: %s" % (type(exc).__name__, exc)})
st("returned")
with open(spec["out"], "w", encoding="utf-8") as fh:
    fh.write(text)
st("ended")
