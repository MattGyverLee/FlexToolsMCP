#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: response_utils notice blocks must not swallow chained ImportErrors (#771)."""

from pathlib import Path

from flextoolsmcp import response_utils as response_utils_mod


def _block_after(marker: str, end_marker: str) -> str:
    path = Path(response_utils_mod.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index(marker)
    end = text.index(end_marker, start)
    return text[start:end]


def test_attach_ephemeral_session_notices_import_ladder_not_swallowed():
    block = _block_after(
        'def _attach_ephemeral_session_notices(data: Dict[str, Any]) -> None:',
        "\n\ndef build_response_with_context",
    )
    assert "raise _notice_second from _notice_first" in block
    assert "except (ImportError, ValueError):\n        raise" in block


def test_build_response_update_notice_import_ladder_not_swallowed():
    block = _block_after(
        'if "update_notice" not in data:',
        "\n    # Attach a workspace notice",
    )
    assert "raise _update_second from _update_first" in block
    assert "except (ImportError, ValueError):\n            raise" in block


def test_build_response_workspace_notice_import_ladder_not_swallowed():
    block = _block_after(
        'if "workspace_notice" not in data:',
        "\n    # Import here to avoid circular imports",
    )
    assert "raise _workspace_second from _workspace_first" in block
    assert "except (ImportError, ValueError):\n            raise" in block