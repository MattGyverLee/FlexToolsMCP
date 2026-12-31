#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Class-wide ratchet: outer handlers around import ladders catch ValueError.

Dual-mode modules import through a ladder (package tier, then script
tier). The package tier catches ``(ImportError, ValueError)`` -- see
``test_ratchet_relative_import_ladders.py`` -- but a ``ValueError`` can
still leak past the ladder from the script tier on a broken layout.
The *outer* handler wrapping the ladder must therefore treat
``ValueError`` exactly as it treats ``ImportError``:

- degrade sites (``except ImportError: <fallback>``) must catch
  ``(ImportError, ValueError)``, or the leak crashes a fail-open path;
- re-raise sites (``except ImportError: raise`` before a fail-open
  ``except Exception``) must re-raise ``(ImportError, ValueError)``,
  or the leak is silently swallowed as a runtime failure;
- fail-open sites with only ``except Exception`` must add an explicit
  ``except (ImportError, ValueError): raise`` before it, so an
  import-layout failure surfaces instead of masquerading as a
  runtime degrade -- unless the site documents a never-crash
  contract covering import failures too (ALLOWLIST below).

Rows are enumerated from source by AST: every ``try`` whose body
contains a ladder (a nested try importing relatively, or from
``flextoolsmcp.*`` with a script-tier fallback), a call to a ladder
helper (``_import_*`` / ``safe_import`` / ``_dual_import*``), or a
script-tier ``else``-branch optional import. This replaces the
per-module outer-handler slice tests filed one site at a time
(#911-#935).
"""

import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"

# Sites whose documented contract is never-crash *including* import
# failures, as "relative/path.py:TRY_LINE": reason. An entry whose
# site is gone or no longer violates the rule is stale and fails
# test_allowlist_has_no_stale_entries, so exemptions cannot rot.
ALLOWLIST: dict[str, str] = {
    "src/flextoolsmcp/server/filing/filer.py:118": (
        "probe_filing_surface is documented 'Never raises'; a dead "
        "probe reports load_failed, import failures included"
    ),
    "src/flextoolsmcp/server/handlers/execution.py:1574": (
        "CP3 lock diagnosis must never turn a lock error into a "
        "crash; any failure -- import, probe, diagnosis -- degrades "
        "to the generic hint"
    ),
    "src/flextoolsmcp/server/handlers/execution.py:2413": (
        "active writing-system read is best-effort; a failed read "
        "only defers to the runtime guard"
    ),
    "src/flextoolsmcp/server/handlers/execution.py:2577": (
        "validate_only project_lock probe is a read-only preflight "
        "report, never allowed to crash on a probe failure"
    ),
    "src/flextoolsmcp/server/handlers/parse/common.py:497": (
        "_probe_access is documented 'Never fails the comparison'; "
        "an unknown access state is not a failure"
    ),
    "src/flextoolsmcp/server/handlers/parse/filing.py:713": (
        "confirmed-pass probe under the short turn: the outer try "
        "only converts ArtifactInsideProject and releases the turn in "
        "finally; a dual-mode ladder failure inside must propagate, "
        "not degrade"
    ),
    "src/flextoolsmcp/server.py:521": (
        "index JSON load failure is logged and the library serves "
        "unloaded; the cache-clear import is part of that load"
    ),
    "src/flextoolsmcp/server.py:1279": (
        "parse telemetry is wrapped so a bug in it can never "
        "surface as a tool-call failure"
    ),
    "src/flextoolsmcp/server.py:1554": (
        "project .env load must never block startup"
    ),
    "src/flextoolsmcp/server.py:1616": (
        "backup-store startup prune is best-effort; never blocks "
        "startup"
    ),
    "src/flextoolsmcp/server.py:1635": (
        "filing-run startup sweep is log-only; never blocks startup"
    ),
}

_HELPER = re.compile(r"^(_import_|safe_import|_dual_import)")


def _handler_names(handler: ast.ExceptHandler) -> set[str]:
    if handler.type is None:  # bare except: catches everything
        return {"BaseException"}
    if isinstance(handler.type, ast.Tuple):
        return {getattr(elt, "id", ast.unparse(elt)) for elt in handler.type.elts}
    return {getattr(handler.type, "id", ast.unparse(handler.type))}


def _is_ladder(node: ast.AST) -> bool:
    if not isinstance(node, ast.Try):
        return False
    imports = [s for s in node.body if isinstance(s, ast.ImportFrom)]
    dual = any(s.level >= 1 for s in imports) or any(
        (s.module or "").startswith("flextoolsmcp") for s in imports
    )
    return dual and any(
        _handler_names(h) & {"ImportError", "ModuleNotFoundError", "ValueError"}
        for h in node.handlers
    )


def _outer_sites() -> list[tuple[str, int, list[set[str]]]]:
    """(relative path, try line, handler name-sets in order) per outer site."""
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
            body = ast.Module(body=node.body, type_ignores=[])
            has_ladder = any(
                n is not node and _is_ladder(n) for n in ast.walk(body)
            )
            has_helper = any(
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and _HELPER.match(n.func.id)
                for n in ast.walk(body)
            )
            parent = parents.get(node)
            script_else = (
                isinstance(parent, ast.If)
                and node in parent.orelse
                and len(node.body) == 1
                and isinstance(node.body[0], (ast.Import, ast.ImportFrom))
            )
            if has_ladder or has_helper or script_else:
                sites.append(
                    (
                        path.relative_to(REPO).as_posix(),
                        node.lineno,
                        [_handler_names(h) for h in node.handlers],
                    )
                )
    return sites


_SITES = _outer_sites()


def _violates(handler_sets: list[set[str]]) -> bool:
    """True unless an explicit (ImportError, ValueError) handler exists
    before any broad Exception handler."""
    for names in handler_sets:
        if {"ImportError", "ValueError"} <= names:
            return False
        if names & {"Exception", "BaseException"}:
            return True
    return True


@pytest.mark.parametrize(
    "path,line,handler_sets",
    _SITES,
    ids=[f"{path}:{line}" for path, line, _ in _SITES],
)
def test_outer_handler_treats_valueerror_like_importerror(
    path, line, handler_sets
):
    site = f"{path}:{line}"
    if site in ALLOWLIST:
        pytest.skip(f"allowlisted: {ALLOWLIST[site]}")
    assert not _violates(handler_sets), (
        f"{site} wraps an import ladder but its handlers "
        f"{[sorted(s) for s in handler_sets]} do not treat ValueError "
        "like ImportError: a script-tier ValueError either leaks past "
        "a fail-open degrade or is swallowed by a fail-open Exception "
        "handler. Add '(ImportError, ValueError)' to the outer "
        "handler (degrade or re-raise, matching the site's contract), "
        "or add the site to ALLOWLIST in this file with the "
        "documented never-crash reason."
    )


def test_allowlist_has_no_stale_entries():
    violating = {
        f"{path}:{line}"
        for path, line, handler_sets in _SITES
        if _violates(handler_sets)
    }
    stale = sorted(set(ALLOWLIST) - violating)
    assert not stale, (
        f"stale ALLOWLIST entries (site fixed, moved, or gone): "
        f"{stale}; remove them from ALLOWLIST in this file"
    )
