#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Class-wide ratchet: no import site outside the ladder fences.

The ladder fences (relative / inner-tier / outer-handler) enumerate
``try`` nodes. Two shapes escaped that enumeration and kept arriving
as slices (#970/#975/#977):

- a bare ``if __package__: from .x import ... else: from x import ...``
  branch with no ``try`` at all -- a relative-import ``ValueError``
  (or any package-tier failure) never reaches the script tier;
- a dynamic-import probe (``__import__(name)`` /
  ``importlib.import_module(name)``) whose handler catches only
  ``ImportError`` -- executing the target can raise the relative-import
  ``ValueError``, which must fall through to the probe's fallback
  exactly as ``ImportError`` does.

Rows are enumerated from source by AST over ``src/`` and ``scripts/``:
every direct-import ``if __package__`` branch not enclosed in a ``try``
(the ladder form ``if __package__: try: ...`` is fenced elsewhere),
and every dynamic-import ``try`` handler. Each row must catch
``ValueError`` alongside ``ImportError`` (or broader). This replaces
the per-site slice tests for #970/#975/#977 and the unmentioned
``build_navigation_graph`` twin.

Sibling seam decided out: static third-party degrade handlers
(``except ImportError`` around ``import faiss`` / ``mcp`` / ``flexicon``
with no fallback tier) -- named residual in the inner-tier fence;
absolute third-party imports are not dual-mode ladder tiers.
"""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
ROOTS = [REPO / "src", REPO / "scripts"]

# Sites exempt from the rule, as "relative/path.py:LINE": reason.
# An entry whose site no longer violates is stale and fails
# test_allowlist_has_no_stale_entries, so exemptions cannot rot.
ALLOWLIST: dict[str, str] = {}

_BROAD = {"ValueError", "Exception", "BaseException"}
_IMPORT_ERRORS = {"ImportError", "ModuleNotFoundError"}


def _handler_names(handler: ast.ExceptHandler) -> set[str]:
    if handler.type is None:
        return {"BaseException"}
    if isinstance(handler.type, ast.Tuple):
        return {getattr(elt, "id", ast.unparse(elt)) for elt in handler.type.elts}
    return {getattr(handler.type, "id", ast.unparse(handler.type))}


def _is_dynamic_import(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Name) and node.func.id == "__import__")
        or (isinstance(node.func, ast.Attribute) and node.func.attr == "import_module")
    )


def _sites() -> list[tuple[str, int, str, set[str]]]:
    """(relative path, line, kind, caught names) per fenced site.

    Bare-branch rows carry an empty caught set: no handler exists, so
    they violate by construction until laddered.
    """
    sites = []
    for root in ROOTS:
        for path in sorted(root.rglob("*.py")):
            if "templates" in path.parts:
                continue  # shipped user templates, not dual-mode modules
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            parents = {}
            for node in ast.walk(tree):
                for child in ast.iter_child_nodes(node):
                    parents[child] = node

            def _enclosed_in_try(node: ast.AST, parents=parents) -> bool:
                parent = parents.get(node)
                while parent is not None:
                    if isinstance(parent, ast.Try):
                        return True
                    parent = parents.get(parent)
                return False

            rel = str(path.relative_to(REPO))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.If)
                    and "__package__" in ast.unparse(node.test)
                    and any(
                        isinstance(stmt, (ast.Import, ast.ImportFrom))
                        for stmt in node.body
                    )
                    and not _enclosed_in_try(node)
                ):
                    sites.append((rel, node.lineno, "bare-package-branch", set()))
                if isinstance(node, ast.Try) and any(
                    _is_dynamic_import(n)
                    for stmt in node.body
                    for n in ast.walk(stmt)
                ):
                    for handler in node.handlers:
                        sites.append(
                            (rel, handler.lineno, "dynamic-probe", _handler_names(handler))
                        )
    return sites


_SITES = _sites()


def _violates(kind: str, names: set[str]) -> bool:
    if kind == "bare-package-branch":
        return True
    return bool(names & _IMPORT_ERRORS) and not (names & _BROAD)


@pytest.mark.parametrize(
    "path,line,kind,names",
    _SITES,
    ids=[f"{path}:{line}:{kind}" for path, line, kind, _ in _SITES],
)
def test_import_site_catches_valueerror(path, line, kind, names):
    if f"{path}:{line}" in ALLOWLIST:
        pytest.skip(f"allowlisted: {ALLOWLIST[f'{path}:{line}']}")
    assert not _violates(kind, names), (
        f"{path}:{line} ({kind}) catches {sorted(names) or 'nothing'}; "
        "a relative-import ValueError must fall through like ImportError"
    )


def test_allowlist_has_no_stale_entries():
    live = {
        f"{path}:{line}"
        for path, line, kind, names in _SITES
        if _violates(kind, names)
    }
    stale = sorted(set(ALLOWLIST) - live)
    assert not stale, f"stale allowlist entries (site fixed or gone): {stale}"
