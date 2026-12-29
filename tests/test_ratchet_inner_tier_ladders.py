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
import ``try`` (nested in the handler of an outer import ``try``).
Each such handler must catch ``ValueError`` alongside ``ImportError``.
Where a further tier exists, that keeps the fallback reachable; where
the handler closes the ladder -- including the final tier of a two-tier
ladder, extended to the whole class in #946's resolution -- it re-raises
chained, so catching ``ValueError`` only preserves the
``raise ... from ...`` diagnostics, never masks. This replaces the
per-module chaining slice PRs (#950/#952/#954/#956/#958 and peers).

The same unsound exemption hid the *first* tier: a package-tier
``from flextoolsmcp... import`` (or a pythonnet ``SIL.*`` import)
executes the target module, whose relative imports can raise
``ValueError``; catching only ``ImportError`` there makes the fallback
tier unreachable (#963/#966). Rows therefore also enumerate every
depth-0 handler whose body retries an import -- a fallback tier
exists, so ``ValueError`` must fall through to it. Depth-0 degrade
handlers with no fallback import (optional third-party imports) stay
out: absolute third-party imports cannot raise the relative-import
``ValueError``, and several already pair with ``except Exception``.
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


def _has_fallback_import(handler: ast.ExceptHandler) -> bool:
    """Handler body retries an import (a further ladder tier exists)."""
    return any(
        isinstance(n, (ast.Import, ast.ImportFrom))
        for stmt in handler.body
        for n in ast.walk(stmt)
    )


def _nested_in_handler(node: ast.Try, parents: dict) -> bool:
    parent = parents.get(node)
    while parent is not None:
        if isinstance(parent, ast.ExceptHandler):
            return True
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return False
        parent = parents.get(parent)
    return False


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
            if not isinstance(node, ast.Try):
                continue
            depth = _ladder_depth(node, parents)
            for handler in node.handlers:
                # Helper-call ladders (_dual_import_fallback,
                # _import_with_fallback) have no import statement in the
                # try body; their final tier is the chained re-raise
                # nested in the outer handler.
                chained_final = any(
                    isinstance(s, ast.Raise) and s.cause is not None
                    for s in handler.body
                )
                if depth == 0 and not (
                    (chained_final and _nested_in_handler(node, parents))
                    or _has_fallback_import(handler)
                ):
                    continue
                if depth == 0 and not _has_import(node.body) and not chained_final:
                    continue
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
        "own relative imports, so the next tier is unreachable (or, on "
        "a final tier, the raise loses its chain). Change "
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
