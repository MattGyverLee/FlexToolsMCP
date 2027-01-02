#!/usr/bin/env python3
"""Measure agent-session costs from exported transcripts (issue #299).

Supports Cursor cloud-agent ``transcript.json`` (see cursor-cloud batch-fetch-details).
Counts inbound tool-result characters before the first write/edit tool call, and
duplicate reads of the same normalized file path within one session.

Usage::

    python scripts/measure_agent_session_cost.py path/to/transcript.json
    python scripts/measure_agent_session_cost.py /tmp/cursor/cloud-agent-transcripts/*/bc-*/transcript.json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

# Cursor desktop/cloud and Claude Code naming variants we treat as mutations.
_WRITE_TOOL_NAMES = frozenset(
    {
        "search_replace",
        "apply_patch",
        "write",
        "write_file",
        "edit_file",
        "StrReplace",
        "Write",
        "EditNotebook",
    }
)

_READ_TOOL_NAMES = frozenset(
    {
        "read_file",
        "Read",
    }
)


def _char_weight(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (bytes, bytearray)):
        return len(value)
    if isinstance(value, dict):
        return sum(_char_weight(v) for v in value.values())
    if isinstance(value, list):
        return sum(_char_weight(v) for v in value)
    return len(str(value))


def _normalize_read_path(raw: str) -> str:
    path = raw.replace("\\", "/").strip()
    for marker in ("/repos/FlexToolsMCP/", "/FlexToolsMCP/"):
        idx = path.find(marker)
        if idx >= 0:
            return path[idx + len(marker) :]
    return path.lstrip("/")


def _extract_read_path(tool_args: dict[str, Any] | None) -> str | None:
    if not tool_args:
        return None
    for key in ("target_file", "path", "file_path"):
        val = tool_args.get(key)
        if isinstance(val, str) and val.strip():
            return _normalize_read_path(val)
    return None


def _is_write_tool(name: str | None) -> bool:
    return bool(name and name in _WRITE_TOOL_NAMES)


def _messages_from_transcript(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict) and isinstance(data.get("messages"), list):
        return data["messages"]
    if isinstance(data, list):
        return data
    raise ValueError("Unrecognized transcript shape (expected {messages: [...]} or a list)")


@dataclass
class SessionCostReport:
    source: str
    message_count: int = 0
    tool_result_chars_before_first_write: int = 0
    first_write_tool: str | None = None
    first_write_message_index: int | None = None
    total_tool_result_chars: int = 0
    read_file_calls: int = 0
    duplicate_read_events: int = 0
    duplicate_read_result_chars: int = 0
    same_file_reread_count: int = 0
    compaction_signals: int = 0
    read_counts_by_path: dict[str, int] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, sort_keys=True)


def analyze_transcript(data: Any, *, source: str = "<stdin>") -> SessionCostReport:
    messages = _messages_from_transcript(data)
    report = SessionCostReport(source=source, message_count=len(messages))

    tool_output_before_write = 0
    saw_write = False
    read_bytes_by_path: dict[str, int] = {}

    for idx, msg in enumerate(messages):
        role = msg.get("role")
        text_blob = " ".join(
            str(msg.get(k, "")) for k in ("text", "thinking") if msg.get(k)
        ).lower()
        if "compact" in text_blob or "compaction" in text_blob or "context window" in text_blob:
            report.compaction_signals += 1

        if role == "tool":
            payload = msg.get("tool_result", msg.get("result", msg))
            weight = _char_weight(payload)
            report.total_tool_result_chars += weight
            if not saw_write:
                tool_output_before_write += weight

        if role != "assistant":
            continue

        tool_calls = msg.get("tool_calls") or []
        for call in tool_calls:
            name = call.get("tool_name")
            if name in _READ_TOOL_NAMES:
                report.read_file_calls += 1
                path = _extract_read_path(call.get("tool_args"))
                if path:
                    report.read_counts_by_path[path] = report.read_counts_by_path.get(path, 0) + 1
            if _is_write_tool(name) and not saw_write:
                saw_write = True
                report.first_write_tool = name
                report.first_write_message_index = idx
                report.tool_result_chars_before_first_write = tool_output_before_write

    # Duplicate-read accounting uses paired tool results (same message stream order).
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        for call in msg.get("tool_calls") or []:
            name = call.get("tool_name")
            if name not in _READ_TOOL_NAMES:
                continue
            path = _extract_read_path(call.get("tool_args"))
            if not path:
                continue
            prior = read_bytes_by_path.get(path, 0)
            if prior:
                report.duplicate_read_events += 1
                report.same_file_reread_count += 1
            # We attribute size on the following tool message with matching tool_call_id when possible.
            call_id = call.get("tool_call_id")
            read_bytes_by_path[path] = prior  # updated below from tool result

    pending_reads: list[tuple[str, str | None]] = []
    for msg in messages:
        if msg.get("role") == "assistant":
            for call in msg.get("tool_calls") or []:
                if call.get("tool_name") in _READ_TOOL_NAMES:
                    path = _extract_read_path(call.get("tool_args"))
                    if path:
                        pending_reads.append((path, call.get("tool_call_id")))
            continue
        if msg.get("role") != "tool" or not pending_reads:
            continue
        call_id = msg.get("tool_call_id")
        path: str | None = None
        if call_id:
            for i, (p, cid) in enumerate(pending_reads):
                if cid == call_id:
                    path = p
                    pending_reads.pop(i)
                    break
        if path is None and pending_reads:
            path, _ = pending_reads.pop(0)
        if not path:
            continue
        weight = _char_weight(msg.get("tool_result", msg.get("result", msg)))
        if read_bytes_by_path.get(path, 0) > 0:
            report.duplicate_read_result_chars += weight
        read_bytes_by_path[path] = read_bytes_by_path.get(path, 0) + weight

    if not saw_write:
        report.tool_result_chars_before_first_write = tool_output_before_write

    report.same_file_reread_count = sum(
        c - 1 for c in report.read_counts_by_path.values() if c > 1
    )
    return report


def _load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def analyze_paths(paths: Iterable[Path]) -> list[SessionCostReport]:
    reports: list[SessionCostReport] = []
    for path in paths:
        data = _load_json(path)
        reports.append(analyze_transcript(data, source=str(path)))
    return reports


def _print_table(reports: list[SessionCostReport]) -> None:
    headers = (
        "source",
        "startup_tool_chars",
        "dup_read_chars",
        "reads",
        "re-reads",
        "messages",
        "compact?",
    )
    rows: list[tuple[str, ...]] = []
    for r in reports:
        short = (
            Path(r.source).parent.parent.name
            if "bc-" in r.source
            else Path(r.source).name
        )
        rows.append(
            (
                short[:36],
                str(r.tool_result_chars_before_first_write),
                str(r.duplicate_read_result_chars),
                str(r.read_file_calls),
                str(r.same_file_reread_count),
                str(r.message_count),
                str(r.compaction_signals),
            )
        )
    widths = [max(len(h), *(len(row[i]) for row in rows)) for i, h in enumerate(headers)]
    fmt = "  ".join(f"{{:{w}}}" for w in widths)
    print(fmt.format(*headers))
    for row in rows:
        print(fmt.format(*row))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "transcripts",
        nargs="+",
        type=Path,
        help="transcript.json files (shell globs must be expanded by caller)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON array instead of a table")
    args = parser.parse_args(argv)

    reports = analyze_paths(args.transcripts)
    if args.json:
        print(json.dumps([asdict(r) for r in reports], indent=2))
    else:
        _print_table(reports)
    return 0


if __name__ == "__main__":
    sys.exit(main())