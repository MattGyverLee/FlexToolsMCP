#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse_telemetry lazy op_telemetry import chains ImportErrors (issue #731)."""

import inspect

import pytest

from flextoolsmcp.server.handlers import parse_telemetry as pt


def test_log_parse_op_unguarded_op_telemetry_dual_import_in_source():
    block = inspect.getsource(pt._log_parse_op_unguarded)
    assert "from server.handlers.op_telemetry import append_jsonl_record" in block
    assert "raise _dual_second_exc from _dual_first_exc" in block


def _chain_harness(primary, fallback):
    try:
        return primary()
    except ImportError as first_exc:
        try:
            return fallback()
        except ImportError as second_exc:
            raise second_exc from first_exc


def test_dual_import_fallback_chains_when_both_fail():
    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("relative op_telemetry failed")),
            lambda: (_ for _ in ()).throw(ImportError("server.handlers op_telemetry failed")),
        )
    assert "server.handlers op_telemetry failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "relative op_telemetry failed" in str(excinfo.value.__cause__)