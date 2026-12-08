#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Preflight timing baseline (arch-deepening item 1b/1, issue #485).

Times run_module preflight at the tool seam (`handle_run_module`, the module
run faked) on the largest fixture by code size, for a plain run and for an
auto-fix run. #488 reruns this script to check the 2x (plain) and 3x
(auto-fix) limits against the baseline in 1b-preflight-timing-baseline.md.

Method: 2 warm-up runs, then 7 timed runs with time.perf_counter; the median
of the 7 is the figure, the raw samples are printed too. Each run uses a fresh
SessionState and the deterministic test host (tests/preflight_pin_support.py),
so runs are independent. Nothing here is a pytest test and no wall-clock
assertion exists anywhere in the suite.

Usage (from any cwd, with the project venv):
    .venv/Scripts/python specs/arch-deepening-2026-12/evidence/measure_preflight_timing.py
"""

import json
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tests"))

import pytest  # noqa: E402

import flextoolsmcp  # noqa: E402
from preflight_pin_support import PinIndex, fresh_session, install_env, parse, run_module  # noqa: E402
import test_preflight_parity as parity  # noqa: E402

WARMUPS = 2
SAMPLES = 7

# Plain run: a read-only run that runs every gate and passes (no rejection, no
# auto-fix). Auto-fix runs: a read-only run with one accepted casting fix, and
# one with one accepted typo fix. (They cannot be combined: the typo in the
# casting-patched code fails _validate_patched_code, so the casting fix is
# refused.) The 3x limit applies to each.
AUTO_FIX_FIXTURES = {
    "auto_fix_casting": "result = entry.HeadWord\n",
    "auto_fix_typo": "project.LexEntrys.GetAll()\n",
}


def _plain_candidates():
    """Every parity/multi fixture whose read-only real run passes preflight."""
    for row in parity.ROWS:
        yield row.id, row


def _time_one(code: str, index, *, skip_api_check: bool) -> float:
    fresh_session(MP)
    start = time.perf_counter()
    resp = run_module(code, write_enabled=False, validate_only=False,
                      skip_api_check=skip_api_check, index=index)
    elapsed = time.perf_counter() - start
    data = parse(resp)
    assert "error_code" not in data, f"timing fixture was rejected: {data.get('error_code')}"
    return elapsed


def measure(code: str, index, *, skip_api_check: bool = True) -> dict:
    for _ in range(WARMUPS):
        _time_one(code, index, skip_api_check=skip_api_check)
    samples = [_time_one(code, index, skip_api_check=skip_api_check) for _ in range(SAMPLES)]
    return {"median_s": statistics.median(samples), "samples_s": samples,
            "code_bytes": len(code.encode("utf-8"))}


MP = pytest.MonkeyPatch()


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="preflight_timing_"))
    install_env(MP, tmp)

    # Largest fixture by code size among those whose read-only real run passes.
    passing = []
    for row_id, row in _plain_candidates():
        if row.healthy and row.surface is False:
            try:
                fresh_session(MP)
                data = parse(run_module(
                    row.code, write_enabled=False, validate_only=False,
                    skip_api_check=True, index=parity._row_index(row),
                    api_mode=row.api_mode,
                    extra=dict(row.extra_args, **row.extra_args_read_only)))
            except Exception:  # noqa: BLE001 - a fixture that cannot run is not a candidate
                continue
            if "error_code" not in data and not data.get("discovery_redirect"):
                passing.append((len(row.code.encode("utf-8")), row_id, row))
    passing.sort(key=lambda t: (t[0], t[1]))
    size, row_id, row = passing[-1]
    plain = measure(row.code, parity._row_index(row) or PinIndex())
    plain["fixture"] = row_id
    autofix = {}
    for name, code in AUTO_FIX_FIXTURES.items():
        autofix[name] = measure(code, PinIndex())
        autofix[name]["fixture"] = name
    result = {
        "flextoolsmcp_file": flextoolsmcp.__file__,
        "python": platform.python_version(),
        "machine": platform.platform(),
        "warmups": WARMUPS, "samples": SAMPLES,
        "plain": plain, "auto_fix": autofix,
    }
    print(json.dumps(result, indent=2))
    MP.undo()


if __name__ == "__main__":
    main()
