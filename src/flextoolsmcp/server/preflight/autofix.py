#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Safe auto-fix engine of the shared preflight module (issue #46).

Pure functions: each takes code (and issues) and returns patched code plus fix
records, or None. The loop that decides WHEN to fix lives in preflight()
(`__init__.py`); run_module only reads the report.
"""

import ast
from typing import Any, Dict, List, Optional

from ..validators import (
    _collect_all_imported_names,
    certify_script_readonly,
    detect_invalid_project_chains,
)
from . import helpers


AUTO_FIX_CAP = 5  # Maximum auto-fixes per run before falling back to rejection


def _replace_once_in_line(
    line: str,
    needle: str,
    replacement: str,
    col_offset: Optional[int] = None,
) -> Optional[str]:
    """Replace one occurrence of *needle* in *line*.

    When *col_offset* is set (0-based, as in AST), replace the occurrence that
    starts at that column, or the one whose span contains *col_offset*. Without
    a column, replace the first occurrence (legacy path for line-scoped
    *found_at* strings from regex casting detection).
    """
    if not needle:
        return None
    if col_offset is not None:
        if col_offset >= 0 and line[col_offset : col_offset + len(needle)] == needle:
            return line[:col_offset] + replacement + line[col_offset + len(needle) :]
        # AST col_offset points at the start of the enclosing expression
        # (e.g. the receiver of ``obj.TypoAttr``), not at the needle itself,
        # so take the first occurrence at or after that column.
        idx = line.find(needle, col_offset)
        if idx < 0:
            return None
        return line[:idx] + replacement + line[idx + len(needle) :]
    idx = line.find(needle)
    if idx < 0:
        return None
    return line[:idx] + replacement + line[idx + len(needle) :]


def try_auto_fix_casting(
    code: str,
    issues: List[Dict[str, Any]],
    api_idx: Any,
    code_tree: Optional[ast.AST],
) -> Optional[Dict[str, Any]]:
    """Attempt safe casting rewrites when all safety conditions are met.

    Domain safety rules (HARD -- do not relax):
    - cast_interface must be non-null and unambiguous (exactly one target).
    - severity must be "error".
    - rewrite must be non-null.
    - Cap at AUTO_FIX_CAP total fixes.

    Returns a dict with:
      - patched_code: str  (the rewritten source)
      - fixes: list of fix records
    Or None if any condition is not met (caller falls back to rejection).
    """
    fixable = [
        i for i in issues
        if i.get("severity") == "error"
        and i.get("cast_interface") and isinstance(i.get("cast_interface"), str)
        and i.get("rewrite")
        and i.get("line") is not None
    ]
    # ALL fixable issues must qualify; if any error-severity issue is not
    # fixable (null rewrite / ambiguous target), fall back to full rejection.
    error_issues = [i for i in issues if i.get("severity") == "error"]
    if len(fixable) != len(error_issues):
        return None
    if not fixable:
        return None
    if len(fixable) > AUTO_FIX_CAP:
        return None

    # Apply fixes BOTTOM-UP (highest line number first) to preserve offsets.
    fixable_sorted = sorted(fixable, key=lambda i: i["line"], reverse=True)
    lines = code.splitlines(keepends=True)
    fix_records = []

    # Guard: detect two issues sharing the same (line, found_at) -- applying
    # the second replace() would operate on already-patched text, producing a
    # silent mis-patch.  Reject the entire batch when a collision is found.
    _seen_line_found_at: set = set()
    for issue in fixable_sorted:
        _key = (issue["line"], issue.get("found_at") or issue.get("property"))
        if _key in _seen_line_found_at:
            return None  # Collision: two issues share (line, found_at) -> bail
        _seen_line_found_at.add(_key)

    for issue in fixable_sorted:
        line_idx = issue["line"] - 1  # AST line numbers are 1-based
        if line_idx < 0 or line_idx >= len(lines):
            return None  # Line out of range -> bail
        orig_line = lines[line_idx]
        found_at = issue.get("found_at") or issue.get("property")
        rewrite = issue["rewrite"]
        if not found_at or found_at not in orig_line:
            return None  # Can't locate the expression -> bail
        new_line = _replace_once_in_line(
            orig_line,
            found_at,
            rewrite,
            issue.get("col_offset"),
        )
        if not new_line or new_line == orig_line:
            return None  # Replace was a no-op or mismatch -> bail
        lines[line_idx] = new_line
        fix_records.append({
            "kind": "casting",
            "line": issue["line"],
            "original": found_at,
            "replacement": rewrite,
            "cast_interface": issue["cast_interface"],
        })

    patched = "".join(lines)

    # Prepend deduplicated imports.
    imports_needed: List[str] = []
    seen_imports: set = set()
    for issue in fixable:
        for imp in (issue.get("imports_needed") or []):
            if imp not in seen_imports:
                seen_imports.add(imp)
                imports_needed.append(imp)

    prepended_import_lines = 0
    if imports_needed:
        existing = _collect_all_imported_names(patched) or set()
        new_imports = []
        for imp_stmt in imports_needed:
            # Extract the imported name from "from X import Y"
            parts = imp_stmt.split()
            imported_name = parts[-1] if parts else ""
            if imported_name and imported_name not in existing:
                new_imports.append(imp_stmt)
        if new_imports:
            patched = "\n".join(new_imports) + "\n" + patched
            prepended_import_lines = len(new_imports)

    return {
        "patched_code": patched,
        "fixes": fix_records,
        "prepended_import_lines": prepended_import_lines,
    }


def typo_fix_guarded_mutations(
    patched_code: str,
    api_idx: Any,
    fix_records: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Mutating calls that typo fixes introduced inside a write guard (#497 P2-3).

    Read-only auto-fix may rename an unknown stub to a real mutating method
    that sits under ``if modifyAllowed:``. That is allowed for LCM safety but
    the user must review the corrected name before copying it into source.
    """
    typo_keys = {
        (rec["line"], rec["replacement"])
        for rec in fix_records
        if rec.get("kind") == "typo" and rec.get("line") and rec.get("replacement")
    }
    if not typo_keys:
        return []
    try:
        tree = ast.parse(patched_code)
        cert = certify_script_readonly(patched_code, api_idx, tree)
    except Exception:
        return []
    guarded: List[Dict[str, Any]] = []
    for m in cert.get("protected_calls") or []:
        if not m.get("is_mutating"):
            continue
        if (m.get("line"), m.get("method")) in typo_keys:
            guarded.append(m)
    return guarded


def typo_fix_introduces_unprotected_write(patched_code: str, api_idx: Any) -> bool:
    """True when a typo-patched script has an unguarded mutating call.

    Issue #306 follow-up: the typo auto-fix (#46) runs AFTER the
    unprotected_writes gate, so rewriting a MovUp typo on `project.Senses` to
    the inherited, mutating MoveUp would skip the write gate entirely. The
    original script passed that gate (the unknown name was not counted as a
    write), so any unprotected mutation in the patch was introduced by the
    patch: decline it and let the call be reported as unknown_method with
    MoveUp as the did-you-mean -- the same answer the aliased form gets.

    Scope note: this checks whether the WHOLE patched script has any
    unprotected mutation, not only a newly introduced one. That is
    deliberately conservative: the original already passed the write gate, so
    it can only decline too much, never too little. A newly introduced
    mutation that is guarded (protected) is allowed.
    """
    try:
        cert = certify_script_readonly(patched_code, api_idx, ast.parse(patched_code))
    except Exception:
        return True  # cannot certify the patch -> do not apply it
    return any(
        m.get("is_mutating") and not m.get("protected")
        for m in cert.get("mutating_calls", [])
    )


def try_auto_fix_typos(
    code: str,
    issues: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Attempt safe typo correction when all safety conditions are met.

    Domain safety rules (HARD -- do not relax):
    - match_ratio >= 0.9
    - Exactly ONE did_you_mean candidate.
    - lineno must be present in the issue dict.
    - Cap at AUTO_FIX_CAP total fixes.

    Returns a dict with:
      - patched_code: str
      - fixes: list of fix records
    Or None if any condition is not met (caller falls back to rejection).
    """
    fixable = [
        i for i in issues
        if i.get("match_ratio", 0.0) >= 0.9
        and len(i.get("did_you_mean") or []) == 1
        and i.get("lineno") is not None
        and i.get("typo_attr")
    ]
    # ALL issues must be fixable; partial fix = full rejection
    if len(fixable) != len(issues):
        return None
    if not fixable:
        return None
    if len(fixable) > AUTO_FIX_CAP:
        return None

    # Apply BOTTOM-UP by line number.
    fixable_sorted = sorted(fixable, key=lambda i: i["lineno"], reverse=True)
    lines = code.splitlines(keepends=True)
    fix_records = []

    _seen_typo_sites: set = set()
    for issue in fixable_sorted:
        site_key = (issue["lineno"], issue.get("col_offset"), issue["typo_attr"])
        if site_key in _seen_typo_sites:
            return None
        _seen_typo_sites.add(site_key)

    for issue in fixable_sorted:
        line_idx = issue["lineno"] - 1
        if line_idx < 0 or line_idx >= len(lines):
            return None
        orig_line = lines[line_idx]
        typo = issue["typo_attr"]
        correction = issue["did_you_mean"][0]
        if typo not in orig_line:
            return None
        new_line = _replace_once_in_line(
            orig_line,
            typo,
            correction,
            issue.get("col_offset"),
        )
        if not new_line or new_line == orig_line:
            return None
        lines[line_idx] = new_line
        fix_records.append({
            "kind": "typo",
            "line": issue["lineno"],
            "col": issue.get("col_offset"),
            "original": typo,
            "replacement": correction,
            "match_ratio": issue["match_ratio"],
        })

    patched = "".join(lines)
    return {"patched_code": patched, "fixes": fix_records}


def build_auto_fix_note(
    fix_records: List[Dict[str, Any]],
    source_hint: str = "<submitted code>",
    guarded_mutations: Optional[List[Dict[str, Any]]] = None,
    *,
    prepended_import_lines: int = 0,
) -> str:
    """Build an actionable note referencing each fix by kind and line number.

    IMPORTANT: Always warn the user to update their SOURCE FILE -- only the
    executed copy was patched in memory.

    When casting auto-fix prepends import lines, line numbers in this note still
    refer to the submitted source; the in-memory executed copy has extra lines
    at the top (before any module docstring).
    """
    lines_out = [
        f"[AUTO-FIX] {len(fix_records)} safe rewrite(s) were applied to the "
        f"in-memory copy of your code before execution:",
        "",
    ]
    for rec in fix_records:
        kind = rec.get("kind", "fix")
        line_no = rec.get("line", "?")
        orig = rec.get("original", "?")
        replacement = rec.get("replacement", "?")
        if kind == "casting":
            lines_out.append(
                f"  Line {line_no} [CASTING]: '{orig}' -> '{replacement}' "
                f"(cast to {rec.get('cast_interface', '?')})"
            )
        elif kind == "typo":
            ratio_pct = int(rec.get("match_ratio", 0) * 100)
            lines_out.append(
                f"  Line {line_no} [TYPO]: '{orig}' -> '{replacement}' "
                f"({ratio_pct}% match)"
            )
        else:
            lines_out.append(f"  Line {line_no} [{kind.upper()}]: '{orig}' -> '{replacement}'")

    if guarded_mutations:
        lines_out.extend([
            "",
            "[WRITE GUARD] A typo fix renamed a call to a mutating API inside "
            "`if modifyAllowed:` (or another write guard). The read-only run is "
            "safe, but copying this into your source enables writes when "
            "modifyAllowed is True — review the corrected name before editing:",
        ])
        for m in guarded_mutations:
            cls = m.get("class", "?")
            meth = m.get("method", "?")
            line_no = m.get("line", "?")
            lines_out.append(f"  Line {line_no}: {cls}.{meth}()")

    lines_out.extend([
        "",
        "[ACTION REQUIRED] The fixes were applied only to the executed copy.",
        f"  Source: {source_hint}",
        "  Update your source file at the line numbers listed above or you will",
        "  see this auto-fix note every time you run this code.",
    ])
    if prepended_import_lines:
        n = prepended_import_lines
        line_word = "line" if n == 1 else "lines"
        lines_out.extend([
            f"  Note: {n} import {line_word} were prepended to the executed copy only.",
            "  Line numbers above match your submitted source, not the in-memory script.",
            "  Add the same import(s) near the top of your source file (typically above",
            "  your code, before any module docstring if you use one).",
        ])
    lines_out.extend([
        "  Auto-fix applies to read-only runs only: a write_enabled=True run is rejected",
        "  until the source is edited.",
    ])
    return "\n".join(lines_out)


def describe_fixes(fix_records: List[Dict[str, Any]]) -> str:
    """One-line, validate_only-facing description of the fixes (names each one).

    Used for the "would auto-fix: ..." note of a read-only validate_only run.
    """
    parts = []
    for rec in fix_records:
        kind = rec.get("kind", "fix")
        line_no = rec.get("line", "?")
        orig = rec.get("original", "?")
        replacement = rec.get("replacement", "?")
        if kind == "casting":
            parts.append(
                f"line {line_no} [casting] '{orig}' -> '{replacement}' "
                f"(cast to {rec.get('cast_interface', '?')})"
            )
        elif kind == "typo":
            ratio_pct = int(rec.get("match_ratio", 0) * 100)
            parts.append(
                f"line {line_no} [typo] '{orig}' -> '{replacement}' ({ratio_pct}% match)"
            )
        else:
            parts.append(f"line {line_no} [{kind}] '{orig}' -> '{replacement}'")
    return (
        "would auto-fix: " + "; ".join(parts)
        + " (read-only runs only; a write_enabled=True run is rejected"
        + " until the source is edited)"
    )


def validate_patched_code(
    patched_code: str,
    api_idx: Any,
    casting_index: Any,
) -> bool:
    """Re-parse and re-run casting + invalid-chain checks on patched code.

    Returns True only if the patched code:
    1. Parses cleanly (no SyntaxError).
    2. Passes ``detect_casting_needs`` (via ``detect_casting_needs_compat``)
       with zero casting issues.
    3. Passes ``detect_invalid_project_chains`` with no invalid chain issues.

    Any failure returns False (caller falls back to original rejection payload).
    """
    try:
        patched_tree = ast.parse(patched_code)
    except SyntaxError:
        return False

    # Re-run casting check on patched code. Issue #121: give it api_idx too
    # (via the compat wrapper) so an auto-fix that still leaves a Rule
    # A/B-detectable polymorphic-dataflow issue behind is caught here,
    # instead of only by the caller's OWN post-fix re-check.
    patched_casting = helpers.detect_casting_needs_compat(patched_code, casting_index, patched_tree, api_idx)
    if patched_casting.get("has_casting_issues"):
        return False

    # Re-run typo check on patched code
    patched_typo = detect_invalid_project_chains(patched_tree, api_idx)
    if patched_typo.get("has_invalid"):
        return False

    return True
