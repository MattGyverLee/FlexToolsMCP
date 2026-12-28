#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: response_utils notice fail-open must re-raise script-tier ValueError (#919)."""

import builtins

import pytest

from flextoolsmcp import response_utils as ru


def test_attach_ephemeral_reraises_valueerror_from_notice_import(monkeypatch):
    """ValueError on the script-tier ladder must not hit except Exception: pass."""
    monkeypatch.setattr(ru, "__package__", "flextoolsmcp", raising=False)

    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "flextoolsmcp.project_adoption" or (
            fromlist and "consume_project_adopted_notice" in fromlist
        ):
            raise ValueError("relative import with no known parent package")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(ValueError, match="relative import"):
        ru._attach_ephemeral_session_notices({})


def test_update_notice_block_reraises_valueerror_in_source():
    from pathlib import Path

    text = Path(ru.__file__).read_text(encoding="utf-8")
    start = text.index('if "update_notice" not in data:')
    block = text[start : start + 900]
    assert "except (ImportError, ValueError):\n            raise" in block


def test_workspace_notice_block_reraises_valueerror_in_source():
    from pathlib import Path

    text = Path(ru.__file__).read_text(encoding="utf-8")
    start = text.index('if "workspace_notice" not in data:')
    block = text[start : start + 900]
    assert "except (ImportError, ValueError):\n            raise" in block