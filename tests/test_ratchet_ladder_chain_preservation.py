#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Class-wide ratchet: multi-tier import ladders preserve the full chain.

Principle: when every tier of a dual/triple-mode import ladder fails,
the raised exception's ``__cause__`` chain must reach *every* tier, in
order -- final -> middle -> first. Two shapes broke it and kept
arriving as slices (#981/#983/#985/#987):

- inline triple ladders ending ``raise third_exc from second_exc``:
  ``second_exc.__cause__`` was never set, so the package (first) tier
  vanished from the chain;
- helper ladders (``_import_with_fallback`` / ``_dual_import_fallback``)
  ending ``raise second_exc from first_exc``: when the fallback is a
  nested helper, its exception already chains final->middle, and
  ``raise ... from first_exc`` *replaces* that cause, dropping the
  middle tier.

The ladder fences (relative / inner-tier / outer-handler / bare-branch)
enumerate tier *reachability* (which exceptions fall through); none
checked chain *completeness* at the final raise.

Rows are enumerated from source by AST over ``src/`` and ``scripts/``:
every final raise inside >=3 nested import-tier handlers, and every
primary/fallback helper definition. Inline rows comply by grafting
``<middle>.__cause__ = <first>`` before the final raise (or an
equivalent chained re-raise of the middle tier from the first);
helper rows comply by grafting the first tier at the tail of the
fallback exception's existing chain instead of overwriting its cause.

Sibling seam decided out: a two-tier ladder nested inside an unrelated
handler (e.g. catalog.py's logger import inside ``except Exception``)
-- the outer exception is context, not a ladder tier, and the ladder's
own two tiers already chain completely.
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

_HELPER_NAMES = {"_import_with_fallback", "_dual_import_fallback"}


def _is_import_try(node: ast.Try) -> bool:
    return any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in node.body)


def _grafts_first_tier(handler_body: list[ast.stmt], middle: str, first: str) -> bool:
    """True if the handler body links ``middle``'s cause to ``first``."""
    for node in handler_body:
        for sub in ast.walk(node):
            # <middle>.__cause__ = <first>
            if (
                isinstance(sub, ast.Assign)
                and isinstance(sub.value, ast.Name)
                and sub.value.id == first
                and any(
                    isinstance(t, ast.Attribute)
                    and t.attr == "__cause__"
                    and isinstance(t.value, ast.Name)
                    and t.value.id == middle
                    for t in sub.targets
                )
            ):
                return True
            # try: raise <middle> from <first> / except ... as chained: ...
            if (
                isinstance(sub, ast.Raise)
                and isinstance(sub.exc, ast.Name)
                and sub.exc.id == middle
                and isinstance(sub.cause, ast.Name)
                and sub.cause.id == first
            ):
                return True
    return False


def _inline_sites() -> list[tuple[str, int, bool]]:
    """(relative path, line, compliant) per >=3-tier final raise."""
    sites = []
    for root in ROOTS:
        for path in sorted(root.rglob("*.py")):
            if "templates" in path.parts:
                continue  # shipped user templates, not dual-mode modules
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            rel = str(path.relative_to(REPO))

            def visit(node: ast.AST, stack: list[str], handler_body, rel: str = rel) -> None:
                if isinstance(node, ast.Try):
                    for n in node.body:
                        visit(n, stack, handler_body)
                    for h in node.handlers:
                        tier = _is_import_try(node) and h.name
                        for n in h.body:
                            visit(
                                n,
                                stack + [h.name] if tier else stack,
                                h.body if tier else handler_body,
                            )
                    for n in node.orelse + node.finalbody:
                        visit(n, stack, handler_body)
                    return
                if (
                    isinstance(node, ast.Raise)
                    and isinstance(node.cause, ast.Name)
                    and len(stack) >= 3
                    and node.cause.id == stack[-2]
                ):
                    compliant = _grafts_first_tier(
                        handler_body or [], stack[-2], stack[-3]
                    )
                    sites.append((rel, node.lineno, compliant))
                for n in ast.iter_child_nodes(node):
                    visit(n, stack, handler_body)

            visit(tree, [], None)
    return sites


def _helper_sites() -> list[tuple[str, int, bool]]:
    """(relative path, line, compliant) per primary/fallback helper def."""
    sites = []
    for root in ROOTS:
        for path in sorted(root.rglob("*.py")):
            if "templates" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            rel = str(path.relative_to(REPO))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in _HELPER_NAMES:
                    grafts = any(
                        isinstance(sub, ast.Assign)
                        and any(
                            isinstance(t, ast.Attribute) and t.attr == "__cause__"
                            for t in sub.targets
                        )
                        for sub in ast.walk(node)
                    )
                    sites.append((rel, node.lineno, grafts))
    return sites


_INLINE = _inline_sites()
_HELPERS = _helper_sites()


@pytest.mark.parametrize(
    "rel,line,compliant", _INLINE, ids=[f"{r}:{n}" for r, n, _ in _INLINE]
)
def test_triple_ladder_preserves_first_tier(rel, line, compliant):
    if f"{rel}:{line}" in ALLOWLIST:
        pytest.skip(ALLOWLIST[f"{rel}:{line}"])
    assert compliant, (
        f"{rel}:{line} final raise drops the first tier from __cause__; "
        "graft <middle>.__cause__ = <first> before raising"
    )


@pytest.mark.parametrize(
    "rel,line,compliant", _HELPERS, ids=[f"{r}:{n}" for r, n, _ in _HELPERS]
)
def test_helper_ladder_grafts_instead_of_overwriting_cause(rel, line, compliant):
    if f"{rel}:{line}" in ALLOWLIST:
        pytest.skip(ALLOWLIST[f"{rel}:{line}"])
    assert compliant, (
        f"{rel}:{line} helper must graft the first tier at the tail of "
        "the fallback chain, not `raise second from first` over it"
    )


def test_allowlist_has_no_stale_entries():
    violating = {
        f"{rel}:{line}" for rel, line, ok in _INLINE + _HELPERS if not ok
    }
    stale = sorted(set(ALLOWLIST) - violating)
    assert not stale, f"allowlist entries no longer violating (remove): {stale}"


def _chain(exc: BaseException) -> list[str]:
    out, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        out.append(str(exc))
        exc = exc.__cause__
    return out


def test_nested_import_with_fallback_preserves_all_three_tiers():
    from flextoolsmcp.server.handlers import _import_helper as ih

    def fail(msg, exc_type=ImportError):
        def _raise():
            raise exc_type(msg)

        return _raise

    with pytest.raises(ValueError) as excinfo:
        ih._import_with_fallback(
            fail("package tier", ValueError),
            lambda: ih._import_with_fallback(
                fail("script tier"),
                fail("server tier", ValueError),
                primary_exceptions=ih._PACKAGE_IMPORT_EXCEPTIONS,
            ),
            primary_exceptions=ih._PACKAGE_IMPORT_EXCEPTIONS,
        )
    assert _chain(excinfo.value) == ["server tier", "script tier", "package tier"]


def test_dual_import_fallback_preserves_all_three_tiers():
    from flextoolsmcp.server import dispatch

    def fail(msg):
        def _raise():
            raise ValueError(msg)

        return _raise

    with pytest.raises(ValueError) as excinfo:
        dispatch._dual_import_fallback(
            fail("package tier"),
            lambda: dispatch._dual_import_fallback(
                fail("script tier"), fail("server tier")
            ),
        )
    assert _chain(excinfo.value) == ["server tier", "script tier", "package tier"]
