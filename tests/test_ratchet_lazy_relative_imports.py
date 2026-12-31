#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Class-wide ratchet: every lazy relative import is dual-mode guarded.

The ladder fences (relative / inner-tier / outer-handler / bare-branch /
chain-preservation) enumerate ``try`` nodes and ``if __package__``
branches. A function-local relative import with no ``try`` at all sat
outside every enumeration and arrived as fifteen hourly slices
(#990-#1018, filing/parse handlers): in script mode / broken-layout
runs the relative import raises ``ValueError`` (no known parent
package) and never reaches the ``server.*`` script tier.

Principle: a lazy relative import must either fall through to its
script-tier spelling on ``(ImportError, ValueError)``, degrade under a
handler that catches both, or sit in a primary-import function handed
to a fallback helper (``_import_with_fallback`` /
``_dual_import_fallback``), which provides the fallthrough.

Rows are enumerated from source by AST over ``src/``: every
function-local ``from .x import ...``. Each row classifies as
``guarded`` (nearest enclosing ``try`` body handler catches
``ImportError`` and ``ValueError``, or broader), ``primary`` (inside a
function passed as the primary argument to a fallback helper), or a
violation. Imports in an ``except``/``finally`` block are not guarded
by that ``try`` -- the handler context is where two of the audited
sites hid. Module-level relative imports are out of scope: a module
that loaded at all already resolved its package, and module-level
ladders are fenced by the relative-import ratchet.
"""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO / "src"

# Sites exempt from the rule, as "relative/path.py:LINE": reason.
# An entry whose site no longer violates is stale and fails
# test_allowlist_has_no_stale_entries, so exemptions cannot rot.
ALLOWLIST: dict[str, str] = {}

_FALLBACK_HELPERS = {"_import_with_fallback", "_dual_import_fallback"}


def _catches_import_and_value(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    elts = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    names = {getattr(elt, "id", "") for elt in elts}
    return "Exception" in names or "BaseException" in names or {
        "ImportError",
        "ValueError",
    } <= names


def _rows():
    rows = []
    for path in sorted(ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        primaries = {
            node.args[0].id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _FALLBACK_HELPERS
            and node.args
            and isinstance(node.args[0], ast.Name)
        }

        def walk(node, fn=None, stack=(), primaries=primaries, path=path):
            for child in ast.iter_child_nodes(node):
                child_fn = (
                    child.name
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                    else fn
                )
                child_stack = stack
                if isinstance(child, ast.Try):
                    child_stack = stack + ((child, "body"),)
                if isinstance(node, ast.Try) and child in node.handlers:
                    child_stack = stack + ((node, "handler"),)
                if isinstance(node, ast.Try) and child in node.finalbody:
                    child_stack = stack + ((node, "finally"),)
                if (
                    isinstance(child, ast.ImportFrom)
                    and child.level > 0
                    and fn is not None
                ):
                    if fn in primaries:
                        category = "primary"
                    elif (
                        stack
                        and stack[-1][1] == "body"
                        and any(
                            _catches_import_and_value(h)
                            for h in stack[-1][0].handlers
                        )
                    ):
                        category = "guarded"
                    else:
                        category = "violation"
                    rel = path.relative_to(REPO).as_posix()
                    rows.append(
                        pytest.param(
                            rel,
                            child.lineno,
                            category,
                            id=f"{rel}:{child.lineno}",
                        )
                    )
                walk(child, child_fn, child_stack)

        walk(tree)
    return rows


@pytest.mark.parametrize("rel,line,category", _rows())
def test_lazy_relative_import_is_dual_mode_guarded(rel, line, category):
    if category == "violation" and f"{rel}:{line}" in ALLOWLIST:
        pytest.skip(f"allowlisted: {ALLOWLIST[f'{rel}:{line}']}")
    assert category in {"guarded", "primary"}, (
        f"{rel}:{line} lazy relative import has no dual-mode guard: "
        "wrap it in try/except (ImportError, ValueError) with the "
        "server.* script-tier fallback, chained from the first failure"
    )


def test_allowlist_has_no_stale_entries():
    violating = {
        param.id
        for param in _rows()
        if param.values[2] == "violation"
    }
    stale = sorted(set(ALLOWLIST) - violating)
    assert not stale, f"stale allowlist entries (site fixed or moved): {stale}"


def test_dual_mode_ladder_chains_valueerror_like_importerror():
    def harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        harness(
            lambda: (_ for _ in ()).throw(ValueError("package tier")),
            lambda: (_ for _ in ()).throw(ImportError("script tier")),
        )
    assert isinstance(excinfo.value.__cause__, ValueError)
