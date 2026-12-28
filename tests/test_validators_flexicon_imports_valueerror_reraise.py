#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: validators unknown-import helpers re-raise script-tier ValueError (#929)."""

from pathlib import Path

from flextoolsmcp.server import validators


def _outer_fail_open_section(func_name: str) -> str:
    path = Path(validators.__file__)
    text = path.read_text(encoding="utf-8")
    start = text.index(f"def {func_name}")
    rest = text[start:]
    exc_outer = rest.index("except Exception:")
    # Include the handler immediately above the broad fail-open.
    return rest[max(0, exc_outer - 120) : exc_outer + 80]


def test_detect_unknown_flexicon_imports_reraises_valueerror_before_fail_open():
    block = _outer_fail_open_section("detect_unknown_flexicon_imports")
    assert "except (ImportError, ValueError):" in block
    assert "raise" in block.split("except Exception:")[0]


def test_detect_unknown_import_error_reraises_valueerror_before_fail_open():
    block = _outer_fail_open_section("detect_unknown_import_error")
    assert "except (ImportError, ValueError):" in block
    assert "raise" in block.split("except Exception:")[0]