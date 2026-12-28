#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Class-wide ratchet: inner tiers of import ladders catch ValueError.

Three-tier dual-mode ladders (package tier, bare script tier, ``server.*``
tier) exist for ``response_utils``-style modules. The package tier catches
``(ImportError, ValueError)`` -- see
``test_ratchet_relative_import_ladders.py`` -- but the inner tiers import
absolutely, and absolute imports were exempted there by construction on
the theory that they cannot raise the relative-import ``ValueError``.
That exemption is unsound: importing the bare module *executes* it, and
its own relative imports raise ``ValueError`` when it loads with no known
parent package. A middle tier catching only ``ImportError`` therefore
never falls through to the ``server.*`` tier, and the handler module
fails to import even though a working tier exists. This replaces the
per-module inner-tier slice PRs (#939/#941/#943/#945 and peers).

Rows are enumerated from source by AST: every handler of an inner-tier
import ``try`` (nested in the handler of an outer import ``try``) that
either falls through to a further tier or closes a ladder of three or
more tiers. Each such handler must catch ``ValueError`` alongside
``ImportError``; the final tier re-raises chained, so catching
``ValueError`` there only preserves diagnostics, never masks.

Residual, deliberately out of scope: the final tier of a two-tier ladder
has no further fallback, so a ``ValueError`` there already propagates --
only the ``raise ... from ...`` chaining is lost. Extending the rule to
those sites is a separate class decision, not silently assumed here.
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


def _has_import(stmts: list[ast.stmt]) -> bool:
    return any(isinstance(s, (ast.Import, ast.ImportFrom)) for s in stmts)


def _ladder_depth(node: ast.Try, parents: dict) -> int:
    """How many import-try handlers enclose ``node`` (0 = outermost tier)."""
    depth = 0
    parent = parents.get(node)
    while parent is not None:
        if isinstance(parent, ast.ExceptHandler):
            grand = parents.get(parent)
            if isinstance(grand, ast.Try) and _has_import(grand.body):
                depth += 1
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            break
        parent = parents.get(parent)
    return depth


def _inner_tier_sites() -> list[tuple[str, int, set[str]]]:
    """(relative path, handler line, caught names) per fenced inner tier."""
    sites = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try) or not _has_import(node.body):
                continue
            depth = _ladder_depth(node, parents)
            if depth == 0:
                continue
            for handler in node.handlers:
                falls_through = any(
                    isinstance(s, ast.Try) and _has_import(s.body)
                    for s in handler.body
                )
                if falls_through or depth >= 2:
                    sites.append(
                        (
                            path.relative_to(REPO).as_posix(),
                            handler.lineno,
                            _handler_names(handler),
                        )
                    )
    return sites


_SITES = _inner_tier_sites()


def _violates(names: set[str]) -> bool:
    return bool(names & _IMPORT_ERRORS) and not (names & _BROAD)


@pytest.mark.parametrize(
    "path,line,names",
    _SITES,
    ids=[f"{path}:{line}" for path, line, _ in _SITES],
)
def test_inner_tier_handler_catches_valueerror(path, line, names):
    site = f"{path}:{line}"
    if site in ALLOWLIST:
        pytest.skip(f"allowlisted: {ALLOWLIST[site]}")
    assert not _violates(names), (
        f"{site} catches {sorted(names)} on an inner tier of an import "
        "ladder; executing the bare module can raise ValueError from its "
        "own relative imports, so the next tier is unreachable. Change "
        "the handler to 'except (ImportError, ValueError)', or add the "
        "site to ALLOWLIST in this file with a reason."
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
