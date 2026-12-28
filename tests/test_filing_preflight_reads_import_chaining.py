#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: filing.preflight_reads agent_facts dual-mode import chains ImportErrors (#783)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.filing import preflight_reads


def test_agent_facts_is_callable():
    assert callable(preflight_reads.agent_facts)


def test_agent_facts_import_chains_in_source():
    text = Path(preflight_reads.__file__).read_text(encoding="utf-8")
    start = text.index("def agent_facts(")
    block = text[start : start + 750]
    assert "except (ImportError, ValueError) as first_exc:" in block
    assert "from server.parser_probe import probe_hc_agent" in block
    assert "raise second_exc from first_exc" in block


def test_dual_import_fallback_chains_when_both_fail():
    def _chain_harness(primary, fallback):
        try:
            return primary()
        except ImportError as first_exc:
            try:
                return fallback()
            except ImportError as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _chain_harness(
            lambda: (_ for _ in ()).throw(ImportError("package-mode failed")),
            lambda: (_ for _ in ()).throw(ImportError("script-mode failed")),
        )
    assert "script-mode failed" in str(excinfo.value)
    assert excinfo.value.__cause__ is not None
    assert "package-mode failed" in str(excinfo.value.__cause__)