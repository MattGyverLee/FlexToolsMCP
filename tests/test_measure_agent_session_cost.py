"""Tests for scripts/measure_agent_session_cost.py (issue #299)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.measure_agent_session_cost import analyze_transcript

FIXTURE = Path(__file__).parent / "fixtures" / "session_cost_minimal_transcript.json"


def test_startup_and_duplicate_read_counts() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    report = analyze_transcript(data, source="fixture")

    assert report.tool_result_chars_before_first_write == 8  # AAAA + BBBB
    assert report.first_write_tool == "search_replace"
    assert report.read_file_calls == 2
    assert report.same_file_reread_count == 1
    assert report.duplicate_read_result_chars == 4  # second BBBB only
    assert report.read_counts_by_path["src/a.py"] == 2