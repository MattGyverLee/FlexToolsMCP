#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Class-wide ratchet: relative-import ladders catch ValueError.

Dual-mode modules try the package tier first (``from .x import ...``) and
fall back to the script tier (``from x import ...``). A relative import
with no known parent package raises ``ValueError``, not ``ImportError``,
so a package-tier handler that catches only ``ImportError`` never reaches
its fallback. This ratchet enumerates every such site under ``src/`` by
AST and validates each one, replacing the per-module
``*valueerror_parity*`` tests that fixed this one slice at a time.

Script-tier handlers (absolute imports) are exempt by construction: an
absolute import cannot raise the relative-import ``ValueError``.
Helper-based ladders (``_import_with_fallback`` with
``primary_exceptions=...``) are covered separately by
``test_import_helper_kernel_deps_valueerror.py``.
"""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"

# Sites exempt from the rule, as "relative/path.py:LINE": reason.
# An entry whose site no longer violates the rule is stale and fails
# test_allowlist_has_no_stale_entries, so exemptions cannot rot.
ALLOWLIST: dict[str, str] = {}

_BROAD = {"ValueError", "Exception", "BaseException"}
_IMPORT_ERRORS = {"ImportError", "ModuleNotFoundError"}


def _handler_names(handler: ast.ExceptHandler) -> set[str]:
    if handler.type is None:  # bare except: catches everything
        return {"BaseException"}
    if isinstance(handler.type, ast.Tuple):
        return {getattr(elt, "id", ast.unparse(elt)) for elt in handler.type.elts}
    return {getattr(handler.type, "id", ast.unparse(handler.type))}


def _relative_import_sites() -> list[tuple[str, int, set[str]]]:
    """(relative path, handler line, caught names) per package-tier handler."""
    sites = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try):
                continue
            if not any(
                isinstance(stmt, ast.ImportFrom) and stmt.level >= 1
                for stmt in node.body
            ):
                continue
            for handler in node.handlers:
                sites.append(
                    (
                        str(path.relative_to(REPO)),
                        handler.lineno,
                        _handler_names(handler),
                    )
                )
    return sites


_SITES = _relative_import_sites()


def _violates(names: set[str]) -> bool:
    return bool(names & _IMPORT_ERRORS) and not (names & _BROAD)


@pytest.mark.parametrize(
    "path,line,names",
    _SITES,
    ids=[f"{path}:{line}" for path, line, _ in _SITES],
)
def test_relative_import_handler_catches_valueerror(path, line, names):
    site = f"{path}:{line}"
    if site in ALLOWLIST:
        pytest.skip(f"allowlisted: {ALLOWLIST[site]}")
    assert not _violates(names), (
        f"{site} catches {sorted(names)} around a relative import; a "
        "relative import with no known parent package raises ValueError, "
        "so the fallback tier is unreachable. Change the handler to "
        "'except (ImportError, ValueError)', or add the site to ALLOWLIST "
        "in this file with a reason."
    )


def test_allowlist_has_no_stale_entries():
    violating = {
        f"{path}:{line}" for path, line, names in _SITES if _violates(names)
    }
    stale = sorted(set(ALLOWLIST) - violating)
    assert not stale, (
        f"stale ALLOWLIST entries (site fixed or moved): {stale}; "
        "remove them from ALLOWLIST in this file"
    )
