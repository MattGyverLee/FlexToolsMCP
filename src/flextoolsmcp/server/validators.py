#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Validation and detection functions for FlexToolsMCP.

Provides checks for code structure, safety, and correctness:
- Detect CUD operations (Create/Update/Delete)
- Detect module structure validity
- Check output mechanisms
- Detect errors and undefined variables
- Validate project context
"""

import io
import logging
import re
import ast
import textwrap
import tokenize
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Set, Optional, Any, Sequence, Tuple, TypeGuard, Union

try:
    from .constants import (
        KNOWN_OPERATIONS,
        NOT_CMPOSSIBILITY_NAME_COLLISION,
        NOT_CMPOSSIBILITY_PROVENANCE_ATTRS,
        PROJECT_ACCESSOR_ALIASES,
        PROJECT_RAW_HANDLE_ALIASES,
        not_cmpossibility_type_for_provenance_attr,
        not_cmpossibility_type_for_receiver_name,
        not_cmpossibility_warning,
    )
except (ImportError, ValueError) as _dual_first_exc:
    try:
        from server.constants import (
            KNOWN_OPERATIONS,
            NOT_CMPOSSIBILITY_NAME_COLLISION,
            NOT_CMPOSSIBILITY_PROVENANCE_ATTRS,
            PROJECT_ACCESSOR_ALIASES,
            PROJECT_RAW_HANDLE_ALIASES,
            not_cmpossibility_type_for_provenance_attr,
            not_cmpossibility_type_for_receiver_name,
            not_cmpossibility_warning,
        )
    except (ImportError, ValueError) as _dual_second_exc:
        raise _dual_second_exc from _dual_first_exc


_logger = logging.getLogger(__name__)

# Prefer index-resolved labels over liblcm pattern names (#493).
_UNPROTECTED_MUTATION_SOURCE_RANK = {
    "index": 50,
    "unresolved_receiver": 45,
    "unknown": 40,
    "liblcm": 10,
}


def _flexicon_mutation_label(entry: dict) -> str:
    return f"{entry['class']}.{entry['method']}()"


def _liblcm_mutation_label(entry: dict) -> str:
    method = entry.get("method") or ""
    if method.endswith("()"):
        return method
    return f"{method}()"


def merge_unprotected_mutations(
    flexicon_mutating: List[dict],
    unprotected_liblcm: List[dict],
) -> List[dict]:
    """Merge gating detectors to one record per call site (#493)."""
    merged: Dict[tuple, dict] = {}
    flexicon_lines: Set[int] = set()

    for entry in flexicon_mutating:
        if not entry.get("is_mutating"):
            continue
        line = entry.get("line")
        method = entry.get("method") or ""
        col = entry.get("col")
        key: tuple = (line, col, method) if col is not None else (line, method)
        rank = _UNPROTECTED_MUTATION_SOURCE_RANK.get(entry.get("source", "index"), 20)
        candidate = {
            "label": _flexicon_mutation_label(entry),
            "line": line,
            "col": col,
            "method": method,
            "sources": [entry.get("source", "index")],
            "rank": rank,
        }
        if line is not None:
            flexicon_lines.add(line)
        existing = merged.get(key)
        if existing is None or candidate["rank"] > existing["rank"]:
            merged[key] = candidate
        else:
            existing["sources"].extend(candidate["sources"])

    for entry in unprotected_liblcm:
        line = entry.get("line")
        method = (entry.get("method") or "").rstrip("()")
        absorbed = False
        if line in flexicon_lines:
            for rec in merged.values():
                if rec.get("line") == line:
                    if "liblcm" not in rec["sources"]:
                        rec["sources"].append("liblcm")
                    absorbed = True
                    break
        if absorbed:
            continue
        col = entry.get("col")
        key = (line, col, method) if col is not None else (line, method)
        candidate = {
            "label": _liblcm_mutation_label(entry),
            "line": line,
            "col": col,
            "method": method,
            "sources": ["liblcm"],
            "rank": _UNPROTECTED_MUTATION_SOURCE_RANK["liblcm"],
        }
        existing = merged.get(key)
        if existing is None or candidate["rank"] > existing["rank"]:
            merged[key] = candidate
        else:
            existing["sources"].extend(candidate["sources"])

    out = list(merged.values())
    out.sort(
        key=lambda r: (
            r.get("line") if r.get("line") is not None else 10**9,
            r.get("col") if r.get("col") is not None else 0,
        )
    )
    return out


def unprotected_mutation_labels(cert: dict) -> List[str]:
    """Display labels for the authoritative unprotected-mutation list (#493)."""
    records = cert.get("unprotected_mutations")
    if records is None:
        records = merge_unprotected_mutations(
            cert.get("mutating_calls") or [],
            cert.get("unprotected_liblcm_calls") or [],
        )
    return [r["label"] for r in records]


# ============================================================
# Module-level compiled patterns (avoid recompilation)
# ============================================================

LCM_COLLECTION_NAMES = (
    "AnalysesOC", "SensesOS", "MorphBundlesOS", "MeaningsOC", "EntriesOC",
    "SubentriesOS", "AllomorphsOS", "ExamplesOS", "ReversalEntriesOC",
    "EvaluationsRC", "PossibilitiesOS", "SubPossibilitiesOS",
    "PronunciationsOS", "LexEntryRefsOS", "ComponentLexemesRS"
)

# Issue #351: receiver-name prefix guard for patterns such as `entry` or
# `sense`. No structural boundary separates a compound receiver from an
# English word -- `subsense`, `subentry` and `lexentry` are real FLEx
# receivers, `nonsense` and `compose` are not -- so the keyword may still sit
# anywhere inside the identifier (the fail-closed direction). Only these
# exact whole words, which cannot be an LCM object's name in practice, are
# skipped. The identifier must start at `\b` so the excluded word is matched
# whole, then `\w*?` re-admits any prefix (`new_`, `sub`, `lex`, `self._`).
_RECEIVER_NOT_ENGLISH_WORDS = (
    "nonsense", "compose", "composes", "position", "positions", "purpose",
    "purposes", "suppose", "propose", "expose", "dispose", "impose",
    "oppose", "transpose", "deposit",
)
_RECEIVER_PREFIX_BOUNDARY = (
    r'\b(?!(?:' + '|'.join(_RECEIVER_NOT_ENGLISH_WORDS) + r')\b)\w*?'
)

# Compiled regex patterns for efficiency
_PATTERN_COMMENT = re.compile(r'#.*$', re.MULTILINE)
_PATTERN_CREATE = re.compile(r'\.Create\s*\(', re.IGNORECASE)
_PATTERN_CREATE_COLLECTION = re.compile(
    r'\.(' + '|'.join(LCM_COLLECTION_NAMES) + r')\s*\.\s*Add\s*\(', re.IGNORECASE
)
_PATTERN_CREATE_GENERIC = re.compile(
    _RECEIVER_PREFIX_BOUNDARY
    + r'(entry|sense|wordform|analysis|bundle|gloss)\w*\.\w+\.\s*Add\s*\(', re.IGNORECASE
)
_PATTERN_CREATE_PROJECT = re.compile(r'project\.\w+\.Create\w*\s*\(', re.IGNORECASE)
_PATTERN_INSERT_COLLECTION = re.compile(
    r'\.(' + '|'.join(LCM_COLLECTION_NAMES) + r')\s*\.\s*Insert\s*\(', re.IGNORECASE
)
_PATTERN_DELETE = re.compile(r'\.Delete\s*\(', re.IGNORECASE)
_PATTERN_DELETE_COLLECTION = re.compile(
    r'\.(' + '|'.join(LCM_COLLECTION_NAMES) + r')\s*\.\s*(Remove|Clear)\s*\(', re.IGNORECASE
)
_PATTERN_DELETE_PROJECT = re.compile(r'project\.\w+\.Delete\w*\s*\(', re.IGNORECASE)
_PATTERN_SET_STRING = re.compile(r'\.set_String\s*\(', re.IGNORECASE)
_PATTERN_SET_PROPERTY = re.compile(
    r'\.Set(Occurrences|Form|Gloss|Definition|Category|Analysis)\s*\(', re.IGNORECASE
)
_PATTERN_COPY_ALTERNATIVES = re.compile(r'\.CopyAlternatives\s*\(', re.IGNORECASE)
_PATTERN_PROPERTY_ASSIGNMENT = re.compile(
    _RECEIVER_PREFIX_BOUNDARY
    + r'(entry|sense|wordform|analysis|bundle|morph|gloss|allomorph|pos)\w*\s*\.\s*'
    r'(LexemeFormOA|MorphoSyntaxAnalysisRA|SenseRA|MsaRA|MorphRA|CategoryRA|'
    r'InflectionClassRA|EntryRefsOS|ComponentLexemesRS|PrimaryLexemesRS|'
    r'MorphTypeRA|Gloss|Definition|Form|LiteralMeaning|SummaryDefinition|'
    r'Bibliography|Etymology|Comment|Note)\s*=', re.IGNORECASE
)
_PATTERN_UPDATE_PROJECT = re.compile(
    r'project\.\w+\.(Set|Update|Modify|Change|Edit|Replace)\w*\s*\(', re.IGNORECASE
)
_PATTERN_APPROVAL = re.compile(r'\.(Approve|Reject|SetApprovalStatus)\s*\(', re.IGNORECASE)
_PATTERN_REPORT_INFO = re.compile(r'report\.(Info|Warning|Error|Blank|FileURL)\s*\(')
_PATTERN_REPORT_DIRECT = re.compile(r'report\s*\(')
_PATTERN_KNOWN_OPS = re.compile(r'\b(' + '|'.join(KNOWN_OPERATIONS) + r')\b')
_PATTERN_IMPORT_STMT = re.compile(r'from\s+\w+\s+import\s+([^#\n]+)')
_PATTERN_OPERATIONS_CALL = re.compile(r'(\w+Operations)\s*(?:\(\s*\w+\s*\))?\s*\.\s*(\w+)\s*\(')
# Generic `project.<Accessor>.<Method>(...)` idiom (issue #93 findings (a)/(d)
# and the CreateField escalation). <Accessor> is resolved against the index's
# access_path metadata at call time (Step 1c in certify_script_readonly), NOT
# hardcoded here -- this regex only locates candidate call sites; it does not
# itself decide what is mutating.
_PATTERN_PROJECT_ACCESSOR_CALL = re.compile(r'project\s*\.\s*(\w+)\s*\.\s*(\w+)\s*\(')

# Built-in variables (avoid recreating on every call)
_BUILTIN_NAMES = {
    "print", "len", "range", "list", "dict", "str", "int", "float", "bool",
    "True", "False", "None", "Exception", "ValueError", "TypeError",
    "for", "if", "else", "elif", "while", "def", "class",
    "project", "report", "modifyAllowed", "FLExProject"
}

# Line-aware mutation patterns (pre-compiled for efficiency).
# Each entry produces a per-line hit that can be cross-checked against
# protected ranges. Keep this set in sync with the line-blind patterns in
# detect_cud_operations() -- anything that gates execution MUST be here so
# `if modifyAllowed:` guards are honored.
# Tuple of (compiled_pattern, method_name, category)
_LIBLCM_MUTABLE_PATTERNS = [
    # Raw LCM cache mutations
    (re.compile(r'_cache\s*\.\s*CreateObject\s*\('), 'CreateObject', 'Create'),
    (re.compile(r'_cache\s*\.\s*DeleteObject\s*\('), 'DeleteObject', 'Delete'),
    (re.compile(r'_cache\s*\.\s*BeginNonUndoableTask\s*\('), 'BeginNonUndoableTask', 'BeginNonUndoableTask'),
    # Collection mutations (raw LCM)
    (re.compile(r'\.Add\s*\('), 'Add', 'Mutate'),
    (re.compile(r'\.Remove\s*\('), 'Remove', 'Mutate'),
    (re.compile(r'\.Clear\s*\('), 'Clear', 'Mutate'),
    (re.compile(r'\.MoveTo\s*\('), 'MoveTo', 'Reorder'),
    (re.compile(r'\.Insert\s*\('), 'Insert', 'Mutate'),
    # Flexicon facade-accessor mutations (project.<X>.Create/Delete/Set*(...)
    # and the same shapes on an attached facade) are appended below, built from
    # _FACADE_ACCESSOR_MUTABLE_TEMPLATES.
    # Raw LCM property setters / approval methods
    (re.compile(r'\.set_String\s*\('), 'set_String', 'Update'),
    (re.compile(r'\.CopyAlternatives\s*\('), 'CopyAlternatives', 'Update'),
    (re.compile(r'\.(?:Approve|Reject|SetApprovalStatus)\s*\('), 'Approve/Reject', 'Update'),
    # Raw LCM property setter methods (exact suffixes -- does not match Operations.SetLexemeForm)
    (re.compile(r'\.Set(?:Occurrences|Form|Gloss|Definition|Category|Analysis)\s*\('), 'Set*', 'Update'),
    # Raw LCM property assignments (entry.LexemeFormOA = ..., sense.Gloss = ..., etc.)
    (re.compile(
        _RECEIVER_PREFIX_BOUNDARY
        + r'(?:entry|sense|wordform|analysis|bundle|morph|gloss|allomorph|pos)\w*\s*\.\s*'
        r'(?:LexemeFormOA|MorphoSyntaxAnalysisRA|SenseRA|MsaRA|MorphRA|CategoryRA|'
        r'InflectionClassRA|EntryRefsOS|ComponentLexemesRS|PrimaryLexemesRS|'
        r'MorphTypeRA|Gloss|Definition|Form|LiteralMeaning|SummaryDefinition|'
        r'Bibliography|Etymology|Comment|Note)\s*=(?!=)',
        re.IGNORECASE
    ), 'property=', 'Update'),
]

# Flexicon facade-accessor mutations: `<facade>.<X>.Create/Delete/Set*(...)`.
# These are wrapper calls, but they still mutate the DB and must be guarded.
# Without them, project.LexEntry.Create(...) was caught only by the line-blind
# raw_lcm_patterns path and could not be certified-as-protected.
#
# Issue #130: the receiver is a TEMPLATE rather than the literal `project`, so
# the same three line-aware patterns can be rebuilt for any variable bound to a
# FLExProject. This is the index-INDEPENDENT half of the #130 fix. A missing API
# index is only a warning at gate 2 ("will be loaded on first API discovery"),
# so gate 4 can genuinely run with `api_index=None` -- and in that state the
# index lookup cannot see `fx.LexEntry.SetLexemeForm(...)` at all. These
# regexes are then the only thing still holding the write gate.
_FACADE_ACCESSOR_MUTABLE_TEMPLATES = [
    (r'{boundary}{receiver}\s*\.\s*\w+\s*\.\s*Create\w*\s*\(', 'Create', 'Create'),
    (r'{boundary}{receiver}\s*\.\s*\w+\s*\.\s*Delete\w*\s*\(', 'Delete', 'Delete'),
    (
        r'{boundary}{receiver}\s*\.\s*\w+\s*\.\s*(?:Set|Update|Modify|Change|Edit|Replace)\w*\s*\(',
        'Set/Update',
        'Update',
    ),
]


def _facade_accessor_mutable_patterns(receiver_name: str) -> List[tuple]:
    """Line-aware `<receiver>.<X>.<verb>(...)` patterns for one facade name.

    The reported method label keeps the receiver's own spelling
    (`project.*.Create`, `fx.*.Create`) so a row still points at the code the
    user actually wrote. `re` memoizes compiled patterns, so rebuilding these
    per call costs nothing measurable.
    """
    escaped = re.escape(receiver_name)
    # Issue #351: a resolved facade is one exact identifier, so `fx` must not
    # match inside `prefx`. The injected `project` keeps no left boundary on
    # purpose: `self._project`, `srcProject` and `old_project` are all
    # plausible FLExProject handles, and the gate fails closed.
    boundary = '' if receiver_name == 'project' else r'\b'
    return [
        (
            re.compile(
                template.format(boundary=boundary, receiver=escaped), re.IGNORECASE
            ),
            f'{receiver_name}.*.{label}',
            category,
        )
        for template, label, category in _FACADE_ACCESSOR_MUTABLE_TEMPLATES
    ]


# The injected `project` receiver is always in play, and keeps its historical
# `project.*.Create` / `project.*.Delete` / `project.*.Set/Update` labels.
_LIBLCM_MUTABLE_PATTERNS.extend(_facade_accessor_mutable_patterns("project"))


# ============================================================
# Utility functions (shared across validators)
# ============================================================

def _strip_comments(code: str) -> str:
    """Remove Python comments from code to avoid false positives in pattern matching."""
    return _PATTERN_COMMENT.sub('', code)


def _token_offset(code: str, line: int, col: int) -> int:
    """Convert 1-based (line, col) from ``tokenize`` into a byte offset."""
    if line < 1:
        return 0
    offset = 0
    for ln, content in enumerate(code.splitlines(keepends=True), 1):
        if ln == line:
            return offset + min(col, len(content))
        offset += len(content)
    return len(code)


def _mask_comments_and_strings(code: str) -> str:
    """Return ``code`` with comments and string literals replaced by spaces.

    Line and column positions are preserved so regex ``finditer`` line numbers
    still align with the original source. Unlike ``_strip_comments``, this
    respects ``#`` inside string literals and triple-quoted docstrings (issue
    #133).
    """
    if not code:
        return code
    masked = list(code)
    try:
        readline = io.StringIO(code).readline
        for tok_type, _tok_str, start, end, _ in tokenize.generate_tokens(readline):
            if tok_type not in (tokenize.COMMENT, tokenize.STRING):
                continue
            begin = _token_offset(code, start[0], start[1])
            finish = _token_offset(code, end[0], end[1])
            for idx in range(begin, min(finish, len(masked))):
                if masked[idx] not in "\n\r":
                    masked[idx] = " "
    except tokenize.TokenError:
        return _strip_comments(code)
    return "".join(masked)


def _code_for_pattern_scan(code: str) -> str:
    """Source text safe for regex scans that must ignore comments/strings."""
    return _mask_comments_and_strings(code)


def _is_line_protected(line_num: int, protected_ranges: List[tuple]) -> bool:
    """Check if a line number falls within any protected range."""
    return any(start <= line_num <= end for start, end in protected_ranges)


def _probe_casting_helpers_import() -> None:
    """Import casting_helpers in package or script mode (deferred-issues section 3)."""
    try:
        from ..casting_helpers import safe_get_property  # noqa: F401
    except (ImportError, ValueError) as first_exc:
        try:
            import casting_helpers  # noqa: F401
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc


def _probe_subprocess_helpers_import() -> None:
    """Import subprocess_helpers in package or script mode (deferred-issues section 3)."""
    try:
        from .subprocess_helpers import child_process_env  # noqa: F401
    except (ImportError, ValueError) as first_exc:
        try:
            from server.subprocess_helpers import child_process_env  # noqa: F401
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc


def validate_server_state() -> dict:
    """Validate that the server's own modules and state are properly initialized.

    This preflight check ensures the server itself is ready before attempting to
    execute user code. Catches import errors and uninitialized state that would
    otherwise cause confusing runtime errors.

    Returns:
        {
            "is_healthy": bool,
            "issues": list,  # List of (severity, message) tuples
            "missing_modules": list,  # Modules that failed to import
            "uninitialized_state": list,  # State variables that are None
        }
    """
    issues = []
    missing_modules = []
    uninitialized_state = []

    # Check that critical server modules can be imported
    critical_modules = [
        ("casting_helpers", "Casting helpers for polymorphic type handling", _probe_casting_helpers_import),
        ("subprocess_helpers", "Subprocess execution wrapper", _probe_subprocess_helpers_import),
    ]

    for module_name, description, probe in critical_modules:
        try:
            probe()
        except (ImportError, ValueError):
            missing_modules.append(module_name)
            issues.append((
                "error",
                f"Missing critical module: {module_name} ({description})"
            ))

    # Check that kernel state is initialized
    try:
        from .kernel import get_api_index, get_operations_logger, get_pattern_tracker
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from server.kernel import get_api_index, get_operations_logger, get_pattern_tracker
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc

    # Check API index
    api_index = get_api_index()
    if api_index is None:
        uninitialized_state.append("api_index")
        issues.append((
            "warning",
            "API index not yet loaded (will be loaded on first API discovery)"
        ))

    # Check operations logger
    operations_logger = get_operations_logger()
    if operations_logger is None:
        uninitialized_state.append("operations_logger")
        issues.append((
            "error",
            "Operations logger not initialized (required for logging)"
        ))

    # Check pattern tracker
    pattern_tracker = get_pattern_tracker()
    if pattern_tracker is None:
        uninitialized_state.append("pattern_tracker")
        issues.append((
            "warning",
            "Pattern tracker not initialized (pattern analysis will be unavailable)"
        ))

    # Issue #145: dropped the startup-lock-warnings block that used to live
    # here (it replayed the frozen api_index.startup_lock_warnings snapshot,
    # same as the flextools_health bug). validate_server_state() is a
    # preflight check of the server's own module/state initialization, run
    # on every code execution, not a lock diagnostic -- re-sweeping the
    # filesystem here on every run would add cost with no corresponding
    # value, since lock warnings are non-fatal (they don't affect
    # is_healthy) and stale locks are irrelevant to whether the server's
    # own state is ready to execute code. flextools_health (see
    # server/handlers/diagnostic_health.py) is the single, always-fresh
    # source of truth for lock warnings; keeping only one caller of
    # sweep_stale_locks() in the response path means the two can no longer
    # disagree.

    return {
        "is_healthy": len([i for i in issues if i[0] == "error"]) == 0,
        "issues": issues,
        "missing_modules": missing_modules,
        "uninitialized_state": uninitialized_state,
    }


def detect_cud_operations(code: str) -> dict:
    """Detect Create, Update, Delete operations in code that modify the FLEx database.

    Only detects actual Flexicon/LCM database modifications, not:
    - Local Python list operations (results.append(), etc.)
    - Variable assignments to local variables
    - Comments containing keywords

    Returns dict with:
      - is_cud: bool - whether CUD operations detected
      - operations: list - detected operation types
      - risks: list - specific risks identified
      - affected_types: list - data types that may be affected
    """
    operations = []
    risks = []
    affected = set()

    # Remove comments once for all pattern matching
    code_no_comments = _strip_comments(code)

    # === CREATE operations (actual database writes) ===
    # All patterns are pre-compiled at module level for efficiency
    create_patterns = [
        (_PATTERN_CREATE, 'Create()'),
        (_PATTERN_CREATE_COLLECTION, 'collection.Add()'),
        (_PATTERN_CREATE_GENERIC, 'Add()'),
        (_PATTERN_INSERT_COLLECTION, 'Insert()'),
        (_PATTERN_CREATE_PROJECT, 'project.*.Create()'),
    ]

    for pattern, label in create_patterns:
        if pattern.search(code_no_comments):
            operations.append(f"CREATE ({label})")
            risks.append("New data will be added to the database")
            break

    # === UPDATE operations (actual database writes) ===
    # All patterns are pre-compiled at module level for efficiency
    update_patterns = [
        (_PATTERN_SET_STRING, 'set_String()'),
        (_PATTERN_SET_PROPERTY, 'Set*()'),
        (_PATTERN_COPY_ALTERNATIVES, 'CopyAlternatives()'),
        (_PATTERN_PROPERTY_ASSIGNMENT, 'property assignment'),
        (_PATTERN_UPDATE_PROJECT, 'project.*.Set/Update()'),
        (_PATTERN_APPROVAL, 'approval change'),
    ]

    for pattern, label in update_patterns:
        if pattern.search(code_no_comments):
            operations.append(f"UPDATE ({label})")
            risks.append("Existing data will be modified")
            break

    # === DELETE operations (actual database writes) ===
    # All patterns are pre-compiled at module level for efficiency
    delete_patterns = [
        (_PATTERN_DELETE, 'Delete()'),
        (_PATTERN_DELETE_COLLECTION, 'collection.Remove/Clear()'),
        (_PATTERN_DELETE_PROJECT, 'project.*.Delete()'),
    ]

    for pattern, label in delete_patterns:
        if pattern.search(code_no_comments):
            operations.append(f"DELETE ({label})")
            risks.append("Data will be permanently removed")
            break

    # Identify affected data types (only if CUD operations detected)
    if operations:
        type_patterns = {
            r'\bentry\b': 'Lexicon entries',
            r'\bsense\b': 'Senses',
            r'\bexample\b': 'Example sentences',
            r'\bgloss\b': 'Glosses',
            r'\bdefinition\b': 'Definitions',
            r'\bpos\b': 'Parts of speech',
            r'\ballomorph\b': 'Allomorphs',
            r'\breversal\b': 'Reversal entries',
            r'\btext\b': 'Texts',
            r'\bwordform\b': 'Wordforms',
            r'\banalysis\b': 'Analyses',
            r'\bmorph\s*bundle\b': 'Morph bundles',
        }

        for pattern, label in type_patterns.items():
            if re.search(pattern, code_no_comments, re.IGNORECASE):
                affected.add(label)

    return {
        "is_cud": len(operations) > 0,
        "operations": operations,
        "risks": risks,
        "affected_types": list(affected) if affected else ["Unknown - review code carefully"]
    }


def detect_module_structure(code: str) -> dict:
    """Check if code is in valid FlexTools module format.

    A valid FlexTools module must have:
    - from flextoolslib import statement
    - def Main(project, report, modifyAllowed): function
    - FlexToolsModuleClass(...) instantiation
    - docs = {...} dictionary with FTM_* keys

    Returns dict with:
      - is_valid_module: bool - whether all required elements are present
      - missing_elements: list - what's missing (for error messaging)
    """
    missing = []

    # Check for flextoolslib import
    if "from flextoolslib import" not in code:
        missing.append("from flextoolslib import *")

    # Check for Main function with correct signature
    if not re.search(r'^\s*def Main\s*\(', code, re.MULTILINE):
        missing.append("def Main(project, report, modifyAllowed):")

    # Check for FlexToolsModuleClass instantiation
    if "FlexToolsModuleClass(" not in code:
        missing.append("FlexToolsModule = FlexToolsModuleClass(Main, docs)")

    # Check for docs dictionary
    if not re.search(r'^\s*docs\s*=\s*\{', code, re.MULTILINE):
        missing.append("docs = {FTM_Name: ..., FTM_Version: ..., ...}")

    return {
        "is_valid_module": len(missing) == 0,
        "missing_elements": missing
    }


_DOCS_DICT_RE = re.compile(r'^\s*docs\s*=\s*\{', re.MULTILINE)
# Any `if` test that mentions modifyAllowed, so compound guards
# (`if existing is None and modifyAllowed:`, issue #352) also mark the
# scaffold as FTM_ModifiesDB.
_MODIFY_GUARD_RE = re.compile(r'\bif\b[^\n:]*\bmodifyAllowed\b')

_SCAFFOLD_IMPORT = "from flextoolslib import *"
_SCAFFOLD_BINDING = "FlexToolsModule = FlexToolsModuleClass(Main, docs)"


def _scaffold_docs_block(modifies_db: bool) -> str:
    """The canonical docs dict, matching flextools_get_module_template."""
    return (
        'docs = {FTM_Name        : "<Module name>",\n'
        '        FTM_Version     : 1,\n'
        f'        FTM_ModifiesDB  : {modifies_db},\n'
        '        FTM_Synopsis    : "<One-line synopsis>",\n'
        '        FTM_Description :\n'
        '"""\n'
        '<What the module does>\n'
        '""" }'
    )


def build_module_scaffold(
    code: str,
    *,
    include_docs: bool = True,
    include_binding: bool = True,
) -> str:
    """Build a ready-to-paste FlexTools module scaffold for ``code`` (#303).

    Mirrors the canonical form ``flextools_get_module_template`` emits: the
    flextoolslib import (only if ``code`` lacks it), the docs dict before
    ``def Main``, and the ``FlexToolsModule`` binding after it. Pass
    ``include_docs`` / ``include_binding`` = False to leave out a piece the
    code already has. ``FTM_ModifiesDB`` is True when the code guards writes
    with ``if modifyAllowed:``.
    """
    parts: List[str] = []
    if "from flextoolslib import" not in code:
        parts.append("# At the top of the file:\n" + _SCAFFOLD_IMPORT)
    if include_docs:
        modifies_db = bool(_MODIFY_GUARD_RE.search(code))
        parts.append(
            "# Before def Main(...):\n" + _scaffold_docs_block(modifies_db)
        )
    if include_binding:
        parts.append("# After def Main(...), at module level:\n" + _SCAFFOLD_BINDING)
    return "\n\n".join(parts)


def detect_partial_module_structure(code: str, code_tree: Optional[ast.AST] = None) -> dict:
    """Classify `def Main` code by how much FlexTools module scaffolding it has.

    Three outcomes when `def Main(...)` is present:

    * **Full module** (docs dict AND ``FlexToolsModuleClass(`` binding):
      not flagged.
    * **Main-wrapped snippet** (NEITHER piece; issue #303): not flagged.
      The runner injects ``modifyAllowed`` and calls ``Main(project, report,
      modifyAllowed)`` whenever Main is bound, scaffold or not, so the code
      runs fine as a snippet. The scaffold only matters for saving it as a
      real FlexTools module file, so the result carries an ``advisory`` and a
      ready-to-paste ``suggested_scaffold`` instead of a rejection. Rejecting
      here made weak models ping-pong between this gate and
      ``unprotected_writes`` (add Main -> rejected, drop Main -> rejected).
    * **Half-module** (exactly ONE piece): flagged (``is_partial_module``).
      Someone started writing a module file and left it unfinished; it would
      not load in FlexTools. ``suggested_scaffold`` holds the missing piece.

    Bare snippets without `Main` are not flagged.

    The flextoolslib import is intentionally not checked: the MCP runner
    injects a synthetic flextoolslib module so the import is unnecessary in
    this context (it is included in ``suggested_scaffold`` when absent).

    Args:
        code: Source code string.
        code_tree: Optional pre-parsed AST (avoids redundant parsing when the
            caller already parsed the code).

    Returns:
        dict with:
          is_partial_module: bool - half-module (reject)
          is_main_wrapped_snippet: bool - Main with no scaffold (runs, advisory)
          has_main: bool - whether `def Main(...)` is present
          has_docs_dict / has_flextools_binding: bool
          missing_elements: list - what's missing (empty for a full module)
          suggestion: str - one-line guidance for the AI (half-module only)
          advisory: str - non-blocking note (main-wrapped snippet only)
          suggested_scaffold: str - ready-to-paste missing pieces ("" if none)
    """
    result = {
        "is_partial_module": False,
        "is_main_wrapped_snippet": False,
        "has_main": False,
        "has_docs_dict": False,
        "has_flextools_binding": False,
        "missing_elements": [],
        "suggestion": "",
        "advisory": "",
        "suggested_scaffold": "",
    }
    if code_tree is None:
        try:
            code_tree = ast.parse(code)
        except SyntaxError:
            return result

    has_main = any(
        isinstance(node, ast.FunctionDef) and node.name == "Main"
        for node in ast.walk(code_tree)
    )
    if not has_main:
        return result
    result["has_main"] = True

    has_docs = bool(_DOCS_DICT_RE.search(code))
    has_binding = "FlexToolsModuleClass(" in code
    result["has_docs_dict"] = has_docs
    result["has_flextools_binding"] = has_binding

    missing = []
    if not has_docs:
        missing.append("docs = {FTM_Name: ..., FTM_Synopsis: ..., FTM_ModifiesDB: ..., FTM_Description: ...}")
    if not has_binding:
        missing.append(_SCAFFOLD_BINDING)
    result["missing_elements"] = missing

    if not missing:
        return result

    scaffold = build_module_scaffold(
        code, include_docs=not has_docs, include_binding=not has_binding
    )
    result["suggested_scaffold"] = scaffold

    if not has_docs and not has_binding:
        result["is_main_wrapped_snippet"] = True
        result["advisory"] = (
            "Code defines Main(...) but has no docs/FlexToolsModule scaffold; "
            "it ran as a snippet (the runner calls Main(project, report, "
            "modifyAllowed) itself). No change is needed to run it here. To "
            "save it as a FlexTools module file, add the suggested_scaffold:\n"
            + scaffold
        )
        return result

    present = "docs dict" if has_docs else "FlexToolsModule binding"
    absent = "FlexToolsModule binding" if has_docs else "docs dict"
    result["is_partial_module"] = True
    result["suggestion"] = (
        f"Code defines `Main(...)` and has the {present} but not the "
        f"{absent}, so it would not load as a FlexTools module file. Paste "
        "in the suggested_scaffold (the missing piece), or pass "
        "skip_module_check=True to run it as-is. (Code with `def Main` and "
        "NEITHER scaffold piece is not rejected -- it runs as a snippet.)"
    )
    return result


_MAIN_PARAMS = ("project", "report", "modifyAllowed")
_BARE_SNIPPET_MAX_LINES = 80


def _is_scaffold_statement(node: ast.stmt) -> bool:
    """A top-level ``docs = ...`` or ``X = FlexToolsModuleClass(...)`` binding."""
    if not isinstance(node, ast.Assign):
        return False
    if any(isinstance(t, ast.Name) and t.id == "docs" for t in node.targets):
        return True
    value = node.value
    if isinstance(value, ast.Call):
        func = value.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        return name == "FlexToolsModuleClass"
    return False


def _main_body_blocker(main: ast.FunctionDef) -> Optional[str]:
    """Why Main's body cannot be lifted to module level, or None if it can."""
    if main.decorator_list:
        return "Main has decorators"
    a = main.args
    if a.vararg or a.kwarg or a.kwonlyargs or a.defaults or getattr(a, "posonlyargs", None):
        return "Main's signature is not (project, report, modifyAllowed)"
    names = [arg.arg for arg in a.args]
    if len(names) > len(_MAIN_PARAMS) or tuple(names) != _MAIN_PARAMS[: len(names)]:
        return "Main's parameters are not named (project, report, modifyAllowed)"
    if main.body and main.body[0].lineno == main.lineno:
        return "Main's body is on the def line"
    stack: List[ast.AST] = list(main.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue  # a nested scope may return/yield freely
        if isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom, ast.Await)):
            return "Main's body uses return/yield, which is invalid at module level"
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            return "Main's body uses global/nonlocal"
        stack.extend(ast.iter_child_nodes(node))
    return None


def _scope_bindings(stmts: List[ast.stmt]) -> Set[str]:
    """Names the given statements bind in their own scope (not nested ones)."""
    bound: Set[str] = set()
    stack: List[ast.AST] = list(stmts)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
            continue  # its body is a nested scope
        if isinstance(node, ast.Lambda):
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        stack.extend(ast.iter_child_nodes(node))
    return bound


def _main_lift_blocker(
    main: ast.FunctionDef, module: ast.Module, removed_names: Set[str]
) -> Optional[str]:
    """Why lifting Main's body changes what it does, or None if it does not.

    Inlined, the body runs where ``def Main`` stood instead of after the whole
    module loaded. So a name it reads that is bound only later at module level
    (a helper/import/constant after Main) would raise NameError, maybe after
    earlier statements wrote; a name the fix deletes (``docs``) would too. The
    dedent also rewrites the contents of a multi-line string in the body.
    """
    for node in ast.walk(main):
        if node is main:
            continue
        if isinstance(node, (ast.Constant, ast.JoinedStr)) and (
            isinstance(node, ast.JoinedStr) or isinstance(node.value, (str, bytes))
        ):
            if getattr(node, "end_lineno", node.lineno) != node.lineno:
                return "Main's body has a multi-line string the dedent would change"
    loaded = {
        n.id for n in ast.walk(main)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }
    free = loaded - _scope_bindings(main.body) - {a.arg for a in main.args.args}
    gone = sorted(free & removed_names)
    if gone:
        return f"Main's body uses {', '.join(gone)}, which the fix removes"
    idx = module.body.index(main)
    later = _scope_bindings(module.body[idx + 1:]) - _scope_bindings(module.body[:idx])
    late = sorted(free & later)
    if late:
        return (
            f"Main's body uses {', '.join(late)}, defined after Main; inlined "
            "it would run before that definition"
        )
    return None


def build_bare_snippet_fix(code: str, code_tree: Optional[ast.AST] = None) -> dict:
    """Mechanically turn half-module code into a bare snippet (issue #334).

    A bare snippet is the cheapest form ``flextools_run_module`` accepts:
    no ``def Main``, no scaffold. The transform deletes the ``def Main(...)``
    line, dedents its body in place, and deletes any lone scaffold piece (the
    ``docs`` dict / ``FlexToolsModule = FlexToolsModuleClass(...)`` binding),
    keeping everything else (imports, helpers, comments) verbatim.
    ``project``/``report``/``modifyAllowed`` are predefined in a bare
    snippet, so the body runs unchanged.

    Only offered when it is safe by construction: Main is a single top-level
    function whose parameters are (a prefix of) ``(project, report,
    modifyAllowed)``, whose body has no ``return``/``yield``/``global`` at
    its own scope, reads no name bound only after Main or removed by the fix,
    holds no multi-line string, and the result parses. Otherwise ``available`` is False
    with a ``reason``.

    Returns dict with: available, code, main_line (1-based), main_line_text
    (the exact ``def Main`` line to delete), removed_scaffold (list of
    {"lines": "a-b", "text": first line}), reason.
    """
    result: Dict[str, Any] = {
        "available": False,
        "code": "",
        "main_line": None,
        "main_line_text": "",
        "removed_scaffold": [],
        "reason": "",
    }
    if code_tree is None:
        try:
            code_tree = ast.parse(code)
        except SyntaxError:
            result["reason"] = "code does not parse"
            return result
    if not isinstance(code_tree, ast.Module):
        result["reason"] = "not a module"
        return result
    mains = [
        n for n in code_tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "Main"
    ]
    if len(mains) != 1 or not isinstance(mains[0], ast.FunctionDef):
        result["reason"] = "Main is not a single top-level function"
        return result
    main = mains[0]
    lines = code.splitlines()
    result["main_line"] = main.lineno
    result["main_line_text"] = lines[main.lineno - 1].strip() if main.lineno <= len(lines) else ""
    if len(lines) > _BARE_SNIPPET_MAX_LINES:
        result["reason"] = f"code is longer than {_BARE_SNIPPET_MAX_LINES} lines"
        return result
    blocker = _main_body_blocker(main)
    if blocker:
        result["reason"] = blocker
        return result

    drop: Set[int] = set()  # 0-based line indexes to delete
    removed_names: Set[str] = set()
    for node in code_tree.body:
        if _is_scaffold_statement(node):
            removed_names |= _scope_bindings([node])
    blocker = _main_lift_blocker(main, code_tree, removed_names)
    if blocker:
        result["reason"] = blocker
        return result
    for node in code_tree.body:
        if _is_scaffold_statement(node):
            end = getattr(node, "end_lineno", node.lineno)
            drop.update(range(node.lineno - 1, end))
            result["removed_scaffold"].append({
                "lines": f"{node.lineno}-{end}" if end != node.lineno else str(node.lineno),
                "text": lines[node.lineno - 1].strip(),
            })
    body_start = main.body[0].lineno - 1
    # The def header goes -- a signature may span lines, so drop through the
    # last line of its arguments / return annotation. Comment lines between
    # the header and the first body statement are kept (and dedented).
    header_end = main.lineno
    for sub in list(main.args.args) + ([main.returns] if main.returns else []):
        header_end = max(header_end, getattr(sub, "end_lineno", sub.lineno))
    header_end = min(header_end, body_start)  # 1-based last header line
    drop.update(range(main.lineno - 1, header_end))
    body_end = getattr(main, "end_lineno", len(lines))
    indent = lines[body_start][: len(lines[body_start]) - len(lines[body_start].lstrip())]

    out: List[str] = []
    for i, line in enumerate(lines):
        if i in drop:
            continue
        if header_end <= i < body_end and line.startswith(indent):
            out.append(line[len(indent):])
        else:
            out.append(line)
    fixed = "\n".join(out).strip("\n") + "\n"
    try:
        ast.parse(fixed)
    except SyntaxError as exc:
        result["reason"] = f"dedented body does not parse ({exc.msg})"
        return result
    result["available"] = True
    result["code"] = fixed
    return result


_TOP_LEVEL_MAIN_MESSAGE = (
    "Code defines `Main(...)` and also calls `Main(...)` at module level. "
    "The runner invokes `Main` itself after loading the module, so the body "
    "would execute twice (duplicate writes and side effects). Remove the "
    "top-level `Main(...)` call and keep only the `def Main` definition."
)


def detect_top_level_main_invocation(
    code: str, code_tree: Optional[ast.AST] = None
) -> dict:
    """Detect a module-level ``Main(...)`` call when ``def Main`` is also defined.

    Issue #279: the runner ``exec``s the module (running top-level statements
    once) and then calls ``Main(project, report, modifyAllowed)`` again when
    ``Main`` is bound in the namespace — so a bare top-level call doubles
    execution. ``if __name__ == "__main__":`` blocks are ignored here because
    the runner sets ``__name__`` to ``__flextools_module__``, not ``__main__``.
    """
    if code_tree is None:
        try:
            code_tree = ast.parse(code)
        except SyntaxError:
            return {
                "has_top_level_main_call": False,
                "call_lines": [],
                "message": "",
            }

    if not isinstance(code_tree, ast.Module):
        return {
            "has_top_level_main_call": False,
            "call_lines": [],
            "message": "",
        }

    has_main_def = any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "Main"
        for node in code_tree.body
    )
    if not has_main_def:
        return {
            "has_top_level_main_call": False,
            "call_lines": [],
            "message": "",
        }

    call_lines: List[int] = []
    for node in code_tree.body:
        if not isinstance(node, ast.Expr):
            continue
        call = node.value
        if not isinstance(call, ast.Call):
            continue
        func = call.func
        if isinstance(func, ast.Name) and func.id == "Main":
            call_lines.append(node.lineno)

    has_call = bool(call_lines)
    return {
        "has_top_level_main_call": has_call,
        "call_lines": call_lines,
        "message": _TOP_LEVEL_MAIN_MESSAGE if has_call else "",
    }


# ============================================================
# Atomic-property iteration (issue #313)
# ============================================================
#
# LCM names its fields by cardinality: *OA (Owning-Atomic) and *RA
# (Reference-Atomic) hold ONE object or None; *OS/*OC/*RS/*RC are the
# collections. `for hf in entry.LexemeFormOA:` is therefore a guaranteed
# `TypeError: 'IMoForm' object is not iterable` at runtime. Before this gate
# the only preflight signal was a warning-tier casting advisory on
# LexemeFormOA -- the wrong diagnosis -- so a weak model retried the same
# loop three times.

# Initial capital, then at least one lowercase/digit char before the OA/RA
# suffix, so all-caps names such as `DATA` or `ERA` never match.
_ATOMIC_PROPERTY_RE = re.compile(r"^[A-Z]\w*[a-z0-9](OA|RA)$")

# Builtins whose first positional argument is iterated (or measured, for
# len()). An atomic property there fails the same way a for-loop does.
_ITERATING_BUILTINS = frozenset(
    {"list", "tuple", "set", "frozenset", "sorted", "enumerate", "len",
     "reversed", "iter", "sum", "any", "all", "min", "max"}
)

# Curated atomic -> collection pairs. Only pairs verified against the shipped
# LibLCM index (liblcm_api_v11.0.0.json); anything else gets the generic hint.
_ATOMIC_LIST_SIBLINGS: Dict[str, Dict[str, str]] = {
    # ILexEntry.LexemeFormOA (IMoForm) / ILexEntry.AlternateFormsOS
    "LexemeFormOA": {
        "list_sibling": "AlternateFormsOS",
        "hint": (
            "The entry's other forms are the list `AlternateFormsOS`. To visit "
            "every form: [entry.LexemeFormOA] (if not None) + "
            "list(entry.AlternateFormsOS)."
        ),
    },
    # ILexSense.MorphoSyntaxAnalysisRA / ILexEntry.MorphoSyntaxAnalysesOC
    "MorphoSyntaxAnalysisRA": {
        "list_sibling": "MorphoSyntaxAnalysesOC",
        "hint": (
            "A sense points at ONE MSA. Every MSA an entry owns is the list "
            "`MorphoSyntaxAnalysesOC` on the ILexEntry (not on the sense)."
        ),
    },
}

_EMPTY_ATOMIC_ITERATION = {
    "has_atomic_iteration": False,
    "findings": [],
    "message": "",
    "next_steps": [],
}


def _atomic_property_suggestion(prop: str, kind: str) -> str:
    label = (
        "Owning-Atomic (OA)" if kind == "owning_atomic" else "Reference-Atomic (RA)"
    )
    text = (
        f"{prop} is {label}: it holds ONE object (or None), not a collection "
        f"-- do not iterate it. Use `x = obj.{prop}` then `if x is not None:`."
    )
    sibling = _ATOMIC_LIST_SIBLINGS.get(prop)
    if sibling:
        text += " " + sibling["hint"]
    return text


def detect_atomic_property_iteration(
    code: str, code_tree: Optional[ast.AST] = None
) -> dict:
    """Detect iteration over an LCM *OA / *RA (single-object) property.

    Issue #313: flags an ``ast.Attribute`` whose attr follows LCM atomic
    naming when it is the ITERABLE of a ``for`` / ``async for`` loop, of a
    comprehension generator, or the first argument to one of
    ``list/tuple/set/sorted/enumerate/len/reversed/iter``. Plain reads
    (``lf = entry.LexemeFormOA``) are not flagged.

    Returns::

        {"has_atomic_iteration": bool,
         "findings": [{"line", "col", "property", "expr",
                       "kind": "owning_atomic" | "reference_atomic",
                       "list_sibling" (only when curated), "suggestion"}],
         "message": str,
         "next_steps": [str]}
    """
    if code_tree is None:
        try:
            code_tree = ast.parse(code)
        except SyntaxError:
            return dict(_EMPTY_ATOMIC_ITERATION, findings=[], next_steps=[])

    iterables: List[ast.AST] = []
    for node in ast.walk(code_tree):
        if isinstance(node, (ast.For, ast.AsyncFor)):
            iterables.append(node.iter)
        elif isinstance(node, ast.comprehension):
            iterables.append(node.iter)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _ITERATING_BUILTINS
            and node.args
        ):
            iterables.append(node.args[0])

    findings: List[Dict[str, Any]] = []
    seen: Set[Tuple[int, int]] = set()
    for it in iterables:
        if not isinstance(it, ast.Attribute):
            continue
        match = _ATOMIC_PROPERTY_RE.match(it.attr)
        if not match:
            continue
        key = (it.lineno, it.col_offset)
        if key in seen:
            continue
        seen.add(key)
        kind = "owning_atomic" if match.group(1) == "OA" else "reference_atomic"
        finding: Dict[str, Any] = {
            "line": it.lineno,
            "col": it.col_offset,
            "property": it.attr,
            "expr": ast.unparse(it),
            "kind": kind,
            "suggestion": _atomic_property_suggestion(it.attr, kind),
        }
        sibling = _ATOMIC_LIST_SIBLINGS.get(it.attr)
        if sibling:
            finding["list_sibling"] = sibling["list_sibling"]
        findings.append(finding)

    if not findings:
        return dict(_EMPTY_ATOMIC_ITERATION, findings=[], next_steps=[])

    findings.sort(key=lambda f: (f["line"], f["col"]))
    where = ", ".join(f"`{f['expr']}` (line {f['line']})" for f in findings[:5])
    message = (
        "Refused: this code iterates a single-object LCM property -- "
        f"{where}. Properties ending in OA/RA hold ONE object (or None); "
        "iterating one raises `TypeError: '<type>' object is not iterable`. "
        "Collections end in OS/OC/RS/RC. "
        + " ".join(dict.fromkeys(f["suggestion"] for f in findings))
    )
    next_steps = [
        "1. Replace `for x in obj.<Name>OA:` with `x = obj.<Name>OA` then "
        "`if x is not None:` (same for *RA)",
    ]
    sibling_hints = list(dict.fromkeys(
        _ATOMIC_LIST_SIBLINGS[f["property"]]["hint"]
        for f in findings if f["property"] in _ATOMIC_LIST_SIBLINGS
    ))
    if sibling_hints:
        next_steps.append("2. " + " ".join(sibling_hints))
    next_steps.append(f"{len(next_steps) + 1}. Re-run flextools_run_module()")
    return {
        "has_atomic_iteration": True,
        "findings": findings,
        "message": message,
        "next_steps": next_steps,
    }


_NOT_ITERABLE_RE = re.compile(r"'([^']+)' object is not iterable")

_GENERIC_NOT_ITERABLE_HINT = (
    "A single LCM object is not a collection -- e.g. the value of an *OA "
    "(Owning-Atomic) or *RA (Reference-Atomic) property holds ONE object or "
    "None. Collection properties end in OS/OC/RS/RC. Read the atomic value "
    "with `x = obj.<Name>OA` then `if x is not None:` instead of looping."
)


def detect_not_iterable_error(
    error_msg: str, code: str, code_tree: Optional[ast.AST] = None
) -> dict:
    """Map a runtime ``'X' object is not iterable`` to an actionable hint.

    Issue #313: when the executed code iterates an *OA/*RA property (per
    ``detect_atomic_property_iteration``) the hint names that property and
    its list sibling; otherwise a generic atomic-vs-collection hint is
    returned. ``is_not_iterable_error`` is False when the message does not
    match at all.
    """
    match = _NOT_ITERABLE_RE.search(error_msg or "")
    if not match:
        return {"is_not_iterable_error": False, "is_atomic_iteration_error": False}
    object_type = match.group(1)
    check = detect_atomic_property_iteration(code or "", code_tree)
    if check["has_atomic_iteration"]:
        finding = check["findings"][0]
        return {
            "is_not_iterable_error": True,
            "is_atomic_iteration_error": True,
            "object_type": object_type,
            "property": finding["property"],
            "line": finding["line"],
            "suggestion": (
                f"'{object_type}' object is not iterable: line {finding['line']} "
                f"iterates `{finding['expr']}`. {finding['suggestion']}"
            ),
        }
    return {
        "is_not_iterable_error": True,
        "is_atomic_iteration_error": False,
        "object_type": object_type,
        "property": None,
        "line": None,
        "suggestion": f"'{object_type}' object is not iterable. {_GENERIC_NOT_ITERABLE_HINT}",
    }


# ============================================================
# Nested-UnitOfWork detection (issue #92 follow-up; re-derived for #144)
# ============================================================
#
# CP1 (issue #92) hardcoded `undoable=False` at the generated OpenProject()
# call on the premise that flexicon's `undoable=True` path opened no
# UnitOfWork and every mutating call raised. That premise is false on
# flexicon builds advertising the "per-operation-uow" capability (see
# preflight/ports.py's `probe_undoable_capability()` / issue #144):
# under `undoable=True`, `OpenProject()` opens no session-long envelope
# BECAUSE each mutation opens its own named task instead
# (flexicon's FLExProject.py: `writeEnabled and self._undoable` branch) --
# nothing raises. On builds without the capability token (CAPABILITIES
# missing or lacking "per-operation-uow"), the legacy path still holds:
# `writeEnabled and not _undoable` calls
# `MainCacheAccessor.BeginNonUndoableTask()` once at OpenProject() and
# `EndNonUndoableTask()` once at CloseProject(), giving ONE non-undoable
# UnitOfWork open for the whole session. Under the declared pyflexicon
# floor that branch is unreachable; it remains as defence-in-depth for
# unsupported installs and is surfaced on the run_module response
# (issue #153) so the degradation is never silent.
#
# Either way, a user script that opens its OWN raw UnitOfWork --
# UndoableUnitOfWorkHelper / NonUndoableUnitOfWorkHelper (constructor or
# static .Do*() calls), or a bare
# IActionHandler.BeginUndoTask()/BeginNonUndoableTask() -- nests a second
# task inside whichever one is already open: the runner's session-long
# task in legacy mode, or flexicon's own per-operation task in capable
# mode. liblcm does not merge tasks opened this way (only flexicon's OWN
# Transaction()/UndoableOperation() context managers check
# ActionHandlerAccessor.CurrentDepth and join instead of nesting -- see
# flexicon's transaction.py / undoable_operation.py). A second raw
# BeginUndoTask/BeginNonUndoableTask call rolls back the ALREADY-OPEN unit
# of work first, before it throws (UndoStack.cs), which discards whatever
# that outer task was holding -- the whole run's writes in legacy mode, or
# just that one operation's writes in capable mode -- silently, if the
# script also swallows the exception.
#
# The gate itself stays construct-based and UNCONDITIONAL regardless of
# mode: a script cannot reliably know at the call site whether it is
# executing inside flexicon's per-operation wrapper, so it fires on the
# construct either way. Only the user-facing explanation is
# mode-conditional (see handlers/execution.py's nested_unit_of_work
# message).
#
# This gate fires ONLY on write-enabled runs. In both modes, a read-only
# run opens no UnitOfWork at all, so there is nothing open to nest into
# and no rollback-and-discard risk -- see FLExProject.py's OpenProject()
# body.

_NESTED_UOW_HELPER_NAMES = ("UndoableUnitOfWorkHelper", "NonUndoableUnitOfWorkHelper")
_NESTED_UOW_RAW_METHODS = ("BeginUndoTask", "BeginNonUndoableTask")


def detect_nested_unit_of_work(code: str, tree: Optional[ast.AST] = None) -> dict:
    """Detect scripts that open their own raw liblcm UnitOfWork.

    AST-based (not regex/line-blind) so a construct name that only appears
    inside a string literal or a comment is never flagged -- Python's own
    parser never turns string/comment contents into ast.Call nodes, so
    there is nothing here to explicitly strip.

    Detects, regardless of any `if modifyAllowed:` guard (a guard does not
    fix the nesting problem -- see the module comment above this function):
      - `UndoableUnitOfWorkHelper(...)` / `NonUndoableUnitOfWorkHelper(...)`
        direct construction.
      - `UndoableUnitOfWorkHelper.Do(...)` / `.DoSomehow(...)` / etc. (any
        static method reached off either helper class name).
      - `<anything>.BeginUndoTask(...)` / `<anything>.BeginNonUndoableTask(...)`
        raw calls, regardless of the owning expression. flexicon's own
        `project.Transaction()` / `project.UndoableOperation()` wrappers
        never call these two methods by name (they ask
        `ActionHandlerAccessor.CurrentDepth` instead), so ordinary guarded
        flexicon writes never false-positive here.

    Args:
        code: Python source code string.
        tree: Optional pre-parsed AST (avoids redundant parsing when the
            caller already parsed the code).

    Returns:
        dict with:
          has_nested_uow_risk: bool - True if any construct was found
          constructs: [{"construct": str, "line": int}, ...]
    """
    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return {"has_nested_uow_risk": False, "constructs": []}

    constructs: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, int]] = set()

    def _record(label: str, node: ast.AST) -> None:
        line = getattr(node, "lineno", 0)
        key = (label, line)
        if key not in seen:
            seen.add(key)
            constructs.append({"construct": label, "line": line})

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func

        # Direct construction: UndoableUnitOfWorkHelper(...) / NonUndoableUnitOfWorkHelper(...)
        if isinstance(func, ast.Name) and func.id in _NESTED_UOW_HELPER_NAMES:
            _record(f"{func.id}(...)", node)
            continue

        if isinstance(func, ast.Attribute):
            # Static method reached off either helper class name:
            # HelperName.Do(...), HelperName.DoSomehow(...), etc.
            if isinstance(func.value, ast.Name) and func.value.id in _NESTED_UOW_HELPER_NAMES:
                _record(f"{func.value.id}.{func.attr}(...)", node)
                continue
            # Raw IActionHandler calls, any owner expression:
            # x.BeginUndoTask(...), x.y.ActionHandlerAccessor.BeginNonUndoableTask(...), etc.
            if func.attr in _NESTED_UOW_RAW_METHODS:
                _record(f"...{func.attr}(...)", node)

    return {
        "has_nested_uow_risk": bool(constructs),
        "constructs": constructs,
    }


# ============================================================
# Reflection bypass detection (issue #277)
# ============================================================
#
# Static preflight (casting, write certification, polymorphic hints) only
# sees normal attribute access and flexicon Operations calls. Reaching LCM
# through operator.methodcaller, importlib + getattr, or setattr/getattr with
# a string-literal member name sidesteps those checks entirely. This detector
# flags those idioms so write runs refuse rather than silently losing safety.


_REFLECTION_ATTR_FUNCS = frozenset({"getattr", "setattr", "hasattr", "delattr"})
_LCM_IMPORT_MODULE_MARKERS = ("SIL.LCModel", "LCModel")

# Receiver names bound by the runner that can never reach LCM (the reporter).
# `project` is deliberately NOT here -- getattr(project, ...) can reach the
# LCM cache. `modifyAllowed`/`write_enabled` are plain bools, but user code
# can rebind any name, so only the reporter (never a plausible LCM holder)
# is exempt.
_NON_LCM_RECEIVER_NAMES = frozenset({"report"})

# LCM pythonnet get_/set_ accessor methods (set_String, get_String, ...) start
# lowercase, unlike every other LCM member. _looks_like_lcm_member_name must
# accept them or reflected writes like getattr(ms, "set_String") go unseen.
_LCM_SET_GET_MEMBER_RE = re.compile(r"^(?:get|set)_[A-Z]")


def _ast_str_literal(node: ast.AST) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _looks_like_lcm_member_name(name: str) -> bool:
    if not name or name.startswith("_"):
        return False
    if name[0].isupper():
        return True
    # LCM pythonnet accessor methods (ITsString.set_String, get_String, ...).
    return bool(_LCM_SET_GET_MEMBER_RE.match(name))


# Issue #319: flexicon Operations-wrapper facade properties on FLExProject
# (e.g. project.Texts -> TextOperations) are pure-Python wrappers that never
# hand raw LCM objects to reflected attribute access, so hasattr/getattr on
# them is a false positive. project.Cache is deliberately NOT in this set:
# it returns the raw LcmCache and must keep being flagged. Resolved lazily
# from the installed flexicon's FLExProject.py AST (no flexicon import --
# importing it loads a .NET runtime, which this module must never require).
# Alias chains (e.g. project.Features -> self.InflectionFeatures) resolve to
# the backing Operations class. Any scan failure yields an empty set, which
# falls back to the previous conservative behaviour (flag unknown receivers).
_FLEXICON_OPERATIONS_FACADE_ATTRS: Optional[frozenset] = None


def _flexicon_operations_facade_attrs() -> frozenset:
    global _FLEXICON_OPERATIONS_FACADE_ATTRS
    if _FLEXICON_OPERATIONS_FACADE_ATTRS is not None:
        return _FLEXICON_OPERATIONS_FACADE_ATTRS
    _FLEXICON_OPERATIONS_FACADE_ATTRS = frozenset(_scan_flexicon_operations_facades())
    return _FLEXICON_OPERATIONS_FACADE_ATTRS


def _scan_flexicon_operations_facades() -> Set[str]:
    """Names of FLExProject facade properties backed by flexicon Operations classes.

    Issue #319. Parses the installed flexicon package's FLExProject.py (found
    via importlib.util.find_spec so the module itself is never imported) and
    applies the same memoization-idiom rule flexicon_analyzer uses: a
    @property that assigns ``self._x = <ClassName>(self)`` resolves to
    ClassName, and a property whose body is ``return self.<OtherProp>`` is an
    alias of OtherProp. Only classes named ``*Operations`` (and their alias
    chains) are exempt -- properties returning scalars (CurrentDepth,
    PeerSchemaGuard, DefaultVernacularWs, DefaultAnalysisWs) or the raw LCM
    escape hatch (Cache) are not.
    """
    result: Set[str] = set()
    try:
        import importlib.util

        spec = importlib.util.find_spec("flexicon")
        if spec is None or not spec.submodule_search_locations:
            return result
        flex_project_path = Path(spec.submodule_search_locations[0]) / "code" / "FLExProject.py"
        if not flex_project_path.exists():
            return result
        with open(flex_project_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError):
        return result

    class_node = next(
        (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "FLExProject"),
        None,
    )
    if class_node is None:
        return result

    backing_class: Dict[str, str] = {}  # property name -> memoized class name
    aliases: Dict[str, str] = {}  # property name -> self.<OtherProp> name
    for item in class_node.body:
        if not isinstance(item, ast.FunctionDef):
            continue
        if not any(
            isinstance(d, ast.Name) and d.id == "property" for d in item.decorator_list
        ):
            continue
        prop_name = item.name
        # Issue #304 precedent: a property may import its class under another
        # name; record the real class, not the alias.
        import_aliases = {
            alias.asname: alias.name
            for sub in ast.walk(item)
            if isinstance(sub, ast.ImportFrom)
            for alias in sub.names
            if alias.asname
        }
        for sub in ast.walk(item):
            if isinstance(sub, ast.Assign) and isinstance(sub.value, ast.Call):
                func = sub.value.func
                if isinstance(func, ast.Name):
                    class_name = func.id
                elif isinstance(func, ast.Attribute):
                    class_name = func.attr
                else:
                    continue
                targets_self_attr = any(
                    isinstance(t, ast.Attribute)
                    and isinstance(t.value, ast.Name)
                    and t.value.id == "self"
                    for t in sub.targets
                )
                if not targets_self_attr:
                    continue
                backing_class[prop_name] = import_aliases.get(class_name, class_name)
                break
            if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Attribute):
                if (
                    isinstance(sub.value.value, ast.Name)
                    and sub.value.value.id == "self"
                ):
                    # e.g. `return self.InflectionFeatures` (project.Features).
                    aliases[prop_name] = sub.value.attr

    def _is_operations_backed(prop: str, seen: Set[str]) -> bool:
        if prop in seen:
            return False
        seen.add(prop)
        cls = backing_class.get(prop)
        if cls is not None:
            return cls.endswith("Operations")
        target = aliases.get(prop)
        return bool(target) and _is_operations_backed(target, seen)

    for prop in list(backing_class) + list(aliases):
        if _is_operations_backed(prop, set()):
            result.add(prop)
    return result


def _receiver_may_reach_lcm(receiver: Optional[ast.AST]) -> bool:
    """Conservative answer to "could this reflective call reach LCM?".

    Only three shapes are trusted: the runner-injected reporter name,
    constant receivers (a string/number literal is never an LCM object), and
    -- issue #319 -- ``project.<FacadeProperty>`` where the facade property
    resolves to a flexicon Operations wrapper class (e.g. project.Texts),
    which cannot reach raw LCM. ``project.Cache`` is deliberately NOT
    trusted: it is the documented raw-LcmCache escape hatch.
    Everything else -- unknown names, other attributes, call results,
    subscripts, and a missing receiver -- is assumed to possibly reach LCM.
    Errs toward flagging because the write gate (not the detector) decides
    refusal, and it only refuses write runs.
    """
    if receiver is None:
        return True
    if isinstance(receiver, ast.Constant):
        return False
    if isinstance(receiver, ast.Name):
        return receiver.id not in _NON_LCM_RECEIVER_NAMES
    if (
        isinstance(receiver, ast.Attribute)
        and isinstance(receiver.value, ast.Name)
        and receiver.value.id == "project"
        and receiver.attr in _flexicon_operations_facade_attrs()
    ):
        # e.g. hasattr(project.Texts, "GetGuid") -- a flexicon wrapper, not
        # an LCM object (issue #319). Deeper chains (a member reached through
        # the facade attribute) are NOT exempt: wrapper methods can return
        # raw LCM objects.
        return False
    return True


def _is_operator_methodcaller_call(node: ast.Call) -> bool:
    func = node.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "methodcaller"
        and isinstance(func.value, ast.Name)
        and func.value.id == "operator"
    )


def _is_importlib_import_module_call(node: ast.Call) -> Optional[str]:
    func = node.func
    module_name: Optional[str] = None
    if isinstance(func, ast.Attribute) and func.attr == "import_module":
        if isinstance(func.value, ast.Name) and func.value.id == "importlib":
            if node.args:
                module_name = _ast_str_literal(node.args[0])
    elif isinstance(func, ast.Name) and func.id == "import_module":
        if node.args:
            module_name = _ast_str_literal(node.args[0])
    if not module_name:
        return None
    for marker in _LCM_IMPORT_MODULE_MARKERS:
        if marker in module_name:
            return module_name
    return None


def detect_reflection_bypass(code: str, tree: Optional[ast.AST] = None) -> dict:
    """Detect LCM access patterns that bypass static preflight analysis.

    Flags (AST-based -- string literals and comments never match):
      - ``operator.methodcaller("...", ...)(receiver)`` when the method looks
        like an LCM member (or cannot be resolved to a literal)
      - ``importlib.import_module("SIL.LCModel")`` (and similar LCModel paths)
      - ``getattr/setattr/hasattr/delattr(obj, "MemberName")`` when MemberName
        looks like an LCM property or method (PascalCase, or LCM get_/set_
        accessors like set_String -- never dunder)
      - any of the above with an unresolvable (non-literal) member name on a
        receiver that may reach LCM -- preflight cannot see what it reaches

    Never flags:
      - non-LCM member names (``getattr(obj, "lower")``)
      - calls on receivers that cannot reach LCM (the ``report`` reporter,
        constant literals, and ``project.<FacadeProperty>`` where the facade
        property resolves to a flexicon Operations wrapper -- issue #319)

    Receiver analysis is intentionally name-based and conservative: unknown
    receivers are assumed to possibly reach LCM. The write gate refuses only
    write runs, so read-only introspection is never blocked.

    Returns:
        dict with:
          has_reflection_bypass: bool
          findings: [{kind, expr, line, detail}, ...]
          reflection_bypass_count: int
    """
    empty = {"has_reflection_bypass": False, "findings": [], "reflection_bypass_count": 0}
    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return empty

    findings: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, int, str]] = set()

    def _record(kind: str, line: int, expr: str, detail: str) -> None:
        key = (kind, line, expr)
        if key in seen:
            return
        seen.add(key)
        findings.append({"kind": kind, "line": line, "expr": expr, "detail": detail})

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        # operator.methodcaller("Add", ...)(obj)
        if isinstance(node.func, ast.Call) and _is_operator_methodcaller_call(node.func):
            mc = node.func
            method = _ast_str_literal(mc.args[0]) if mc.args else None
            receiver = node.args[0] if node.args else None
            if method is not None and not _looks_like_lcm_member_name(method):
                # e.g. methodcaller("lower") -- no LCM member by that name,
                # so nothing preflight needs to see.
                continue
            if not _receiver_may_reach_lcm(receiver):
                continue
            if method is None:
                label = 'operator.methodcaller(<unresolved>, ...)(...)'
                detail = (
                    "LCM member invoked via operator.methodcaller with an "
                    "unresolvable method name; casting and write preflight "
                    "cannot see this access."
                )
            else:
                label = f'operator.methodcaller("{method}", ...)(...)'
                detail = (
                    "LCM member invoked via operator.methodcaller; casting "
                    "and write preflight cannot see this access."
                )
            _record("operator.methodcaller", node.lineno, label, detail)
            continue

        lcm_mod = _is_importlib_import_module_call(node)
        if lcm_mod is not None:
            _record(
                "importlib.import_module",
                node.lineno,
                f'importlib.import_module("{lcm_mod}")',
                "Dynamic LCModel import used to reach types or members preflight "
                "does not analyze.",
            )
            continue

        func = node.func
        attr_name: Optional[str] = None
        if isinstance(func, ast.Name):
            attr_name = func.id
        elif isinstance(func, ast.Attribute):
            attr_name = func.attr

        if attr_name not in _REFLECTION_ATTR_FUNCS or len(node.args) < 2:
            continue
        receiver = node.args[0]
        member = _ast_str_literal(node.args[1])
        if member is None:
            # Unresolvable member name (variable, expression): preflight
            # cannot see what this reaches. Flag it when the receiver may
            # reach LCM; the write gate (not the detector) decides refusal.
            if not _receiver_may_reach_lcm(receiver):
                continue
            _record(
                f"builtin.{attr_name}-unresolved",
                node.lineno,
                f"{attr_name}(..., <unresolved>)",
                "Reflection access with an unresolvable member name on an "
                "object that may reach LCM bypasses casting and write-safety "
                "static analysis.",
            )
            continue
        if not member or not _looks_like_lcm_member_name(member):
            continue
        if not _receiver_may_reach_lcm(receiver):
            # e.g. hasattr(report, "Info") -- the reporter, not the LCM.
            continue
        _record(
            f"builtin.{attr_name}",
            node.lineno,
            f'{attr_name}(..., "{member}"' + (", ...)" if attr_name == "setattr" else ")"),
            f"Reflection access to LCM member '{member}' bypasses casting and "
            "write-safety static analysis.",
        )

    if not findings:
        return empty
    return {
        "has_reflection_bypass": True,
        "findings": findings,
        "reflection_bypass_count": len(findings),
    }


def build_reflection_bypass_rejection(check: dict) -> dict:
    """Message + next_steps for a reflection_bypass_detected refusal (issue #277)."""
    findings = check.get("findings") or []
    where = ", ".join(
        f"{f.get('expr', '?')} (line {f.get('line')})" for f in findings[:5]
    )
    extra = len(findings) - min(len(findings), 5)
    if extra > 0:
        where += f", +{extra} more"
    message = (
        "Refused: this code reaches LCM through reflection, so casting checks "
        "and write certification cannot see it. "
        f"Detected: {where}. "
        "Use normal attribute access with the correct interface cast, or "
        "flexicon Operations methods, instead of methodcaller/getattr/setattr "
        "or dynamic SIL.LCModel imports."
    )
    steps = [
        "Replace operator.methodcaller(...) calls with direct attribute access "
        "after casting to the concrete interface (e.g. IMoStemMsa(msa).PartOfSpeechRA).",
        "Replace getattr/setattr/hasattr on LCM objects with normal dotted access "
        "and an explicit cast where the casting preflight requires one.",
        "Import concrete interfaces statically (from SIL.LCModel import IMoStemMsa) "
        "instead of importlib.import_module + getattr.",
        "Re-run flextools_run_module().",
    ]
    return {
        "message": message,
        "next_steps": [f"{i}. {text}" for i, text in enumerate(steps, 1)],
    }


# ============================================================
# Deprecated members (curated_deprecations.py)
# ============================================================

def detect_deprecated_members(
    code: str, tree: Optional[ast.AST] = None, api_index: Optional[Any] = None
) -> dict:
    """Detect use of a curated-deprecated API member (read OR write).

    Driven by ``curated_deprecations.CURATED_DEPRECATIONS`` -- no member name
    is hard-coded here. Today that is ``ILexEntry.DoNotUseForParsing`` and
    flexicon's ``LexEntryOperations.Get/SetDoNotUseForParsing``: the field has
    no effect on either FLEx parser, so reading it answers the wrong question
    and writing it silently does nothing. The redirect is ``IsAbstract`` on
    the entry's FORMS (``LexemeFormOA`` / ``AlternateFormsOS``), never on the
    entry.

    AST-based, so comments and ordinary string literals never match (Python's
    parser never turns them into Attribute nodes). Flags attribute access in
    any context on any receiver -- the names are distinctive enough that an
    exact attribute-name match is not a realistic false positive -- plus
    ``getattr/setattr/hasattr/delattr(obj, "<name>")`` with a literal name.
    Unrelated identifiers that merely contain the name (``DoNotUseForParsingX``,
    a local variable called ``do_not_use_for_parsing``) are not flagged.

    When ``api_index`` is given (unified-recipes R17, used only by
    ``recipe_validator`` with ``shipped=True``), a member ALSO counts as
    deprecated when its flexicon index entry carries a deprecation flag or a
    deprecation marker in its description (``.. deprecated::`` or a leading
    ``Deprecated``). The run-time preflight never passes ``api_index``, so
    ``run_module`` refusals are unchanged by the index path.

    Returns:
        dict with:
          has_deprecated: bool
          findings: [{member, deprecation_id, access, expr, line, col_offset}]
          deprecations: {deprecation_id: record} for every id found
          suggestion: combined human-readable message ("" when clean)
          example: runnable replacement code of the first deprecation found
    """
    empty = {"has_deprecated": False, "findings": [], "deprecations": {}, "suggestion": "", "example": ""}
    try:
        from ..curated_deprecations import iter_deprecated_uses, deprecation_record
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from curated_deprecations import iter_deprecated_uses, deprecation_record
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc

    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return empty

    findings: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, Optional[int], Optional[int]]] = set()
    for use in iter_deprecated_uses(tree):
        key = (use["member"], use["line"], use["col_offset"])
        if key in seen:
            continue
        seen.add(key)
        findings.append(use)

    if api_index is not None:
        for use in _iter_index_deprecated_uses(tree, api_index):
            key = (use["member"], use["line"], use["col_offset"])
            if key in seen:
                continue
            seen.add(key)
            findings.append(use)

    if not findings:
        return empty

    findings.sort(key=lambda f: (f.get("line") or 0, f.get("col_offset") or 0))
    deprecations: Dict[str, Dict[str, Any]] = {}
    for f in findings:
        if f["deprecation_id"] not in deprecations:
            if f["deprecation_id"].startswith("index:"):
                deprecations[f["deprecation_id"]] = {
                    "id": f["deprecation_id"],
                    "note": f.get("note", ""),
                    "example": "",
                }
            else:
                deprecations[f["deprecation_id"]] = deprecation_record(f["deprecation_id"])

    where = ", ".join(f"{f['expr']} (line {f['line']})" for f in findings[:5])
    notes = " ".join(d["note"] for d in deprecations.values() if d.get("note"))
    first = next(iter(deprecations.values()))
    return {
        "has_deprecated": True,
        "findings": findings,
        "deprecations": deprecations,
        "suggestion": f"Deprecated member(s) used: {where}. {notes}".strip(),
        "example": first.get("example", ""),
    }


def _index_deprecated_methods(api_index: Any) -> Dict[str, List[Dict[str, Any]]]:
    """Map flexicon method name -> index records flagged as deprecated (R17).

    A method counts when its index entry sets ``deprecated`` OR its
    description/summary carries a deprecation marker (``.. deprecated::`` or
    a leading ``Deprecated``). Example text is never consulted.
    """
    flexicon = getattr(api_index, "flexicon", None)
    if not flexicon:
        return {}
    entities = flexicon.get("entities", {}) if isinstance(flexicon, dict) else {}
    deprecated: Dict[str, List[Dict[str, Any]]] = {}
    for class_name, entity in entities.items():
        if not isinstance(entity, dict):
            continue
        methods = entity.get("methods", [])
        if isinstance(methods, dict):
            methods = list(methods.values())
        for method in methods or []:
            if not isinstance(method, dict):
                continue
            name = method.get("name")
            if not name:
                continue
            description = str(method.get("description") or "")
            summary = str(method.get("summary") or "")
            if method.get("deprecated") is True:
                hit = True
            else:
                blob = f"{summary}\n{description}".strip()
                hit = (
                    ".. deprecated::" in blob
                    or blob.lower().startswith("deprecated")
                )
            if hit:
                deprecated.setdefault(name, []).append(
                    {"class": class_name, "description": description or summary}
                )
    return deprecated


def _dotted_expr(node: ast.AST) -> str:
    """Best-effort dotted path for an Attribute/Name node (``a.b.c``)."""
    parts: List[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    parts.reverse()
    return ".".join(parts) if parts else ast.dump(node)


def _iter_index_deprecated_uses(
    tree: ast.AST, api_index: Any
) -> Iterator[Dict[str, Any]]:
    """Yield one finding per use of an index-deprecated flexicon method."""
    try:
        deprecated = _index_deprecated_methods(api_index)
    except Exception:
        return
    if not deprecated:
        return
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        records = deprecated.get(node.attr)
        if not records:
            continue
        owner = records[0]["class"]
        member = f"{owner}.{node.attr}"
        first_line = (records[0]["description"] or "").strip().splitlines()
        note = first_line[0] if first_line else ""
        yield {
            "member": member,
            "deprecation_id": f"index:{member}",
            "access": "attribute",
            "expr": _dotted_expr(node),
            "line": getattr(node, "lineno", None),
            "col_offset": getattr(node, "col_offset", None),
            "note": note,
        }


def detect_print_calls(code: str, tree: Optional[ast.AST] = None) -> dict:
    """Detect ``print()`` calls (unified-recipes FR-051).

    Shipped recipes must report through ``report.*``, never ``print``. AST-
    based, so comments and string literals never match.

    Returns:
        dict with:
          has_print: bool
          calls: [{line, col_offset}]
          suggestion: human-readable message ("" when clean)
    """
    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return {"has_print": False, "calls": [], "suggestion": ""}
    calls: List[Dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == "print":
            calls.append(
                {"line": getattr(node, "lineno", None),
                 "col_offset": getattr(node, "col_offset", None)}
            )
    if not calls:
        return {"has_print": False, "calls": [], "suggestion": ""}
    where = ", ".join(f"line {c['line']}" for c in calls[:5])
    return {
        "has_print": True,
        "calls": calls,
        "suggestion": (
            f"print() call(s) at {where}: shipped recipes must report "
            "through report.Info/report.Warning/report.Error, never print."
        ),
    }


# The suffix must follow a lowercase letter or digit: LCM properties read
# LexemeFormOA / PhoneEnvRC, while flexicon names such as project.POS or
# GetAllAffixTemplatesForPOS end in an upper-case acronym and are not raw.
_LCM_PROPERTY_SUFFIX_RE = re.compile(r"\w*[a-z0-9](OA|OS|OC|RA|RS|RC)$")
_INTERFACE_CAST_RE = re.compile(r"^I[A-Z]\w+$")
_FLEXICON_GAP_NOTE_RE = re.compile(r"#\s*flexicon\s+gap\s*:\s*#\d+")
_RAW_LCM_NOTE_RE = re.compile(r"#\s*raw-lcm\s*:\s*\S+")


def _bridge_property_map(bridge: Any) -> Dict[str, List[str]]:
    """Invert the flexicon LCM bridge index: LCM property -> wrapper methods.

    Reads ``by_method[*].properties_accessed`` (entries look like
    ``PhoneEnvRC (ReferenceCollection)``) and inverts them once. Ranking
    puts ``Get*``/``GetAll*`` reads first, then ``Add*``/``Set*``/
    ``Remove*``/``Create*`` writes; ``Duplicate``, ``Delete``, ``__init__``
    and ``Copy*`` are dropped as non-equivalents (R18).
    """
    if not isinstance(bridge, dict):
        return {}
    by_method = bridge.get("by_method", {})
    if not isinstance(by_method, dict):
        return {}
    inverted: Dict[str, Set[str]] = {}
    for qualified, entry in by_method.items():
        if not isinstance(entry, dict):
            continue
        for prop in entry.get("properties_accessed") or []:
            base = str(prop).split(" ")[0]
            if base:
                inverted.setdefault(base, set()).add(str(qualified))
    ranked: Dict[str, List[str]] = {}
    for base, qualified_names in inverted.items():
        candidates: List[Tuple[int, str]] = []
        for qualified in qualified_names:
            method = qualified.split(".")[-1]
            if method in ("Duplicate", "Delete", "__init__") or method.startswith("Copy"):
                continue
            if method.startswith("Get"):
                rank = 0
            elif method.startswith(("Add", "Set", "Remove", "Create")):
                rank = 1
            else:
                rank = 2
            candidates.append((rank, qualified))
        candidates.sort(key=lambda item: (item[0], item[1]))
        ranked[base] = [qualified for _, qualified in candidates]
    return ranked


def _line_notes(lines: List[str], lineno: int) -> Tuple[bool, bool]:
    """Check a flagged line (and the line above) for R18 notes.

    Returns (has_gap_note, has_raw_lcm_note). A gap note needs an issue
    number (``# flexicon gap: #NNN``); a raw-lcm note needs a stated reason.
    """
    checked: List[str] = []
    if 1 <= lineno <= len(lines):
        checked.append(lines[lineno - 1])
    if 2 <= lineno <= len(lines) + 1:
        checked.append(lines[lineno - 2])
    blob = "\n".join(checked)
    return (
        bool(_FLEXICON_GAP_NOTE_RE.search(blob)),
        bool(_RAW_LCM_NOTE_RE.search(blob)),
    )


def detect_raw_lcm_access(
    code: str,
    tree: Optional[ast.AST] = None,
    api_index: Optional[Any] = None,
    bridge: Optional[Any] = None,
) -> dict:
    """Flag raw LibLCM use in recipe code (unified-recipes FR-045, R18).

    Used ONLY by ``recipe_validator`` with ``shipped=True``: a style gate,
    never a write-safety or casting check (a note never relaxes those).
    Flags casts to ``I*`` interfaces, ``*OA``/``*OS``/``*OC``/``*RA``/
    ``*RS``/``*RC`` property access, ``project.project``, ``ServiceLocator``
    and ``ClassName`` dispatch. For each flagged line the flexicon bridge
    index is consulted: where it shows a wrapper, the recipe fails and the
    message names up to 3 wrappers; otherwise the line must carry a
    ``# flexicon gap: #NNN`` or ``# raw-lcm: <reason>`` note (on the line or
    the line above). A ``raw-lcm:`` note also overrides a wrapper
    suggestion, with a stated reason.

    Returns:
        dict with:
          has_raw: True when any flagged line lacks its required note
          findings: one entry per failing line
            {kind, expr, line, message, suggestions}
          count: number of distinct flagged lines (noted or not)
          flagged_lines: sorted distinct flagged line numbers
          suggestion: combined human-readable message ("" when clean)
    """
    empty = {
        "has_raw": False,
        "findings": [],
        "count": 0,
        "flagged_lines": [],
        "suggestion": "",
    }
    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return empty

    if bridge is None and api_index is not None:
        ensure = getattr(api_index, "ensure_flexicon_bridge_loaded", None)
        if callable(ensure):
            try:
                ensure()
            except Exception:
                pass
        bridge = getattr(api_index, "flexicon_lcm_bridge", None)
    try:
        prop_map = _bridge_property_map(bridge)
    except Exception:
        prop_map = {}

    flagged: List[Dict[str, Any]] = []
    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", None)
        if not lineno:
            continue
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if _INTERFACE_CAST_RE.match(node.func.id):
                flagged.append(
                    {"kind": "interface_cast", "expr": f"{node.func.id}(...)",
                     "line": lineno, "detail": node.func.id}
                )
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            if _LCM_PROPERTY_SUFFIX_RE.match(attr):
                flagged.append(
                    {"kind": "lcm_property", "expr": _dotted_expr(node),
                     "line": lineno, "detail": attr}
                )
            elif attr == "project" and isinstance(node.value, ast.Name) \
                    and node.value.id == "project":
                flagged.append(
                    {"kind": "project_project", "expr": "project.project",
                     "line": lineno, "detail": attr}
                )
            elif attr == "ClassName":
                flagged.append(
                    {"kind": "class_name", "expr": _dotted_expr(node),
                     "line": lineno, "detail": attr}
                )
        elif isinstance(node, ast.Name) and node.id == "ServiceLocator":
            flagged.append(
                {"kind": "service_locator", "expr": "ServiceLocator",
                 "line": lineno, "detail": node.id}
            )

    if not flagged:
        return empty

    lines = code.splitlines()
    flagged_lines = sorted({item["line"] for item in flagged})
    findings: List[Dict[str, Any]] = []
    seen_lines: Set[int] = set()
    for item in sorted(flagged, key=lambda entry: entry["line"]):
        line = item["line"]
        if line in seen_lines:
            continue
        seen_lines.add(line)
        has_gap, has_raw_note = _line_notes(lines, line)
        suggestions: List[str] = []
        message = ""
        if item["kind"] == "lcm_property":
            suggestions = prop_map.get(item["detail"], [])
            if suggestions:
                if has_raw_note:
                    continue
                names = " / ".join(suggestions[:3])
                message = (
                    f"{item['detail']} (line {line}): use {names} "
                    f"-- or justify with a '# raw-lcm: <reason>' note"
                )
            elif not (has_gap or has_raw_note):
                message = (
                    f"{item['detail']} (line {line}): no flexicon wrapper -- "
                    "carry a '# flexicon gap: #NNN' or '# raw-lcm: <reason>' "
                    "note on this line or the line above"
                )
            else:
                continue
        elif not (has_gap or has_raw_note):
            message = (
                f"{item['expr']} (line {line}): raw LibLCM {item['kind']} -- "
                "carry a '# flexicon gap: #NNN' or '# raw-lcm: <reason>' "
                "note on this line or the line above"
            )
        else:
            continue
        findings.append(
            {"kind": item["kind"], "expr": item["expr"], "line": line,
             "message": message, "suggestions": suggestions}
        )

    if not findings:
        return {
            "has_raw": False,
            "findings": [],
            "count": len(flagged_lines),
            "flagged_lines": flagged_lines,
            "suggestion": "",
        }
    return {
        "has_raw": True,
        "findings": findings,
        "count": len(flagged_lines),
        "flagged_lines": flagged_lines,
        "suggestion": "Raw LibLCM use: " + "; ".join(f["message"] for f in findings[:5]),
    }


def build_deprecated_member_rejection(check: dict) -> dict:
    """Message + next_steps for a ``deprecated_member`` preflight refusal.

    Shared by run_module and validate_only so the two can't drift. Both the
    message and next_steps carry the runnable replacement code, which walks
    from the entry to its forms (IsAbstract is on IMoForm, not ILexEntry).
    """
    try:
        from ..curated_deprecations import fix_steps
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from curated_deprecations import fix_steps
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc

    findings = check.get("findings") or []
    deprecations = list((check.get("deprecations") or {}).values())
    example = check.get("example") or (deprecations[0]["example"] if deprecations else "")
    where = ", ".join(f"`{f['expr']}` (line {f['line']})" for f in findings[:5])
    notes = " ".join(d["note"] for d in deprecations)
    message = (
        f"Refused: this code uses a deprecated API member -- {where}. "
        f"The MCP will not run code that reads or writes it. {notes}\n\n"
        f"Runnable replacement:\n{example}"
    )
    steps: List[str] = [
        "Remove every use of "
        + ", ".join(sorted({f["member"] for f in findings}))
        + " -- it does not do what its name says (see `deprecations[*].note`)."
    ]
    for d in deprecations:
        steps.extend(fix_steps(d["id"]))
    steps.append("Runnable replacement (keep the write under `if modifyAllowed:`):\n" + example)
    steps.append("Re-run flextools_run_module().")
    next_steps = [f"{i}. {text}" for i, text in enumerate(steps, 1)]
    return {
        "message": message,
        "next_steps": next_steps,
        "replacement_example": example,
    }


def _project_accessors(api_index: Optional[Any] = None) -> List[str]:
    """Valid project.<X> accessor names.

    Reads the real FLExProject property list from the flexicon index when
    available, unioned with the legacy KNOWN_OPERATIONS-derived names so
    Operations-class shorthands (project.Example, project.WritingSystem) that
    the index's property list doesn't enumerate keep validating.
    Falls back to the KNOWN_OPERATIONS-derived list alone if the index is
    unavailable or has no FLExProject properties.

    Issue #84: names in PROJECT_ACCESSOR_ALIASES are stripped from the legacy
    set. Stripping "Operations" is a heuristic, and for LexSenseOperations /
    PhonologicalRuleOperations it invents an accessor FLExProject does not
    have -- keeping them here made the gate bless code that AttributeErrors at
    runtime, and made the failing name its own top "did you mean" suggestion.
    """
    # Issue #69: "lp", "project", and "lexDB" are real FLExProject accessors
    # that the KNOWN_OPERATIONS heuristic never produces (they are not derived
    # from Operations class names). Pin them here so the legacy fallback path
    # (no API index available) still accepts them.
    _ALWAYS_VALID = ("lp", "project", "lexDB")

    legacy = [
        op[: -len("Operations")]
        for op in KNOWN_OPERATIONS
        if op.endswith("Operations") and op[: -len("Operations")] not in PROJECT_ACCESSOR_ALIASES
    ]
    # Merge the pinned names into legacy; use a set for O(1) dedup guard.
    legacy_set = set(legacy)
    for name in _ALWAYS_VALID:
        if name not in legacy_set:
            legacy.append(name)

    if api_index is None:
        return legacy
    flexicon = getattr(api_index, "flexicon", None) or {}
    entities = flexicon.get("entities") or {}
    flex_project = entities.get("FLExProject") or {}
    real_props = [p.get("name") for p in flex_project.get("properties", []) if p.get("name")]
    if not real_props:
        return legacy
    seen = set()
    merged: List[str] = []
    for name in list(real_props) + legacy:
        if name and name not in seen:
            seen.add(name)
            merged.append(name)
    return merged


def _operation_method_names(api_index: Optional[Any], operations_class: str) -> List[str]:
    """Methods on an Operations class, looked up in the flexicon index,
    inherited ones included (issue #306 follow-up: MoveUp / Sort / Swap live
    on BaseOperations, so an own-methods-only list never suggested them).

    Best effort: ancestors the index does not cover are skipped rather than
    voiding the list, since callers only use it for did-you-mean candidates.
    Own methods come first, in index order.
    """
    if api_index is None:
        return []
    flexicon = getattr(api_index, "flexicon", None) or {}
    entities = flexicon.get("entities") or {}
    names: List[str] = []
    seen_names: Set[str] = set()
    pending = [operations_class]
    seen_classes: Set[str] = set()
    while pending:
        cls = pending.pop(0)
        if cls in seen_classes or cls == "object":
            continue
        seen_classes.add(cls)
        entity = entities.get(cls) or {}
        for m in entity.get("methods", []) or []:
            name = m.get("name")
            if name and name not in seen_names:
                seen_names.add(name)
                names.append(name)
        pending.extend(entity.get("base_classes") or [])
    return names


def _suggest_attribute_matches(attr_name: str, candidates: List[str], cutoff: float = 0.5) -> List[str]:
    """Find close-match candidates for a misspelled attribute name.

    Combines difflib similarity with a camelcase-acronym fallback that catches
    abbreviations like GetPOS -> GetPartOfSpeech.
    """
    import difflib

    matches = difflib.get_close_matches(attr_name, candidates, n=3, cutoff=cutoff)
    if matches:
        return matches

    # Acronym fallback: uppercase letters in attr_name match candidate's
    # camelCase initials ONLY (e.g., POS in GetPOS -> initials of GetPartOfSpeech).
    # Issue #69: the previous implementation concatenated camelCase initials +
    # ALL uppercase letters of the candidate, which turned "PossibilityList" into
    # "PLPL" and falsely matched the "LP" in "LangProject". Using camelCase
    # initials alone is sufficient for the intended GetPOS -> GetPartOfSpeech
    # pattern and avoids the double-letter false-positive.
    upper_letters = "".join(c for c in attr_name if c.isupper())
    if len(upper_letters) < 2:
        return []
    acronym_hits = []
    for cand in candidates:
        initials = "".join(re.findall(r"(?:^|[a-z])([A-Z])", cand))
        if upper_letters in initials:
            acronym_hits.append(cand)
    return acronym_hits[:3]


# Issue #39: Python 3.10+ appends "Did you mean: 'X'?" to AttributeError /
# NameError messages. This is authoritative -- it reflects the attributes that
# actually exist on the live runtime object -- so for a typo (e.g. ILexDb has
# no 'EntriesOC', did you mean 'Entries') it beats any statically-guessed cast.
_PATTERN_PY_DID_YOU_MEAN = re.compile(r"Did you mean:?\s*'([^']+)'")


def extract_python_did_you_mean(error_msg: str) -> Optional[str]:
    """Pull the name out of Python's native "Did you mean: 'X'?" suffix.

    Returns the suggested name, or None if the error carries no such suffix.
    """
    if not error_msg:
        return None
    match = _PATTERN_PY_DID_YOU_MEAN.search(error_msg)
    return match.group(1) if match else None


def detect_unknown_attribute_error(error_msg: str, api_index: Optional[Any] = None) -> dict:
    """Detect AttributeErrors on Flexicon wrapper accessors and suggest correct names.

    Targets the common "namespace thrash" pattern where users guess at accessor or
    method names (project.LexEntries -> project.LexEntry, GetPOS -> GetPartOfSpeech).

    Also covers indexed LCM/flexicon interface members (issue #137): runtime
    ``PolymorphicAttributeError`` paths previously had no ``did_you_mean`` when
    the bad name was a plain typo on a concrete interface like ``ITsString``.

    Returns dict with:
      - has_suggestion: bool
      - object_type, attribute_name: parsed from the error
      - did_you_mean: list[str] of nearest valid names
      - suggestion: human-readable hint
    """
    pattern = r"'(\w+)'\s+object\s+has\s+no\s+attribute\s+'(\w+)'"
    match = re.search(pattern, error_msg)
    if not match:
        return {"has_suggestion": False}

    object_type, attr_name = match.groups()
    candidates: List[str] = []
    scope = ""

    if object_type in ("FLExProject", "FLExProjectImpl"):
        candidates = _project_accessors(api_index)
        scope = "project"
    elif object_type in KNOWN_OPERATIONS:
        candidates = _operation_method_names(api_index, object_type)
        scope = object_type
    else:
        # Issue #137: liblcm/flexicon index member lookup (post-#135 ITsString
        # family). Reuses the same member harvest as preflight typo detection.
        indexed = sorted(_interface_member_names(object_type, api_index))
        if indexed:
            candidates = indexed
            scope = object_type

    # Issue #84: the name that just raised can never be its own fix. Suggesting
    # it back ("project.LexSense is not an accessor -- did you mean
    # project.LexSense?") sends the reader in a loop and buries the real answer.
    candidates = [c for c in candidates if c != attr_name]
    if not candidates:
        return {"has_suggestion": False, "object_type": object_type, "attribute_name": attr_name}

    # Issue #69: check alias tables BEFORE fuzzy matching so authoritative
    # one-right-answer mappings always win over difflib's best guess.
    if scope == "project":
        # Raw LCM handle alias (e.g. LangProject -> lp) takes highest priority.
        if attr_name in PROJECT_RAW_HANDLE_ALIASES:
            alias = PROJECT_RAW_HANDLE_ALIASES[attr_name]
            return {
                "has_suggestion": True,
                "object_type": object_type,
                "attribute_name": attr_name,
                "did_you_mean": [alias],
                "suggestion": (
                    f"use project.{alias} (an ILangProject; same as "
                    f"project.project.LangProject in LCM)"
                    if alias == "lp"
                    else f"use project.{alias} instead of project.{attr_name}"
                ),
            }
        # Operations-shorthand alias (e.g. LexSense -> Senses).
        if attr_name in PROJECT_ACCESSOR_ALIASES:
            alias = PROJECT_ACCESSOR_ALIASES[attr_name]
            return {
                "has_suggestion": True,
                "object_type": object_type,
                "attribute_name": attr_name,
                "did_you_mean": [alias],
                "suggestion": (
                    f"'{attr_name}' is not a project accessor "
                    f"({attr_name}Operations has no same-named accessor). "
                    f"Use project.{alias} instead."
                ),
            }

    matches = _suggest_attribute_matches(attr_name, candidates)

    # Issue #69: apply the shared similarity floor to PROJECT ACCESSOR
    # suggestions.  The acronym fallback was the root cause of the LangProject
    # -> PossibilityLists false match, and fixing it (above) eliminates the
    # specific bug, but low-confidence difflib hits can still slip through for
    # project accessors.  For Operations METHOD suggestions the acronym path is
    # intentional (GetPOS -> GetPartOfSpeech) and the ratio between an acronym
    # and a long method name is legitimately low (e.g. ~0.57), so the floor
    # does not apply there.
    if scope == "project":
        import difflib as _dl
        matches = [
            m for m in matches
            if _dl.SequenceMatcher(None, attr_name.lower(), m.lower()).ratio()
            >= _MIN_SUGGESTION_RATIO
        ]
        if not matches:
            # No confident candidate -- point at discovery tools instead of guessing.
            return {
                "has_suggestion": True,
                "object_type": object_type,
                "attribute_name": attr_name,
                "did_you_mean": [],
                "suggestion": (
                    "No close match found. Use flextools_get_object_api(\"FLExProject\") "
                    "to browse valid project accessors, or flextools_search_by_capability "
                    "to find what you need."
                ),
            }
    elif not matches:
        return {
            "has_suggestion": True,
            "object_type": object_type,
            "attribute_name": attr_name,
            "did_you_mean": [],
            "suggestion": (
                f"No close match found. Use flextools_get_object_api(\"{scope}\") "
                f"to browse available methods."
            ),
        }

    # Issue #69 / #137: suppress low-confidence acronym-fallback matches.
    # Project scope already cleared the 0.6 floor above; Operations-method and
    # interface-member names use the lower member floor (GetPOS ->
    # GetPartOfSpeech ~0.57, get_WritingSystem -> get_Properties ~0.52).
    import difflib as _dl

    _filtered: List[str] = []
    for cand in matches:
        if _dl.SequenceMatcher(None, attr_name.lower(), cand.lower()).ratio() >= _MIN_MEMBER_SUGGESTION_RATIO:
            _filtered.append(cand)
    matches = _filtered
    if not matches:
        return {"has_suggestion": False, "object_type": object_type, "attribute_name": attr_name}

    if scope == "project":
        suggestion = f"'{attr_name}' is not a project accessor. Did you mean: {', '.join('project.' + m for m in matches)}?"
    elif scope.endswith("Operations"):
        suggestion = f"'{scope}.{attr_name}' is not a method on {scope}. Did you mean: {', '.join(scope + '.' + m for m in matches)}?"
    else:
        suggestion = (
            f"'{attr_name}' is not a member of {scope}. "
            f"Did you mean: {', '.join(f'{scope}.{m}' for m in matches)}?"
        )

    return {
        "has_suggestion": True,
        "object_type": object_type,
        "attribute_name": attr_name,
        "did_you_mean": matches,
        "suggestion": suggestion,
    }


# Issue #69: shared similarity floor applied by BOTH the runtime suggestion
# path (detect_unknown_attribute_error) and the preflight gate
# (detect_invalid_project_chains) before naming any "did you mean" candidate.
# A wrong-but-confident suggestion is worse than none: it reads as authoritative
# and sends the caller toward a name that has nothing to do with the real fix.
#
# Calibration: genuine typos we DO want to catch score >=0.78 (LexEntries ->
# LexEntry 0.78, ReversalEntrie -> ReversalEntries 0.97). The previous false
# LangProject -> PossibilityLists match was 0.15. Floor 0.6 leaves room for
# legitimate near-misses while rejecting the sub-0.5 acronym-fallback garbage
# that triggered issue #69.
#
# Previously _MIN_CHAIN_MATCH_RATIO = 0.5 (preflight only). Raised to 0.6 and
# promoted to a shared constant so both surfaces enforce the same floor.
_MIN_SUGGESTION_RATIO = 0.6
_MIN_CHAIN_MATCH_RATIO = _MIN_SUGGESTION_RATIO  # backwards-compat alias
# Floor for runtime Operations-method / interface-member suggestions (#137).
# Lower than the project-accessor floor: an abbreviation against a long member
# name is a legitimately low ratio, and the acronym fallback that caused #69
# is already restricted to camelCase initials.
_MIN_MEMBER_SUGGESTION_RATIO = 0.5

# PATTERN AUDIT (issue #69) — every fuzzy-match surface in src/flextoolsmcp/server
# that can name a "did you mean" candidate to the user:
#
# | Caller                                      | Location                 | Floor / guard                          |
# |---------------------------------------------|--------------------------|----------------------------------------|
# | detect_unknown_attribute_error (project)    | this file (alias+fuzzy)  | _MIN_SUGGESTION_RATIO (project scope)  |
# | detect_unknown_attribute_error (Ops method) | this file                | _MIN_MEMBER_SUGGESTION_RATIO (0.5; GetPOS~0.57 passes) |
# | detect_invalid_project_chains (accessor)    | this file                | _MIN_CHAIN_MATCH_RATIO                 |
# | detect_invalid_project_chains (method)      | this file                | _MIN_CHAIN_MATCH_RATIO                 |
# | detect_interface_attribute_typos            | this file                | _INTERFACE_TYPO_MIN_RATIO (= 0.6)      |
# | project_discovery.resolve_project_name      | project_discovery.py:262 | difflib cutoff=0.6 (project *names*,   |
# |                                             |                          | not API attrs; generation cutoff IS    |
# |                                             |                          | the floor — out of #69 scope)          |
#
# July #69 fix only floored preflight; August recurrence was the runtime path.
# When adding a new suggestion surface, add a row here and apply the floor.


def _guessed_operations_accessor_issue(
    node: ast.Attribute,
    attr: str,
    accessor_to_ops: Dict[str, str],
    accessors: Set[str],
) -> Dict[str, Any]:
    """invalid_api_chain issue for ``project.<Name>Operations`` (issue #304).

    An exact class -> accessor mapping from the index gets ratio 1.0 (one right
    answer, like PROJECT_ACCESSOR_ALIASES, so read-only auto-fix may apply it).
    Without one, nearby accessors (compared on the stem) are offered below the
    auto-fix threshold, and the issue still blocks: the attribute cannot exist.
    """
    ops_to_accessor: Dict[str, str] = {}
    for acc, ops in sorted(accessor_to_ops.items()):
        ops_to_accessor.setdefault(ops, acc)
    stem = attr[: -len("Operations")]
    mapped = ops_to_accessor.get(attr)
    if mapped:
        did_you_mean = [mapped]
        ratio = 1.0
        suggestion = (
            f"'project.{attr}' does not exist: FLExProject has no attribute "
            f"{attr!r}. {attr} is reached through its accessor -- use "
            f"project.{mapped} (no import needed)."
        )
    else:
        did_you_mean = _suggest_attribute_matches(stem, sorted(accessors), cutoff=0.6)
        import difflib as _dl
        ratio = (
            _dl.SequenceMatcher(None, stem.lower(), did_you_mean[0].lower()).ratio()
            if did_you_mean else 0.0
        )
        ratio = min(ratio, 0.89)  # never auto-fix a guess
        if did_you_mean:
            tail = "; did you mean " + ", ".join("project." + c for c in did_you_mean) + "?"
        else:
            tail = (
                ". Call flextools_search_by_capability(query='...') to find "
                "the right accessor."
            )
        suggestion = (
            f"'project.{attr}' does not exist: FLExProject has no attribute "
            f"{attr!r}. Accessors drop the Operations suffix and are usually "
            "plural (project.Wordforms, project.Senses)" + tail
        )
    return {
        "kind": "accessor",
        "expr": f"project.{attr}",
        "typo_attr": attr,
        "lineno": node.lineno,
        "col_offset": node.col_offset,
        "did_you_mean": did_you_mean,
        "match_ratio": ratio,
        "suggestion": suggestion,
    }


def detect_invalid_project_chains(code_tree: Optional[ast.AST], api_index: Optional[Any] = None) -> dict:
    """Pre-flight: scan AST for project.<X> / project.<X>.<Y> references and reject typos.

    Conservative by design: only rejects when difflib finds a HIGH-confidence
    (>=0.7) match against known accessor / method names, AND the measured
    similarity ratio of the top candidate clears _MIN_CHAIN_MATCH_RATIO (issue
    #69 -- suppress low-confidence acronym-fallback matches). If a name is
    unknown but has no confident close match, we let runtime handle it -- avoids
    false positives on dynamic / direct project methods we don't have in the
    index.

    Returns dict with:
      - has_invalid: bool
      - issues: list of dicts with kind/expr/did_you_mean/suggestion
      - suggestion: combined human-readable hint
    """
    if code_tree is None:
        return {"has_invalid": False, "issues": []}

    accessors = set(_project_accessors(api_index))
    # Direct project methods typically start with a verb prefix; treat names
    # with these prefixes as definitely-not-accessors (e.g., GetWritingSystems)
    # and skip them so we don't false-positive against the type-name accessors
    # (WritingSystem, LexEntry). Issue #34: removed blanket "Lexicon" skip --
    # replace it with an enumerated set of known Lexicon* method names so that
    # typos like LexiconGetSenses (should be LexiconGetSense) still get caught.
    method_prefixes = ("Get", "Set", "Has", "Is", "Add", "Remove", "Create",
                       "Delete", "Update", "Find", "Make", "Build", "To", "From")

    # Build enumerated set of known Lexicon* direct-project methods from index.
    # Only names actually in the index pass as valid; others get fuzzy-checked.
    known_lexicon_methods: Set[str] = set()
    # Issue #306 follow-up: project.<X> -> its real Operations class from the
    # index (Senses -> LexSenseOperations), not f"{X}Operations".
    accessor_to_ops = _accessor_to_ops_map(api_index)
    member_cache: Dict[str, Optional[Tuple[Dict[str, Dict[str, Any]], Set[str]]]] = {}
    if api_index is not None:
        flexicon = getattr(api_index, "flexicon", None) or {}
        flex_project = (flexicon.get("entities") or {}).get("FLExProject", {})
        for m in flex_project.get("methods", []):
            name = m.get("name", "")
            if name.startswith("Lexicon"):
                known_lexicon_methods.add(name)
    issues: List[Dict[str, Any]] = []

    for node in ast.walk(code_tree):
        if not isinstance(node, ast.Attribute):
            continue
        # project.<X>: node.value is Name('project')
        if isinstance(node.value, ast.Name) and node.value.id == "project":
            x = node.attr
            if x in accessors:
                continue
            # Issue #69: raw LCM handle names (LangProject, LexDb, …) that
            # Flexicon exposes under a different accessor name.  These are NOT
            # invalid -- code using the fallback pattern
            #   `project.lp if hasattr(project, "lp") else project.LangProject`
            # is correct and should not be hard-rejected.  Emit a NON-BLOCKING
            # advisory so callers learn the Flexicon name without being blocked.
            # match_ratio is intentionally set below 0.9 so the auto-fix rewrite
            # (which requires >=0.9) never rewrites a hasattr-guarded fallback.
            if x in PROJECT_RAW_HANDLE_ALIASES:
                correct = PROJECT_RAW_HANDLE_ALIASES[x]
                advisory_msg = (
                    f"'project.{x}' is not a valid accessor — use project.{correct} instead "
                    f"(ILangProject, always present). "
                    f"The hasattr guard here is safe but unnecessary for pyflexicon 4.x+."
                    if correct == "lp"
                    else (
                        f"'project.{x}' is not a valid accessor — use project.{correct} instead."
                    )
                )
                issues.append({
                    "kind": "advisory",
                    "expr": f"project.{x}",
                    "typo_attr": x,
                    "lineno": node.lineno,
                    "col_offset": node.col_offset,
                    "did_you_mean": [correct],
                    "match_ratio": 0.5,  # below 0.9 => auto-fix skips this
                    "suggestion": advisory_msg,
                    "blocking": False,
                })
                continue
            # Issue #84: Operations-shorthand names that FLExProject does not
            # actually expose. There is exactly one right answer, so skip the
            # fuzzy path -- ratio 1.0 also lets auto-fix apply the rewrite.
            if x in PROJECT_ACCESSOR_ALIASES:
                correct = PROJECT_ACCESSOR_ALIASES[x]
                issues.append({
                    "kind": "accessor",
                    "expr": f"project.{x}",
                    "typo_attr": x,
                    "lineno": node.lineno,
                    "col_offset": node.col_offset,
                    "did_you_mean": [correct],
                    "match_ratio": 1.0,
                    "suggestion": (
                        f"'project.{x}' does not exist on FLExProject "
                        f"({x}Operations has no same-named accessor). "
                        f"Use project.{correct} instead."
                    ),
                })
                continue
            # Issue #304: `project.WordformOperations` -- a class name guessed as
            # an accessor. FLExProject has no attribute ending in "Operations",
            # so this always fails at runtime; the fuzzy path below missed it
            # (WordformOperations vs Wordforms is ~0.6). Map the class to its
            # facade accessor through the index (WordformOperations ->
            # project.Wordforms) and reject even when there is no mapping.
            if x.endswith("Operations") and len(x) > len("Operations"):
                issues.append(_guessed_operations_accessor_issue(
                    node, x, accessor_to_ops, accessors
                ))
                continue
            if x.startswith(method_prefixes):
                continue  # Looks like a direct project method, not an accessor typo
            # Issue #34: Lexicon* names only skip if they're a known indexed method.
            # Unknown Lexicon* names (e.g. LexiconGetSenses typo) fall through.
            if x.startswith("Lexicon") and x in known_lexicon_methods:
                continue
            # Only reject if a *high-confidence* close match exists in the accessor set.
            # Otherwise this might be a direct project method we don't enumerate.
            close = _suggest_attribute_matches(x, list(accessors), cutoff=0.7)
            if close:
                # Compute actual ratio for the top candidate so auto-fix can
                # enforce the >=0.9 threshold (issue #46).
                import difflib as _dl
                _ratio = _dl.SequenceMatcher(None, x.lower(), close[0].lower()).ratio()
                if _ratio < _MIN_CHAIN_MATCH_RATIO:
                    # Issue #69: low-confidence match (typically from the acronym
                    # fallback) -- don't reject valid code toward a wrong name.
                    continue
                issues.append({
                    "kind": "accessor",
                    "expr": f"project.{x}",
                    "typo_attr": x,
                    "lineno": node.lineno,
                    "col_offset": node.col_offset,
                    "did_you_mean": close,
                    "match_ratio": _ratio,
                    "suggestion": f"'project.{x}' is not a valid accessor. Did you mean: {', '.join('project.' + c for c in close)}?",
                })
        # project.<X>.<Y>: node.value is Attribute(value=Name('project'), attr=X)
        elif (
            isinstance(node.value, ast.Attribute)
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id == "project"
        ):
            x = node.value.attr
            y = node.attr
            if x not in accessors:
                continue  # outer accessor will be flagged separately if invalid
            # Issue #306 follow-up: `f"{x}Operations"` named a class that does
            # not exist for most accessors (Senses, Wordforms, PhonRules, ...),
            # so typos on them were never caught; and an own-methods-only
            # lookup would misread inherited calls (MoveUp, Sort on
            # BaseOperations). Resolve the class through the index and use
            # the same base-class-aware, decidability-checked member lookup
            # as the unknown_method gate, so the two gates agree.
            ops_class = accessor_to_ops.get(x) or f"{x}Operations"
            if ops_class not in member_cache:
                member_cache[ops_class] = _ops_class_member_records(api_index, ops_class)
            members = member_cache[ops_class]
            if not _ops_class_membership_decidable(ops_class, members):
                continue
            member_methods, member_props = members
            if y in member_methods or y in member_props:
                continue
            methods = [m for m in member_methods if not m.startswith("_")]
            # Issue #306 QC: same #32 rule as the unknown_method gate -- a
            # Get*/Find*/... name may be a getter newer than the index
            # (`GetGlossText` next to an indexed GetGloss), so it only blocks
            # (or is auto-fixed) when it is a confident typo of a real one.
            if y.startswith(_UNINDEXED_READONLY_PREFIXES) and not _has_confident_member_typo_match(y, methods):
                continue
            close = _suggest_attribute_matches(y, methods, cutoff=0.7)
            if close:
                import difflib as _dl
                _ratio = _dl.SequenceMatcher(None, y.lower(), close[0].lower()).ratio()
                if _ratio < _MIN_CHAIN_MATCH_RATIO:
                    # Issue #69: low-confidence match -- leave for runtime.
                    continue
                issues.append({
                    "kind": "method",
                    "expr": f"project.{x}.{y}",
                    "typo_attr": y,
                    "lineno": node.lineno,
                    "col_offset": node.col_offset,
                    "did_you_mean": close,
                    "match_ratio": _ratio,
                    "suggestion": f"'{y}' is not a method on {ops_class}. Did you mean: {', '.join(f'project.{x}.{c}' for c in close)}?",
                })

    # Deduplicate by expression (same typo can appear many times)
    seen = set()
    unique_issues: List[Dict[str, Any]] = []
    for issue in issues:
        if issue["expr"] in seen:
            continue
        seen.add(issue["expr"])
        unique_issues.append(issue)

    if not unique_issues:
        return {"has_invalid": False, "issues": []}

    # has_invalid is True only when at least one BLOCKING issue is present.
    # Advisory issues (kind="advisory", blocking=False) are informational; they
    # appear in `issues` but do not cause a preflight rejection on their own.
    has_blocking = any(i.get("blocking", True) for i in unique_issues)
    return {
        "has_invalid": has_blocking,
        "issues": unique_issues,
        "suggestion": " ".join(i["suggestion"] for i in unique_issues),
    }


# Issue #39: high-confidence typo threshold for interface-attribute access
# (ILexDb.EntriesOC -> Entries, FLExProject.InflectionFeature -> InflectionFeatures).
# Mirrors the cutoff/ratio-floor pairing already used by
# detect_invalid_project_chains -- cutoff gates difflib's candidate search,
# the ratio floor additionally guards against low-confidence acronym-fallback
# matches slipping through as a "confident" rewrite.
_INTERFACE_TYPO_CUTOFF = 0.7
_INTERFACE_TYPO_MIN_RATIO = 0.6


def _interface_member_names(interface: str, api_index: Optional[Any], _depth: int = 0) -> Set[str]:
    """Real property + method names for `interface`, plus one hop of its
    declared parent interfaces (so inherited members like ICmObject's don't
    false-positive as typos on a derived interface).

    Searches liblcm first (the authoritative source for raw LCM interfaces
    like ILexDb), then flexicon (for wrapper-level entities). Returns an
    empty set if the interface isn't found in any indexed source -- callers
    treat that as "unknown interface, can't check" rather than "typo".
    """
    if api_index is None or not interface:
        return set()
    names: Set[str] = set()
    entity = None
    for attr in ("liblcm", "flexicon", "flexlibs_stable"):
        source_data = getattr(api_index, attr, None)
        if not source_data:
            continue
        entities = source_data.get("entities", {}) or {}
        if interface in entities:
            entity = entities[interface]
            break
    if entity is None:
        return set()
    for p in entity.get("properties", []) or []:
        if p.get("name"):
            names.add(p["name"])
    for m in entity.get("methods", []) or []:
        if m.get("name"):
            names.add(m["name"])
    if _depth == 0:
        for parent in entity.get("interfaces", []) or []:
            names |= _interface_member_names(parent, api_index, _depth=1)
    return names


def _misplaced_member_issue(
    node: ast.Attribute, attr: str, interfaces: List[str]
) -> Optional[Dict[str, Any]]:
    """Issue dict (detect_interface_attribute_typos shape) for a curated
    misplaced member on a statically typed receiver, or None."""
    try:
        from ..curated_deprecations import misplaced_member
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from curated_deprecations import misplaced_member
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc
    for iface in interfaces:
        info = misplaced_member(iface, attr)
        if info is None:
            continue
        try:
            receiver_src = ast.unparse(node.value)
        except Exception:
            receiver_src = iface
        paths = info.get("correct_paths", [])
        rewrite_paths = [
            p.replace(f"{iface}.", f"{receiver_src}.", 1) for p in paths
        ]
        suggestion = (
            f"{info['hint']} Replace `{receiver_src}.{attr}` with "
            f"{' and '.join('`' + p + '`' for p in rewrite_paths)}."
        )
        return {
            "kind": "misplaced_member",
            "expr": f"{iface}.{attr}",
            "property": attr,
            "line": node.lineno,
            "col_offset": node.col_offset,
            "pattern": f"{receiver_src}.{attr}",
            "found_at": f"{receiver_src}.{attr}",
            "object_type": iface,
            "typo_attr": attr,
            # Deliberately NOT a bare member name: the fix is a path on a
            # different object (see curated_deprecations.MISPLACED_MEMBERS).
            "did_you_mean": rewrite_paths,
            "correct_owner": info.get("correct_owner"),
            "correct_paths": paths,
            "deprecation_id": info.get("deprecation_id"),
            "missing_on": [iface],
            "available_on": [info.get("correct_owner")] if info.get("correct_owner") else [],
            "fix": suggestion,
            "flexicon_helper": suggestion,
            "severity": "error",
            # No mechanical rewrite: one attribute becomes a loop over forms.
            "rewrite": None,
            "imports_needed": [],
            "cast_interface": None,
            "suggestion": suggestion,
        }
    return None


def detect_interface_attribute_typos(
    code_tree: Optional[ast.AST], api_index: Optional[Any] = None
) -> dict:
    """Pre-flight: catch high-confidence attribute typos on a statically-typed
    receiver (`ILexDb.EntriesOC` -> `Entries`, `fp.InflectionFeature` where
    `fp = FLExProject(...)` -> `InflectionFeatures`), BEFORE execution.

    Issue #39: previously, this class of mistake was only caught by Python's
    own runtime "Did you mean" AttributeError suffix -- after the code had
    already opened an LCM transaction and crashed. Worse, the runtime hint
    told the AI to "resubmit; preflight should now catch it," but
    detect_casting_needs' casting_index lookup only flags properties that
    genuinely require a cast (i.e. exist elsewhere but not on the base type)
    -- a pure typo like `EntriesOC` doesn't exist ANYWHERE, so casting_props
    lookup silently misses it and preflight passes again, wasting a second
    round-trip on the identical crash.

    Only fires for receivers with a STATICALLY KNOWN interface:
      - an inline cast call: `ILexDb(x).EntriesOC`
      - a Name previously bound by a cast alias: `lexdb = ILexDb(x); lexdb.EntriesOC`
      - a for-loop target with a non-polymorphic ``element_type`` from the
        flexicon index (issue #127), e.g. ``for s in project.LexEntry.
        GetSenses(entry): s.Glosss``
    Untyped receivers (`obj.EntriesOC` with no cast in scope) are left alone --
    there's no interface to check the attribute against, and flagging one
    would require the same return-type inference the casting gate
    deliberately avoids.

    Conservative like detect_invalid_project_chains: only rejects when
    difflib finds a HIGH-confidence match (>=_INTERFACE_TYPO_CUTOFF) against
    the receiver interface's real property + method names, AND the measured
    ratio clears _INTERFACE_TYPO_MIN_RATIO. Members already covered by the
    universal casting whitelist (Guid/Hvo/ClassID/ClassName, Best*Alternative)
    are skipped -- they're never typos, by construction. Unrecognized
    interfaces or attributes with no confident match fall through to runtime,
    same conservative posture as every other preflight typo gate.

    Returns dict with:
      - has_typos: bool
      - issues: list of dicts with kind/expr/typo_attr/object_type/
        did_you_mean/rewrite/imports_needed/lineno/suggestion
      - suggestion: combined human-readable hint
    """
    result = {"has_typos": False, "issues": [], "suggestion": ""}
    if code_tree is None or api_index is None:
        return result

    assigns, _, bindings = _collect_assign_call_nodes(code_tree)
    facade_names = _resolve_facade_names(assigns + bindings, api_index)
    operations_aliases, cast_aliases = _resolve_alias_maps(
        assigns + bindings, facade_names, _accessor_to_ops_map(api_index)
    )
    loop_element_types = _build_loop_element_types(
        code_tree, api_index, operations_aliases, facade_names
    )
    # Issue #97 Bug 2: cast_aliases above is a single whole-function dict, so
    # mutually exclusive if/elif/else branches that cast the SAME variable
    # name to different interfaces collapse onto whichever branch assigned
    # last in document order -- misattributing every earlier branch's usage
    # to the LAST branch's interface (reported as e.g. "'SlotsRC' does not
    # exist on 'IMoUnclassifiedAffixMsa'" for a property that's actually
    # valid on an EARLIER branch's own cast). _resolve_cast_type_at walks
    # outward through the enclosing body/orelse lists instead, so a sibling
    # branch's assignment is never visible while resolving this branch's
    # usage. Only build the parent map when there's at least one cast alias
    # to resolve (cheap short-circuit for the common no-casts case).
    parents: Dict[ast.AST, ast.AST] = _build_parent_map(code_tree) if cast_aliases else {}
    # P1-1 candidate-union fallback (see module comment above
    # `_build_cast_candidate_set`): built PER USAGE, scoped to that usage's
    # lexical scope chain, only when positional resolution fails below --
    # cycle 6 fix for the cross-function leak (a whole-tree build here would
    # let a cast+typo in an unrelated function satisfy this one).

    issues: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()
    for node in ast.walk(code_tree):
        if not isinstance(node, ast.Attribute):
            continue
        attr = node.attr
        if attr in _CASTING_ALWAYS_SAFE_MEMBERS or _is_multistring_value_member(attr):
            continue

        resolved_interfaces: List[str] = []
        if isinstance(node.value, ast.Name) and node.value.id in cast_aliases:
            positional = _resolve_cast_type_at(node.value, parents, node.value.id)
            if positional is not None:
                # Preferred path: branch-aware resolution confidently
                # picked a single interface -- behave exactly as before
                # the P1-1 fix.
                resolved_interfaces = [positional]
            else:
                # Positional resolution couldn't confidently attribute a
                # single interface (e.g. cast in one `if`/`for`/`try` arm,
                # used in a sibling arm or after). Fall back to the union
                # of every interface this name is EVER cast to WITHIN THIS
                # USAGE'S LEXICAL SCOPE CHAIN (see `_build_cast_candidate_set`),
                # rather than dropping the check entirely -- dropping it is
                # exactly the P1-1 false-negative regression this fix closes,
                # and a whole-tree union is exactly the cross-function leak
                # cycle 6 fixes.
                scoped_candidates = _build_cast_candidate_set(node.value, parents, code_tree)
                resolved_interfaces = sorted(scoped_candidates.get(node.value.id, ()))
        elif isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
            fid = node.value.func.id
            if len(fid) >= 2 and fid[0] == "I" and fid[1].isupper():
                resolved_interfaces = [fid]

        # Issue #127: loop targets with a non-polymorphic element_type are as
        # statically typed as an explicit cast (e.g. GetSenses -> ILexSense).
        if not resolved_interfaces and isinstance(node.value, ast.Name):
            _loop_binding = loop_element_types.get((node.lineno, node.value.id))
            if _loop_binding is not None and not _loop_binding[1]:
                resolved_interfaces = [_loop_binding[0]]

        if not resolved_interfaces:
            continue

        members: Set[str] = set()
        for iface in resolved_interfaces:
            members |= _interface_member_names(iface, api_index)

        # Curated "right member, wrong object" hints (curated_deprecations.
        # MISPLACED_MEMBERS), e.g. `entry.IsAbstract` -- the mistake made
        # when migrating off the deprecated ILexEntry.DoNotUseForParsing.
        # IsAbstract is on IMoForm, so neither a spelling suggestion nor a
        # cast of the entry is the fix; point at the forms instead.
        if attr not in members:
            misplaced = _misplaced_member_issue(node, attr, resolved_interfaces)
            if misplaced is not None:
                dedup_key = (misplaced["expr"], "misplaced")
                if dedup_key not in seen:
                    seen.add(dedup_key)
                    issues.append(misplaced)
                continue

        if not members or attr in members:
            # Unknown interface(s) (can't check), OR the attribute exists
            # on at least one candidate -- flag only if it exists on NONE,
            # per the lead's ruling.
            continue

        close = _suggest_attribute_matches(attr, list(members), cutoff=_INTERFACE_TYPO_CUTOFF)
        if not close:
            continue  # no confident match -- leave for runtime, don't guess wrong

        ratio = _dl_ratio(attr, close[0])
        if ratio < _INTERFACE_TYPO_MIN_RATIO:
            continue

        primary_interface = resolved_interfaces[0]
        if len(resolved_interfaces) == 1:
            on_clause = f"'{primary_interface}'"
        else:
            # Issue #97 / Swahili audit P2-2: never synthesize a slash-joined
            # pseudo-interface (e.g. ILexEntry/ILexSense) -- no index entry
            # uses that label.
            on_clause = " or ".join(f"'{iface}'" for iface in resolved_interfaces)
        try:
            receiver_src = ast.unparse(node.value)
        except Exception:
            receiver_src = primary_interface
        rewrite = f"{receiver_src}.{close[0]}"
        expr = f"{receiver_src}.{attr}"
        dedup_key = (expr, close[0])
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        suggestion = (
            f"'{attr}' does not exist on {on_clause}. Did you mean: "
            f"{', '.join(f'`{receiver_src}.{c}`' for c in close)}? "
            f"Replace with `{rewrite}`."
        )
        issues.append({
            # Field names match detect_casting_needs()'s issue shape (kind
            # excepted) so the two sources merge into one casting_issues list
            # at the execution.py call site without a translation step.
            "kind": "interface_attribute_typo",
            "expr": expr,
            "property": attr,
            "line": node.lineno,
            "col_offset": node.col_offset,
            "pattern": f"{receiver_src}.{attr}",
            "found_at": f"{receiver_src}.{attr}",
            "object_type": primary_interface,
            "typo_attr": attr,
            "did_you_mean": close,
            "match_ratio": ratio,
            "missing_on": list(resolved_interfaces),
            "available_on": list(resolved_interfaces),
            "fix": suggestion,
            "flexicon_helper": suggestion,
            "severity": "error",
            "rewrite": rewrite,
            "imports_needed": [],
            "cast_interface": None,
            "suggestion": suggestion,
        })

    if not issues:
        return result

    return {
        "has_typos": True,
        "issues": issues,
        "suggestion": " ".join(i["suggestion"] for i in issues),
    }


def _dl_ratio(a: str, b: str) -> float:
    """Thin wrapper so callers don't need to import difflib themselves."""
    import difflib
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _accessor_to_ops_map(api_index: Optional[Any]) -> Dict[str, str]:
    """Map project.<accessor> name -> Operations class name from the API index.

    Used to figure out what entity a `project.Senses.GetAll()` call actually needs
    discovered (LexSenseOperations) -- a naive `f"{accessor}Operations"` is wrong
    for most accessors because flexicon names diverge (Senses->LexSense, Wordforms->
    WfiWordform, PhonRules->PhonologicalRule, ...).
    """
    if api_index is None:
        return {}
    flexicon = getattr(api_index, "flexicon", None) or {}
    entities = flexicon.get("entities") or {}
    fp = entities.get("FLExProject", {})
    mapping: Dict[str, str] = {}
    for prop in fp.get("properties", []) or []:
        name = prop.get("name") or ""
        ret = prop.get("return_type") or ""
        if name and ret.endswith("Operations"):
            mapping[name] = _resolve_ops_alias(ret, entities)
    return mapping


def _resolve_ops_alias(ops_class: str, entities: Dict[str, Any]) -> str:
    """The indexed class an accessor's documented return type names (#304).

    FLExProject documents some accessors with an import alias rather than
    the class name: ``Wordforms`` returns ``WfiWordformOperations``, which is
    ``WordformOperations`` imported under another name -- no index entry has
    that name, so every gate keyed on the accessor's class (chain typos,
    unknown_method, access_path) silently skipped project.Wordforms (called
    out in PR #342). When the documented name is not an indexed entity, use
    the longest indexed Operations class it ends with; otherwise keep it.
    """
    if not entities or ops_class in entities:
        return ops_class
    candidates = [
        e for e in entities
        if e.endswith("Operations") and len(e) > len("Operations") and ops_class.endswith(e)
    ]
    return max(candidates, key=len) if candidates else ops_class


_IFACE_NAME_RE = re.compile(r"\bI[A-Z][A-Za-z]+\b")


def _param_accepted_ifaces(
    api_index: Optional[Any],
    ops_class: str,
    method_name: str,
    position: Optional[int],
    keyword: Optional[str],
    known_ifaces: Set[str],
) -> List[str]:
    """Interfaces one argument of ``<ops_class>.<method_name>`` is documented to take.

    Read from the flexicon index parameter ``type`` and ``description`` (e.g.
    SegmentOperations.GetAll's ``paragraph_or_hvo``: "The IStTxtPara object or
    HVO."), keeping only names that are real LCM interfaces. An empty list
    means the index doesn't say, so the caller falls back to the interface
    implied by the Operations class name.
    """
    if api_index is None:
        return []
    flexicon = getattr(api_index, "flexicon", None) or {}
    entity = (flexicon.get("entities") or {}).get(ops_class) or {}
    for meth in entity.get("methods", []) or []:
        if meth.get("name") != method_name:
            continue
        params = meth.get("parameters") or []
        param = None
        if keyword is not None:
            param = next((p for p in params if p.get("name") == keyword), None)
        elif position is not None and position < len(params):
            param = params[position]
        if not param:
            return []
        text = f"{param.get('type') or ''} {param.get('description') or ''}"
        found = [n for n in _IFACE_NAME_RE.findall(text) if n in known_ifaces]
        return list(dict.fromkeys(found))
    return []


# Issue #130: variables that hold a flexicon FLExProject facade -------------
#
# `project` is the name the runner pre-injects, but flexicon 4.7.0 documents
# the PORTABLE module shape as attaching a facade to the host's project:
#
#     fx = FLExProject.FromOpenProject(project)
#     fx.LexEntry.SetLexemeForm(entry, "...")
#
# A receiver test spelled `receiver.value.id == "project"` sees none of that,
# so `fx.LexEntry` never resolved to LexEntryOperations, the mutating call on
# it was never looked up in the index, and `certify_script_readonly` reported
# an UNGUARDED write as certified read-only -- every write gate passed. That
# is issue #130, and it landed on exactly the shape users are told to adopt.
#
# `FromOpenProject` carries no return annotation upstream, so the generated
# index records `return_type: ''` for it. Typing the assignment target off an
# EMPTY (or entirely absent) return type is therefore deliberate, and it is
# the safe direction: a wrongly-typed facade variable can only ever produce a
# spurious mutation warning, whereas an untyped one silently disarms the gate.
FACADE_ENTITY = "FLExProject"

# Facade names that exist without any assignment: the runner injects
# `project` into the module namespace before the script runs.
_FACADE_INJECTED_NAMES = frozenset({"project"})

# Method-name prefixes that are unambiguously read-only, in the spirit of
# issue #32's index-miss heuristic. Used by `_is_facade_producing_call` to
# avoid typing the result of a read-only FLExProject classmethod (e.g.
# `FLExProject.GetProjectNames()`, which returns a list of names) as a facade
# merely because its return type is unannotated. Deliberately a separate tuple
# from the local one in `certify_script_readonly`: this one also covers `List`,
# which matters for a classmethod name but would widen that gate's
# unknown-method handling if folded into it.
_READONLY_METHOD_PREFIXES = ("Get", "Find", "Is", "Has", "Count", "Contains", "List")


# Cycle 2 / Finding B: the sibling binding forms that bind a name to a value
# just as surely as `ast.Assign` does, but that Steps below used to walk past
# entirely because `_collect_assign_call_nodes` only ever collected Assign
# nodes:
#     fx: FLExProject = FLExProject.FromOpenProject(project)   (AnnAssign)
#     if (fx := FLExProject.FromOpenProject(project)):         (NamedExpr)
#     for ops in (...):                                        (For)
#     with ... as fx:                                          (withitem)
# `_BindingNode` is consumed ONLY by `_resolve_facade_names` / `_resolve_alias_maps`
# (via the widened `_iter_assign_pairs` below) -- `_find_cast_alias_property_writes`
# and `_iter_assign_pairs`'s own tuple-unpacking special case both still assume
# `.targets`, so `_collect_assign_call_nodes` keeps returning a SEPARATE,
# unchanged `List[ast.Assign]` for those; see its docstring.
_BindingNode = Union[ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.For, ast.withitem]


def _iter_assign_pairs(node: _BindingNode) -> Iterator[Tuple[ast.AST, ast.AST]]:
    """Yield (target, value) pairs for one binding node, unpacking same-arity
    Assign tuples.

    `lex, lists = fx.LexEntry, fx.PossibilityLists` yields two pairs, so each
    name binds to its OWN right-hand side instead of the whole tuple -- issue
    #130's scope table row 5, which went undetected for exactly this reason.

    Mismatched arity, starred targets and non-tuple right-hand sides fall back
    to yielding the whole RHS once per target (`a = b = expr`), which every
    caller already treats as unresolvable unless the RHS is a shape it knows.

    Cycle 2 / Finding B widens this beyond plain `ast.Assign` to the sibling
    binding forms flexicon scripts also use to reach a facade or an Operations
    instance:

      - `ast.AnnAssign`  (`fx: FLExProject = ...`)  -- `.value` is None for a
        bare annotation (`fx: FLExProject` with no `=`); skipped, since
        nothing was actually bound at runtime.
      - `ast.NamedExpr`  (`if (fx := FLExProject.FromOpenProject(project)):`)
      - `ast.For`        (`for ops in (...):`) -- DELIBERATELY treats the loop
        TARGET as bound to the whole ITERABLE expression, which is semantically
        wrong for the common case (`for entry in fx.LexEntry.GetAll():` does
        NOT bind `entry` to a `LexEntryOperations` instance, it binds it to one
        element of whatever GetAll() returns). Over-typing here is the safe
        direction per issue #8 ("false positives are safer than false
        negatives"): worst case a loop variable gets treated as an operations
        alias it isn't, costing a spurious mutation warning -- never a missed
        one. This is a completely separate signal from the per-element
        `loop_element_types` dataflow `detect_casting_needs` already builds
        for for-loop/comprehension targets (issue #121, near line 4880): that
        dataflow types the loop ELEMENT from indexed `element_type`/
        `polymorphic` method metadata and is keyed by `(line, name)`; this one
        types the loop NAME itself from the RHS shape and feeds a
        whole-function `operations_aliases`/`cast_aliases`/facade-name dict.
        They write to disjoint dicts and are consumed by disjoint call sites,
        so there is no key collision -- only, in principle, two independent
        opinions about the same name, which is unavoidable given issue #8's
        stated preference.
      - `ast.withitem`   (`with ... as fx:`) -- `.optional_vars` is None for a
        bare `with expr:`; skipped.
    """
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if (
                isinstance(target, ast.Tuple)
                and isinstance(node.value, ast.Tuple)
                and len(target.elts) == len(node.value.elts)
                and not any(isinstance(elt, ast.Starred) for elt in target.elts)
            ):
                yield from zip(target.elts, node.value.elts, strict=True)
            else:
                yield target, node.value
        return
    if isinstance(node, ast.AnnAssign):
        if node.value is not None:
            yield node.target, node.value
        return
    if isinstance(node, ast.NamedExpr):
        yield node.target, node.value
        return
    if isinstance(node, ast.For):
        yield node.target, node.iter
        return
    if isinstance(node, ast.withitem):
        if node.optional_vars is not None:
            yield node.optional_vars, node.context_expr
        return


def _facade_method_return_type(
    api_index: Optional[Any], method_name: str
) -> Optional[str]:
    """Indexed `return_type` for `FLExProject.<method_name>`.

    Returns "" for a method the index knows but whose return type is
    unannotated upstream (`FromOpenProject`), and None for a method the index
    has never heard of (a newer bridge constructor read against a stale
    index). `_is_facade_producing_call` deliberately treats both the same way.
    """
    if api_index is None:
        return None
    flexicon = getattr(api_index, "flexicon", None) or {}
    fp = (flexicon.get("entities") or {}).get(FACADE_ENTITY, {})
    for method in fp.get("methods", []) or []:
        if method.get("name") == method_name:
            return method.get("return_type") or ""
    return None


def _is_facade_producing_call(node: ast.Call, api_index: Optional[Any]) -> bool:
    """True when this call yields a flexicon FLExProject facade.

    Recognized:
      FLExProject()                      -- direct construction
      FLExProject.FromOpenProject(...)   -- the documented bridge constructor
      FLExProject.<any non-read-only>()  -- future bridge constructors, whose
                                            return type is unannotated or not
                                            yet in the index
    """
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == FACADE_ENTITY
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if func.value.id != FACADE_ENTITY:
            return False
        if func.attr.startswith(_READONLY_METHOD_PREFIXES):
            return False
        return _facade_method_return_type(api_index, func.attr) in (
            None,
            "",
            FACADE_ENTITY,
        )
    return False


def _resolve_facade_names(
    assigns: List[_BindingNode], api_index: Optional[Any] = None
) -> Set[str]:
    """Names bound to a flexicon FLExProject facade, plus injected `project`.

    Grows to a fixed point so a rebind chain resolves regardless of the order
    `ast.walk` happened to hand us the assignments:

        fx = FLExProject.FromOpenProject(project)
        p  = fx                       # -> also a facade

    Like `_resolve_alias_maps`, this deliberately never RETRACTS a name on
    reassignment: over-typing costs a spurious mutation warning, under-typing
    costs the write gate (issue #130).
    """
    facades: Set[str] = set(_FACADE_INJECTED_NAMES)
    changed = True
    while changed:
        changed = False
        for node in assigns:
            for target, value in _iter_assign_pairs(node):
                if not isinstance(target, ast.Name) or target.id in facades:
                    continue
                if isinstance(value, ast.Call) and _is_facade_producing_call(
                    value, api_index
                ):
                    facades.add(target.id)
                    changed = True
                elif isinstance(value, ast.Name) and value.id in facades:
                    facades.add(target.id)
                    changed = True
    return facades


def _resolve_receiver_ops_class(
    receiver: ast.AST,
    accessor_to_ops: Dict[str, str],
    operations_aliases: Dict[str, str],
    facade_names: Optional[Set[str]] = None,
) -> Optional[str]:
    """Resolve an Operations class name for a call receiver AST node.

    Handles the shapes flexicon call sites use:
      <facade>.<Accessor>              -> via accessor_to_ops (index-derived)
      <OpsClass>(project)              -> inline construction, read off the call
      alias (x = <OpsClass>(project))  -> via operations_aliases

    `<facade>` is any name in `facade_names`: `project` plus whatever
    `_resolve_facade_names` bound to a FLExProject (issue #130). Passing None
    keeps the pre-#130 behavior of recognizing only the injected `project`.

    Issue #121: shared by `detect_casting_needs`' loop-target dataflow (both
    the for-loop iter binding and the Rule B argument-position check). This
    mirrors -- but deliberately does not replace -- the private
    `_resolve_ops_class` closure inside `detect_hvo_literal_args` (issue
    #103), which predates this helper; left untouched there to avoid
    regression risk on that gate's own test suite.
    """
    facades = _FACADE_INJECTED_NAMES if facade_names is None else facade_names
    if (
        isinstance(receiver, ast.Attribute)
        and isinstance(receiver.value, ast.Name)
        and receiver.value.id in facades
    ):
        return accessor_to_ops.get(receiver.attr)
    if isinstance(receiver, ast.Call) and isinstance(receiver.func, ast.Name):
        if receiver.func.id.endswith("Operations"):
            return receiver.func.id
    if isinstance(receiver, ast.Name) and receiver.id in operations_aliases:
        return operations_aliases[receiver.id]
    return None


def _method_element_type(
    api_index: Optional[Any], operations_class: str, method_name: str
) -> Optional[Tuple[str, bool]]:
    """(element_type, polymorphic) for `operations_class.method_name`'s
    return value, per the (optional, issue #121) `element_type`/
    `polymorphic` keys on flexicon method records. Returns None when
    unresolved OR when the index hasn't been annotated with these keys yet
    -- callers must treat None as "no information", not "not polymorphic",
    so degrading gracefully against an un-annotated index is automatic.

    Mirrors `_method_param_names`'s lookup shape (issue #103); kept as a
    separate function because callers want a different miss value (None,
    not []) and a 2-tuple instead of a bare list.
    """
    if api_index is None:
        return None
    flexicon = getattr(api_index, "flexicon", None) or {}
    entity = (flexicon.get("entities") or {}).get(operations_class, {})
    for m in entity.get("methods", []) or []:
        if m.get("name") == method_name:
            element_type = m.get("element_type")
            if not element_type:
                return None
            return element_type, bool(m.get("polymorphic", False))
    return None


def _first_reassignment_line(
    body: List[ast.stmt], var_name: str, after_line: int
) -> Optional[int]:
    """Earliest line (strictly after `after_line`) where `var_name` is
    reassigned anywhere within `body` (including nested if/for/with/try
    blocks -- NOT crossing into a nested function/class def), or None if
    there's no such reassignment.

    Issue #121 remediation (defect 2): `detect_casting_needs`'s loop-target
    dataflow used to blanket-bind a for-loop target's polymorphic
    element_type for EVERY line from the `for` to the loop's end, with no
    invalidation on reassignment -- so `c = ILexEntry(c)` inside the loop
    body did not stop later lines from still being treated as polymorphic.
    Used to cap the bound line RANGE at the reassignment, not to prove
    what the variable becomes (Rule A/B's own cast-machinery consultation
    handles that); deliberately conservative (over-narrowing the range is
    the safe-for-false-positives direction here) -- a reassignment
    anywhere in the body, even inside a single `if` branch, drops the
    binding for every line after it, rather than trying to prove which
    branch actually executes.
    """
    best: Optional[int] = None
    for stmt in body:
        for node in ast.walk(stmt):
            targets: List[ast.AST] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            else:
                continue
            for t in targets:
                if (
                    isinstance(t, ast.Name)
                    and t.id == var_name
                    and node.lineno > after_line
                ):
                    if best is None or node.lineno < best:
                        best = node.lineno
    return best


def _build_loop_element_types(
    tree: ast.AST,
    api_index: Optional[Any],
    operations_aliases: Dict[str, str],
    facade_names: Set[str],
    *,
    casting_index: Optional[Dict[str, Any]] = None,
) -> Dict[Tuple[int, str], Tuple[str, bool]]:
    """(line_num, var_name) -> (element_type, is_polymorphic) for for-loop
    and comprehension targets (every generator, issue #308).

    Shared by ``detect_casting_needs`` (issue #121) and
    ``detect_interface_attribute_typos`` (issue #127).
    """
    loop_element_types: Dict[Tuple[int, str], Tuple[str, bool]] = {}

    def _bind_loop_target(
        target: ast.AST,
        start_line: int,
        end_line: int,
        elem_type: str,
        poly: bool,
        body: Optional[List[ast.stmt]] = None,
    ) -> None:
        if not isinstance(target, ast.Name):
            return
        if body:
            _reassign_line = _first_reassignment_line(body, target.id, start_line)
            if _reassign_line is not None:
                end_line = min(end_line, _reassign_line - 1)
        for _ln in range(start_line, end_line + 1):
            loop_element_types[(_ln, target.id)] = (elem_type, poly)

    def _unbind_loop_target(target: ast.AST, start_line: int, end_line: int) -> None:
        # Issue #308: a rebinding whose iterable resolves to nothing known
        # still ends any outer binding of the same name over its own range.
        for name in ast.walk(target):
            if isinstance(name, ast.Name):
                for _ln in range(start_line, end_line + 1):
                    loop_element_types.pop((_ln, name.id), None)

    _accessor_to_ops = _accessor_to_ops_map(api_index) if api_index is not None else {}
    _poly_collections: Dict[str, Any] = {}
    if casting_index and isinstance(casting_index, dict):
        _poly_collections = casting_index.get("polymorphic_collections") or {}

    def _bind_from_iter(
        target: ast.AST,
        iter_node: ast.AST,
        start: int,
        end: int,
        body: Optional[List[ast.stmt]] = None,
    ) -> bool:
        """Bind `target` from a flexicon Operations call or an LCM
        polymorphic collection; False when the iterable is neither."""
        if (
            api_index is not None
            and isinstance(iter_node, ast.Call)
            and isinstance(iter_node.func, ast.Attribute)
        ):
            ops_class = _resolve_receiver_ops_class(
                iter_node.func.value,
                _accessor_to_ops,
                operations_aliases,
                facade_names,
            )
            found = (
                _method_element_type(api_index, ops_class, iter_node.func.attr)
                if ops_class
                else None
            )
            if found is not None:
                _bind_loop_target(target, start, end, found[0], found[1], body=body)
                return True
        if _poly_collections and isinstance(iter_node, ast.Attribute):
            _base_type = (_poly_collections.get(iter_node.attr) or {}).get("base_type")
            if _base_type:
                _bind_loop_target(target, start, end, _base_type, True, body=body)
                return True
        return False

    # One breadth-first walk for both binding sources: ast.walk yields every
    # enclosing `for`/comprehension before anything nested inside it, so an
    # inner rebinding of the same name always overwrites (or, when its
    # iterable is unknown, drops) the outer binding on the lines it covers.
    for node in ast.walk(tree):
        if isinstance(node, ast.For) and node.body:
            end_line = node.end_lineno or node.body[-1].end_lineno or node.body[-1].lineno
            if not _bind_from_iter(node.target, node.iter, node.lineno, end_line, body=node.body):
                _unbind_loop_target(node.target, node.lineno, end_line)
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            end_line = node.end_lineno or node.lineno
            # Issue #308: every generator binds its own target (the old
            # generators[0]-only walk missed `for e in xs for c in
            # project.LexEntry.GetComplexFormComponents(e)`), and a
            # comprehension has its own scope, so an outer polymorphic `c`
            # must not leak onto `[... c ... for c in project.LexiconAllEntries()]`.
            for gen in node.generators:
                if not _bind_from_iter(gen.target, gen.iter, node.lineno, end_line):
                    _unbind_loop_target(gen.target, node.lineno, end_line)

    return loop_element_types


def detect_candidate_entities(
    code_tree: Optional[ast.AST], api_index: Optional[Any] = None, limit: int = 3
) -> List[str]:
    """Identify top-N entity names referenced in code that match the API index.

    Used by the api_discovery_required gate (Issue #29) to inline get_object_api
    docs for likely entities when discovery hasn't happened yet, giving the LLM
    a single-round-trip recovery path.

    Walks the AST for Name nodes (e.g. `LexEntryOperations.GetAll(...)` ->
    'LexEntryOperations') and Attribute nodes rooted at `project.` (e.g.
    `project.LexSense.GetGloss(...)` -> mapped via the index to
    'LexSenseOperations'). Names are scored by occurrence count so the most
    central entity ranks first.
    """
    if code_tree is None:
        return []
    flexicon = getattr(api_index, "flexicon", None) or {}
    entities = flexicon.get("entities") or {}
    if not entities:
        # Fallback to KNOWN_OPERATIONS so the gate at least returns plausible
        # candidates when the index hasn't been loaded yet.
        entity_set: Set[str] = set(KNOWN_OPERATIONS)
    else:
        entity_set = set(entities.keys())

    accessor_to_ops = _accessor_to_ops_map(api_index)
    counts: Dict[str, int] = {}

    for node in ast.walk(code_tree):
        if isinstance(node, ast.Name) and node.id in entity_set:
            counts[node.id] = counts.get(node.id, 0) + 1
        elif isinstance(node, ast.Attribute):
            # project.<Accessor>... -> map to Operations class via index
            if isinstance(node.value, ast.Name) and node.value.id == "project":
                accessor = node.attr
                ops_class = accessor_to_ops.get(accessor) or f"{accessor}Operations"
                if ops_class in entity_set:
                    counts[ops_class] = counts.get(ops_class, 0) + 1

    # Sort by count desc, then by name for stability.
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [name for name, _ in ranked[:limit]]


# Naming: `flexicon` is the current package name; `flexlibs2` is its
# deprecated import alias, which still resolves at runtime, so user code that
# imports from either should satisfy the discovery gate.
_FLEXICON_IMPORT_ROOTS = ("flexicon", "flexlibs2")


def _collect_flexicon_imports(code_tree: Optional[ast.AST]) -> Set[str]:
    """Return the set of names imported from the flexicon package.

    Matches (and the deprecated `flexlibs2` alias, which still resolves):
        from flexicon import SegmentOperations           -> {'SegmentOperations'}
        from flexicon import SegmentOperations as SO     -> {'SegmentOperations'}
        from flexicon.foo import Bar                     -> {'Bar'}
        import flexicon.SegmentOperations                -> {'SegmentOperations'}
        import flexicon.SegmentOperations as SO          -> {'SegmentOperations'}

    Why we key on the *original* name (not the alias): the undiscovered-entity
    gate compares against API-index entity names (SegmentOperations), so an
    `import ... as SO` should still satisfy the gate's "this entity is imported"
    check.
    """
    if code_tree is None:
        return set()
    names: Set[str] = set()
    for node in ast.walk(code_tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module in _FLEXICON_IMPORT_ROOTS or any(
                module.startswith(root + ".") for root in _FLEXICON_IMPORT_ROOTS
            ):
                for alias in node.names:
                    if alias.name and alias.name != "*":
                        names.add(alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name and any(
                    alias.name.startswith(root + ".") for root in _FLEXICON_IMPORT_ROOTS
                ):
                    # import flexicon.SegmentOperations [as SO]
                    last = alias.name.rsplit(".", 1)[-1]
                    if last:
                        names.add(last)
    return names


def detect_undiscovered_entities(
    code_tree: Optional[ast.AST],
    session_state,
    api_index: Optional[Any] = None,
) -> dict:
    """Per-entity discovery gate: reject code that uses Operations classes / project
    accessors the assistant never validated via flextools_get_object_api.

    Why: the broader api_discovery_required gate only checks "anything ever discovered
    in this session." Once the assistant calls get_object_api for one entity, it can
    use any other entity without discovery -- which led to hallucinated method names
    and silent failures (e.g., project.POSOperations.GetAll() typo, or project.Senses
    used after only LexEntry was discovered).

    Detects:
      - Operations class constructor / classmethod usage: POSOperations(project)
      - Project accessor usage: project.POS, project.LexEntry, project.Senses, ...
        (resolved through the API index, so project.Senses correctly demands
        LexSenseOperations discovery rather than a fictional SensesOperations.)

    A use is satisfied if either the canonical accessor name (POS, LexEntry, Senses)
    OR the Operations-class form (POSOperations, LexSenseOperations) appears in the
    session's validated_apis or as the entity-half of any discovered_apis key.

    Returns dict with:
      - has_undiscovered: bool
      - undiscovered: list[str] -- entity names that need discovery
      - suggestion: human-readable hint with exact tool calls to make
      - imported_undiscovered: list[str] -- undiscovered entities that were
        explicitly imported from flexicon (subset of `undiscovered`). Used by
        the execution handler to inline get_object_api docs and clarify that
        imports alone don't satisfy the discovery gate.
    """
    result = {
        "has_undiscovered": False,
        "undiscovered": [],
        "suggestion": "",
        "imported_undiscovered": [],
    }
    if code_tree is None:
        return result

    accessor_to_ops = _accessor_to_ops_map(api_index)
    # Reverse for "did the assistant call get_object_api(object_type='Senses')?" -> LexSenseOperations
    ops_to_accessor: Dict[str, str] = {v: k for k, v in accessor_to_ops.items()}

    # Build the set of "satisfied" entity names. Accept accessor form, ops-class form,
    # and (when known) the cross-form via the api_index mapping.
    validated = set(session_state.validated_apis)
    discovered_entities = set()
    for api_key in session_state.discovered_apis:
        if "." in api_key:
            discovered_entities.add(api_key.split(".", 1)[0])

    # Issue #31: treat `from flexicon import XOperations` as implicit discovery.
    # Importing an operations class means the user deliberately brought the API
    # surface into scope -- the discovery gate's purpose (ensuring the LLM has
    # seen real method signatures) is satisfied by the import statement itself.
    implicit_discovered = _collect_flexicon_imports(code_tree)
    implicit_accessor_forms: Set[str] = set()
    for name in implicit_discovered:
        if name.endswith("Operations"):
            implicit_accessor_forms.add(name[: -len("Operations")])
        if name in ops_to_accessor:
            implicit_accessor_forms.add(ops_to_accessor[name])
    implicit_all = implicit_discovered | implicit_accessor_forms

    satisfied: Set[str] = set()
    for v in validated | discovered_entities | implicit_all:
        satisfied.add(v)
        # Cross-link accessor <-> ops class via the index when possible
        if v in accessor_to_ops:
            satisfied.add(accessor_to_ops[v])
        if v in ops_to_accessor:
            satisfied.add(ops_to_accessor[v])
        # Naive bidirectional fallback (handles POS/POSOperations even if the index
        # missed the property for some reason).
        if v.endswith("Operations"):
            satisfied.add(v[: -len("Operations")])
        else:
            satisfied.add(v + "Operations")

    # Walk AST for entity references.
    used_entities: Set[str] = set()
    facade_accessors_used: Set[str] = set()
    for node in ast.walk(code_tree):
        # POSOperations(project), LexEntryOperations.GetAll(project), etc.
        if isinstance(node, ast.Name) and node.id in KNOWN_OPERATIONS:
            used_entities.add(node.id)
        elif isinstance(node, ast.Attribute):
            # project.<Accessor>...
            if isinstance(node.value, ast.Name) and node.value.id == "project":
                accessor = node.attr
                facade_accessors_used.add(accessor)
                # Prefer the real index mapping; fall back to naive ops-class form
                # so the gate still works if the index hasn't been loaded yet.
                ops_class = accessor_to_ops.get(accessor) or f"{accessor}Operations"
                if ops_class in KNOWN_OPERATIONS:
                    used_entities.add(ops_class)

    # Issue #162: `project.Variants` (and other facade properties whose name
    # does not match `{Accessor}Operations`) still proves deliberate use of
    # that Operations surface -- parallel to issue #31's import-based implicit
    # discovery. Without this, VariantOperations is flagged even though the
    # only supported entry point is `project.Variants`.
    implicit_from_facade: Set[str] = set()
    for accessor in facade_accessors_used:
        ops_class = accessor_to_ops.get(accessor)
        if ops_class and ops_class in KNOWN_OPERATIONS:
            implicit_from_facade.add(ops_class)
            implicit_from_facade.add(accessor)
    if implicit_from_facade:
        for name in list(implicit_from_facade):
            if name in ops_to_accessor:
                implicit_from_facade.add(ops_to_accessor[name])
            if name.endswith("Operations"):
                implicit_from_facade.add(name[: -len("Operations")])
        implicit_all |= implicit_from_facade
        for v in implicit_from_facade:
            satisfied.add(v)
            if v in accessor_to_ops:
                satisfied.add(accessor_to_ops[v])
            if v in ops_to_accessor:
                satisfied.add(ops_to_accessor[v])
            if v.endswith("Operations"):
                satisfied.add(v[: -len("Operations")])
            else:
                satisfied.add(v + "Operations")

    undiscovered = sorted(e for e in used_entities if e not in satisfied)
    if not undiscovered:
        return result

    # Issue #20: identify undiscovered entities that the user actually imported.
    # The discovery gate is sometimes confusing because `from flexicon import X`
    # populates Python's namespace but NOT session_state.discovered_apis -- the
    # rejection then reads as "we couldn't find X" even though X is right there
    # in the import line. Pulling the import set lets the rejection say so
    # explicitly and lets the execution handler inline a get_object_api result
    # for single-import recovery.
    imported_names = _collect_flexicon_imports(code_tree)
    # Also accept the accessor-form of imported names (e.g. user imports
    # LexSenseOperations -> also satisfies project.LexSense / 'Senses' callouts).
    accessor_forms_of_imports: Set[str] = set()
    for name in imported_names:
        if name.endswith("Operations"):
            accessor_forms_of_imports.add(name[: -len("Operations")])
        if name in ops_to_accessor:
            accessor_forms_of_imports.add(ops_to_accessor[name])
    imported_or_accessor = imported_names | accessor_forms_of_imports
    imported_undiscovered = sorted(e for e in undiscovered if e in imported_or_accessor)

    suggestions = "\n  - ".join(
        f"flextools_get_object_api(object_type='{e}')" for e in undiscovered
    )
    base_msg = (
        f"Code uses {len(undiscovered)} entity/entities that were not validated via "
        f"flextools_get_object_api in this session: {', '.join(undiscovered)}.\n\n"
        f"Call these first so you have the real signatures (this prevents hallucinated "
        f"method names like project.POSOperations.GetAll(), which silently fail):\n\n"
        f"  - {suggestions}\n\n"
        f"Tip: get_object_api accepts either form -- 'POS' or 'POSOperations' both work."
    )
    if imported_undiscovered:
        # Surface the import-vs-discovery distinction in plain language so the
        # LLM doesn't loop on "but I imported it" reasoning. Single entity gets
        # a tailored sentence; multiple imports get a comma-joined version.
        entity_label = imported_undiscovered[0]
        if len(imported_undiscovered) == 1:
            import_clarifier = (
                f"Found `from flexicon import {entity_label}` in your code, but the "
                f"discovery gate also requires calling "
                f"`flextools_get_object_api(object_type='{entity_label}')` so you've "
                # Issue #20 follow-up: the gate's purpose is putting the API
                # surface in the LLM's context (loading), not validating Python.
                f"loaded the method shapes into context. Imports alone aren't enough."
            )
        else:
            entity_list = ", ".join(imported_undiscovered)
            import_clarifier = (
                f"Found `from flexicon import ...` for [{entity_list}] in your code, "
                f"but the discovery gate also requires calling "
                f"flextools_get_object_api for each so you've loaded the method "
                f"shapes into context. Imports alone aren't enough."
            )
        base_msg = import_clarifier + "\n\n" + base_msg

    result["has_undiscovered"] = True
    result["undiscovered"] = undiscovered
    result["imported_undiscovered"] = imported_undiscovered
    result["suggestion"] = base_msg
    return result


_PATTERN_TRACEBACK_FRAME = re.compile(
    r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<qualname>[^\n]*))?',
    re.MULTILINE,
)

# Issue #123: flexicon frames that raise AttributeError on broken upstream APIs.
_KNOWN_FLEXICON_INTERNAL_SITES: Dict[str, str] = {
    "LexiconAddComplexForm": "Upstream flexicon defect (flexicon#272). Use an alternative API or report upstream.",
    "AddComplexFormComponent": "Upstream flexicon defect (flexicon#272). Use an alternative API or report upstream.",
}


def split_runner_error_and_traceback(error_msg: str) -> Tuple[str, str]:
    """Split runner ``error`` text into the one-line message and traceback tail."""
    if not error_msg:
        return "", ""
    text = error_msg
    if text.startswith("Execution error: "):
        text = text[len("Execution error: ") :]
    if "\n" not in text:
        return text.strip(), ""
    first_nl = text.find("\n")
    return text[:first_nl].strip(), text[first_nl + 1 :].strip()


def attribute_error_raising_frame(traceback_text: str) -> Optional[Dict[str, Any]]:
    """Return the innermost ``File ...`` frame from a traceback string."""
    if not traceback_text:
        return None
    frames = list(_PATTERN_TRACEBACK_FRAME.finditer(traceback_text))
    if not frames:
        return None
    last = frames[-1]
    qualname = (last.group("qualname") or "").strip()
    func_name = qualname.split(".")[-1] if qualname else ""
    return {
        "file": last.group("file"),
        "line": int(last.group("line")),
        "qualname": qualname,
        "function": func_name,
    }


def _path_is_flexicon_package(path: str) -> bool:
    normalized = path.replace("\\", "/")
    if normalized == "<string>":
        return False
    if "/flexicon/" in normalized or normalized.endswith("/flexicon"):
        return True
    if "/site-packages/flexicon" in normalized:
        return True
    return False


def detect_flexicon_internal_attribute_error(error_msg: str) -> dict:
    """Detect AttributeErrors raised inside flexicon, not in user module code.

    Returns dict with:
      - is_wrapper_internal: bool
      - object_type, property_name: parsed from the error line when present
      - raising_frame: file/line/qualname of the innermost traceback frame
      - suggestion: user-facing guidance (no cast/resubmit loop)
    """
    message_line, traceback_text = split_runner_error_and_traceback(error_msg)
    pattern = r"'(\w+)'\s+object\s+has\s+no\s+attribute\s+'(\w+)'"
    match = re.search(pattern, message_line)
    if not match:
        return {"is_wrapper_internal": False}

    object_type, property_name = match.groups()
    frame = attribute_error_raising_frame(traceback_text)
    if not frame or not _path_is_flexicon_package(frame["file"]):
        return {"is_wrapper_internal": False}

    func_name = frame.get("function") or ""
    upstream_note = _KNOWN_FLEXICON_INTERNAL_SITES.get(func_name, "")
    location = f"{frame['file']}:{frame['line']}"
    if frame.get("qualname"):
        location = f"{frame['qualname']} ({location})"

    suggestion = (
        f"This failed inside flexicon ({location}), not in your script. "
        f"No cast on your side will fix an AttributeError in the wrapper. "
    )
    if upstream_note:
        suggestion += upstream_note
    else:
        suggestion += "Try a different flexicon API or report the failure upstream."

    return {
        "is_wrapper_internal": True,
        "object_type": object_type,
        "property_name": property_name,
        "raising_frame": frame,
        "suggestion": suggestion,
    }


def _interfaces_for_cast_property(
    casting_index: Optional[Dict],
    property_name: str,
    available_on: Optional[List[str]] = None,
) -> List[str]:
    """Clean I-prefixed interfaces that define ``property_name`` in the casting index."""
    candidates: List[str] = []
    seen: Set[str] = set()
    for entry in available_on or []:
        head = _clean_interface_head(entry)
        if head and head not in seen:
            seen.add(head)
            candidates.append(head)
    if casting_index and property_name in (casting_index.get("properties") or {}):
        for entry in (casting_index["properties"][property_name].get("defined_on") or []):
            head = _clean_interface_head(entry)
            if head and head not in seen:
                seen.add(head)
                candidates.append(head)
    return candidates


def _is_project_project_node(node: ast.AST) -> bool:
    """True when *node* is the ``project.project`` sub-expression (one Attribute)."""
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "project"
        and isinstance(node.value, ast.Name)
        and node.value.id == "project"
    )


def _attr_chain_from_outer_attr(node: ast.Attribute) -> Optional[List[str]]:
    """Return dotted name parts from *node* (outermost Attribute) down to a Name root."""
    parts: List[str] = []
    cur: ast.AST = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return list(reversed(parts))
    return None


def _rewrite_chain_drop_redundant_cache(parts: List[str]) -> str:
    """Strip ``project.project.Cache`` down to ``project.project`` in a chain."""
    out: List[str] = []
    i = 0
    while i < len(parts):
        if i + 2 < len(parts) and parts[i : i + 3] == ["project", "project", "Cache"]:
            out.extend(["project", "project"])
            i += 3
        else:
            out.append(parts[i])
            i += 1
    return ".".join(out)


def _chain_has_redundant_project_cache(parts: List[str]) -> bool:
    for i in range(len(parts) - 2):
        if parts[i : i + 3] == ["project", "project", "Cache"]:
            return True
    return False


def _lcm_interface_types_for_expr(
    expr: ast.AST,
    *,
    at_line: int,
    cast_aliases: Dict[str, str],
    loop_element_types: Dict[Tuple[int, str], Tuple[str, bool]],
    line_var_cast_types: Dict[Tuple[int, str], Set[str]],
    parents: Dict[ast.AST, ast.AST],
    tree: ast.AST,
) -> Set[str]:
    """Best-effort static LCM interface types for a cast argument (issue #101)."""
    ifaces: Set[str] = set()
    if isinstance(expr, ast.Name):
        var = expr.id
        resolved = _resolve_cast_type_at(expr, parents, var)
        if resolved is not None:
            ifaces.add(resolved)
        ifaces.update(line_var_cast_types.get((at_line, var)) or ())
        ifaces.update(_build_cast_candidate_set(expr, parents, tree).get(var, ()))
        flat = cast_aliases.get(var)
        if flat:
            ifaces.add(flat)
        binding = loop_element_types.get((at_line, var))
        if binding and not binding[1]:
            ifaces.add(binding[0])
        recv_iface = not_cmpossibility_type_for_receiver_name(var)
        if recv_iface:
            ifaces.add(recv_iface)
    elif isinstance(expr, ast.Attribute):
        if expr.attr in NOT_CMPOSSIBILITY_PROVENANCE_ATTRS:
            prov_iface = not_cmpossibility_type_for_provenance_attr(expr.attr)
            if prov_iface:
                ifaces.add(prov_iface)
    elif isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
        fid = expr.func.id
        if len(fid) >= 2 and fid[0] == "I" and fid[1].isupper():
            ifaces.add(fid)
    return ifaces


def _invalid_icmpossibility_cast_issues(
    tree: ast.AST,
    code: str,
    *,
    cast_aliases: Dict[str, str],
    loop_element_types: Dict[Tuple[int, str], Tuple[str, bool]],
    line_var_cast_types: Dict[Tuple[int, str], Set[str]],
    parents: Dict[ast.AST, ast.AST],
) -> List[Dict[str, Any]]:
    """Issue #101: reject ICmPossibility(...) when the argument is a morphology
    list type that does not implement ICmPossibility (runtime TypeError)."""
    code_lines = code.split("\n")
    seen_lines: Set[int] = set()
    issues: List[Dict[str, Any]] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Name) or node.func.id != "ICmPossibility":
            continue
        if not node.args:
            continue
        arg = node.args[0]
        ifaces = _lcm_interface_types_for_expr(
            arg,
            at_line=node.lineno,
            cast_aliases=cast_aliases,
            loop_element_types=loop_element_types,
            line_var_cast_types=line_var_cast_types,
            parents=parents,
            tree=tree,
        )
        collision = ifaces & NOT_CMPOSSIBILITY_NAME_COLLISION
        if not collision:
            continue
        if node.lineno in seen_lines:
            continue
        seen_lines.add(node.lineno)

        src_type = sorted(collision)[0]
        warning = not_cmpossibility_warning(src_type) or (
            f"{src_type} is NOT ICmPossibility."
        )
        src_line = (
            code_lines[node.lineno - 1]
            if 0 <= node.lineno - 1 < len(code_lines)
            else ""
        )
        iface = (
            src_type
            if src_type.startswith("I")
            else f"I{src_type[2:]}" if src_type.startswith("Mo") else src_type
        )
        arg_text = (
            arg.id
            if isinstance(arg, ast.Name)
            else "obj"
        )
        issues.append(
            {
                "property": "ICmPossibility",
                "line": node.lineno,
                "pattern": src_line.strip()[:80],
                "found_at": src_line.strip()[:120],
                "missing_on": ["ICmPossibility"],
                "available_on": [src_type],
                "fix": warning,
                "flexicon_helper": (
                    f"Access .Name on {arg_text} directly (cast to {iface} if "
                    f"needed), not via ICmPossibility."
                ),
                "severity": "error",
                "rewrite": None,
                "imports_needed": [],
                "cast_interface": None,
                "kind": "invalid_icmpossibility_cast",
            }
        )
    return issues


def _redundant_project_cache_casting_issues(tree: ast.AST) -> List[Dict[str, Any]]:
    """Issue #108 (a): preflight rewrite for ``project.project.Cache.*`` hops."""
    parent_map = _build_parent_map(tree)
    seen_lines: Set[int] = set()
    issues: List[Dict[str, Any]] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or node.attr != "Cache":
            continue
        if not _is_project_project_node(node.value):
            continue
        if node.lineno in seen_lines:
            continue
        seen_lines.add(node.lineno)

        outer = node
        while True:
            parent = parent_map.get(outer)
            if isinstance(parent, ast.Attribute) and parent.value is outer:
                outer = parent
            else:
                break
        if not isinstance(outer, ast.Attribute):
            continue
        chain = _attr_chain_from_outer_attr(outer)
        if not chain or not _chain_has_redundant_project_cache(chain):
            continue
        original = ".".join(chain)
        rewrite = _rewrite_chain_drop_redundant_cache(chain)
        issues.append(
            {
                "property": "Cache",
                "line": node.lineno,
                "pattern": "project.project.Cache",
                "found_at": original,
                "missing_on": ["LcmCache"],
                "available_on": [],
                "fix": (
                    "Remove the redundant `.Cache`: `project.project` is already the "
                    "LcmCache (FLExProject.project IS the cache). Use "
                    f"`{rewrite}` instead of `{original}`."
                ),
                "flexicon_helper": None,
                "severity": "error",
                "rewrite": rewrite,
                "imports_needed": [],
                "cast_interface": None,
                "kind": "redundant_lcm_cache_hop",
            }
        )
    return issues


# Issue #316: LCM cardinality suffixes on property names -- OwningAtomic,
# ReferenceAtomic, OwningSequence, OwningCollection, ReferenceSequence,
# ReferenceCollection. A weak-model mixup across these (ProdRestrictOA for
# the ProdRestrictRC that actually lives on the receiver) is the signature
# shape behind the suppressed unrelated-interface rewrite.
_LCM_CARDINALITY_SUFFIXES = ("OA", "RA", "OS", "OC", "RS", "RC")


def _property_name_stem(property_name: str) -> str:
    """Property name minus its trailing LCM cardinality suffix (#316)."""
    for suffix in _LCM_CARDINALITY_SUFFIXES:
        if property_name.endswith(suffix) and len(property_name) > len(suffix):
            return property_name[: -len(suffix)]
    return property_name


def _did_you_mean_property(
    property_name: str,
    receiver_iface: str,
    casting_index: Optional[Dict],
) -> Optional[str]:
    """A same-stem property that IS available on the receiver (#316).

    When no rewrite is offered for a known receiver interface, the failure
    is often a cardinality-suffix mixup: the caller wrote ProdRestrictOA
    (project-level morph data) for the ProdRestrictRC that actually lives
    on their IMoStemMsa. Suggest the same-stem alternative available on the
    receiver's own interface, preferring a direct `defined_on` hit over an
    inherited (descendant-of-defined_on) one. Deterministic: alphabetical
    within each bucket.
    """
    if not casting_index or not property_name or not receiver_iface:
        return None
    stem = _property_name_stem(property_name)
    if not stem or stem == property_name:
        return None
    props = casting_index.get("properties") or {}
    prop_to_concrete = casting_index.get("property_to_concrete_mapping") or {}
    direct: List[str] = []
    inherited: List[str] = []
    for other, info in props.items():
        if not isinstance(other, str) or other == property_name:
            continue
        if _property_name_stem(other) != stem:
            continue
        defined_on = {
            _clean_interface_head(d)
            for d in (info.get("defined_on") or [])
        } - {None}
        available = set(
            (prop_to_concrete.get(other) or {}).get("available_on") or ()
        )
        if receiver_iface in defined_on:
            direct.append(other)
        elif receiver_iface in available:
            inherited.append(other)
    for bucket in (direct, inherited):
        if bucket:
            return sorted(bucket)[0]
    return None


def _polymorphic_runtime_suggestion(
    object_type: str,
    property_name: str,
    *,
    rewrite: Optional[str],
    imports_needed: List[str],
    cast_candidates: List[str],
    did_you_mean: Optional[str] = None,
) -> str:
    """Actionable runtime hint when preflight cannot learn from this failure (#122)."""
    dym_clause = (
        f" Did you mean '{did_you_mean}'? It is available on '{object_type}'."
        if did_you_mean
        else ""
    )
    if rewrite:
        imports_clause = (
            f" Imports: {', '.join(imports_needed)}."
            if imports_needed
            else ""
        )
        return (
            f"'{object_type}' has no attribute '{property_name}'. "
            f"Cast before accessing the property:\n    {rewrite}"
            f"{imports_clause}"
        )
    if cast_candidates:
        return (
            f"'{object_type}' has no attribute '{property_name}'. "
            f"Cast to a concrete interface first (from flexicon import cast_to_concrete; "
            f"concrete = cast_to_concrete(obj)). "
            f"Candidates for '{property_name}': {', '.join(cast_candidates)}."
            f"{dym_clause}"
        )
    return (
        f"'{object_type}' has no attribute '{property_name}'. "
        f"Call flextools_resolve_property(property_name='{property_name}', "
        f"context_entity='{object_type}') to find the right cast, or use "
        f"cast_to_concrete(obj) when the runtime type is heterogeneous."
        f"{dym_clause}"
    )


# Issue #307: a cast only helps when the receiver is an LCM *model* interface
# typed as an abstract base (ICmObject, IMoForm, ...) whose concrete subclass
# has the member. It cannot help a plain Python value ('str', 'NoneType'), a
# non-interface wrapper (FLExProject, *Operations) or an LCM service
# (ILcmServiceLocator, factories, repositories) -- those receivers got the
# "cast / resolve_property" hint anyway, e.g. for the generic GetInstance<T>().
_NON_CASTABLE_BUILTIN_RECEIVERS = frozenset({
    "str", "bytes", "int", "float", "bool", "complex", "list", "tuple",
    "dict", "set", "frozenset", "NoneType", "object", "type", "function",
    "method", "builtin_function_or_method", "module", "generator", "range",
})
_NON_CASTABLE_SERVICE_SUFFIXES = (
    "ServiceLocator", "Factory", "Repository", "MetaDataCache",
    "ActionHandler", "WritingSystemManager",
)
# Service-locator lookups pythonnet does not project as plain attributes on
# ILcmServiceLocator (GetInstance<T>() is a C# generic; see flexicon #34/#272).
_SERVICE_LOOKUP_METHODS = frozenset({"GetInstance", "GetAllInstances", "GetService"})
_LCM_INTERFACE_NAME = re.compile(r"^I[A-Z]\w*$")


def _non_castable_receiver_kind(object_type: str) -> Optional[str]:
    """Why no cast can fix a missing attribute on *object_type*, or None (#307).

    Returns ``"python_builtin"``, ``"not_lcm_interface"`` or ``"lcm_service"``;
    None means the receiver may be an abstract LCM model interface, so the
    polymorphic (cast) path applies.
    """
    if object_type in _NON_CASTABLE_BUILTIN_RECEIVERS:
        return "python_builtin"
    if not _LCM_INTERFACE_NAME.match(object_type):
        return "not_lcm_interface"
    if object_type.endswith(_NON_CASTABLE_SERVICE_SUFFIXES):
        return "lcm_service"
    return None


def detect_non_castable_attribute_error(error_msg: str) -> dict:
    """Detect AttributeErrors whose receiver no cast can fix (#307).

    Returns dict with:
      - is_non_castable: bool
      - object_type, property_name: parsed from the error line
      - receiver_kind: "python_builtin" | "not_lcm_interface" | "lcm_service"
      - is_service_lookup: bool - a GetInstance/GetService-style lookup
      - suggestion: guidance that never asks for a cast or a resubmit
    """
    match = re.search(r"'(\w+)'\s+object\s+has\s+no\s+attribute\s+'(\w+)'", error_msg or "")
    if not match:
        return {"is_non_castable": False}
    object_type, property_name = match.groups()
    kind = _non_castable_receiver_kind(object_type)
    if kind is None:
        return {"is_non_castable": False}

    is_service_lookup = (
        property_name in _SERVICE_LOOKUP_METHODS
        and (kind == "lcm_service" or "ServiceLocator" in object_type)
    )
    head = f"'{object_type}' has no attribute '{property_name}'. "
    if is_service_lookup:
        suggestion = head + (
            f"Nothing to cast: {object_type} is an LCM service, not a model "
            f"object, and pythonnet does not expose '{property_name}' as a plain "
            f"attribute here (the C# generic GetInstance<T>() is not reachable "
            f"that way; the pythonnet generic form "
            f"ServiceLocator.GetInstance[IFooFactory]() fails on some builds). "
            f"Resolve the factory or repository by interface type instead: "
            f"project.GetFactory(IFooFactory) or "
            f"project.project.ServiceLocator.GetService(IFooFactory) (import the "
            f"interface from SIL.LCModel). Prefer a flexicon Create/Add wrapper "
            f"(e.g. project.LexEntry.Create) when one exists."
        )
    elif kind == "python_builtin" and object_type == "NoneType":
        suggestion = head + (
            "The value is None, not an LCM object: the preceding lookup found "
            "nothing. Guard with `if obj is not None:` (or check why it is empty); "
            "no cast applies."
        )
    elif kind == "python_builtin":
        suggestion = head + (
            f"The value is a plain Python '{object_type}', not an LCM object, so "
            f"no cast will add '{property_name}'. Check what the previous call "
            f"returned -- flexicon getters such as GetGloss/GetLexemeForm already "
            f"return str -- and use the value directly."
        )
    elif kind == "lcm_service":
        suggestion = head + (
            f"{object_type} is an LCM service (factory / repository / service "
            f"locator), not a model object, so casting cannot add "
            f"'{property_name}'. Check its members with "
            f"flextools_get_object_api(object_type='{object_type}')."
        )
    else:
        suggestion = head + (
            f"'{object_type}' is not an LCM interface (a flexicon wrapper, a "
            f"concrete class or a Python type), so casting cannot add "
            f"'{property_name}'. Look the member up with "
            f"flextools_get_object_api(object_type='{object_type}') or "
            f"flextools_search_by_capability and check the spelling."
        )
    return {
        "is_non_castable": True,
        "object_type": object_type,
        "property_name": property_name,
        "receiver_kind": kind,
        "is_service_lookup": is_service_lookup,
        "suggestion": suggestion,
    }


def detect_polymorphic_error(error_msg: str, casting_index: Optional[Dict] = None) -> dict:
    """Detect polymorphic attribute errors and suggest resolve_property.

    Identifies errors like "'IPhSegmentRule' object has no attribute 'RightHandSidesOS'"
    and suggests using resolve_property to find the correct property and casting.

    Returns dict with:
      - is_polymorphic_error: bool - whether this looks like a polymorphic issue
      - object_type: str - the object type from the error (e.g., 'IPhSegmentRule')
      - property_name: str - the missing property (e.g., 'RightHandSidesOS')
      - suggestion: str - actionable recovery hint (never defers to a stateless resubmit)
      - rewrite: str | None - inline cast rewrite if casting_index resolved it
      - imports_needed: list[str] - imports to add alongside the rewrite
      - cast_candidates: list[str] - interfaces when rewrite could not be picked
    """
    # Match pattern: 'ObjectType' object has no attribute 'PropertyName'
    pattern = r"'(\w+)'\s+object\s+has\s+no\s+attribute\s+'(\w+)'"
    match = re.search(pattern, error_msg)

    if match:
        object_type, property_name = match.groups()

        # Issue #108 (a): ``project.project`` is already LcmCache; ``.Cache`` is redundant.
        if object_type == "LcmCache" and property_name == "Cache":
            suggestion = (
                "Remove the redundant `.Cache`: `project.project` is already the "
                "LcmCache (FLExProject.project IS the cache; see flexicon#193). Use "
                "`project.project.<member>` instead of `project.project.Cache.<member>`."
            )
            return {
                "is_polymorphic_error": True,
                "object_type": object_type,
                "property_name": property_name,
                "rewrite": "project.project",
                "imports_needed": [],
                "cast_candidates": [],
                "suggestion": suggestion,
            }

        # Issue #307: no cast can add a member to a Python value, a wrapper or
        # an LCM service -- don't classify those as polymorphic. object_type /
        # property_name stay populated for callers that format other hints.
        receiver_kind = _non_castable_receiver_kind(object_type)
        if receiver_kind is not None:
            return {
                "is_polymorphic_error": False,
                "object_type": object_type,
                "property_name": property_name,
                "non_castable_receiver": receiver_kind,
            }

        # Issue #36: mirror the pre-flight casting lookup so runtime errors carry
        # the same self-healing payload (rewrite + imports_needed) that pre-flight
        # rejections do, eliminating an extra round-trip.
        rewrite: Optional[str] = None
        imports_needed: List[str] = []
        available_on: List[str] = []
        if casting_index:
            casting_props = (casting_index or {}).get("properties") or {}
            if property_name in casting_props:
                cast_info = casting_props[property_name]
                available_on = cast_info.get("available_on") or cast_info.get("defined_on") or []
                cast_iface = _pick_cast_interface(
                    property_name,
                    available_on,
                    casting_index,
                    object_type.lower(),
                    # Issue #316: the runtime error names the receiver's
                    # interface -- suppress the rewrite when the picked
                    # owner is unrelated to it (the cast would throw).
                    receiver_interfaces={object_type},
                )
                if cast_iface:
                    rewrite = f"{cast_iface}(obj).{property_name}"
                    imports_needed = _imports_for_interface(cast_iface)

        cast_candidates = [] if rewrite else _interfaces_for_cast_property(
            casting_index, property_name, available_on
        )
        # Issue #316: no rewrite and the receiver is a known interface --
        # offer the same-stem property that actually lives on it (e.g.
        # ProdRestrictRC for an IMoStemMsa that asked for ProdRestrictOA).
        did_you_mean = (
            _did_you_mean_property(property_name, object_type, casting_index)
            if not rewrite
            else None
        )
        suggestion = _polymorphic_runtime_suggestion(
            object_type,
            property_name,
            rewrite=rewrite,
            imports_needed=imports_needed,
            cast_candidates=cast_candidates,
            did_you_mean=did_you_mean,
        )

        return {
            "is_polymorphic_error": True,
            "object_type": object_type,
            "property_name": property_name,
            "rewrite": rewrite,
            "imports_needed": imports_needed,
            "cast_candidates": cast_candidates,
            "suggestion": suggestion,
        }

    return {"is_polymorphic_error": False}


# Issue #12 (seth-logs sub-gap): the C# `kclsid<ClassName>` class-id constants
# (e.g. IWfiGloss.kclsidWfiGloss, IWfiAnalysis.kclsidWfiAnalysis) are static
# fields in LibLCM but pythonnet does NOT project them onto the interface types.
# An AI reasonably reaches for them to discriminate analysis subtypes and hits
# `type object 'IWfiGloss' has no attribute 'kclsidWfiGloss'`. This detector
# recognizes that failure shape and points at the members that DO exist on every
# ICmObject: the instance `ClassID` (int) and `ClassName` (str). No casting
# needed -- both are on the ICmObject base, so `obj.ClassName == "WfiGloss"` is
# the correct runtime type check.
_PATTERN_KCLSID = re.compile(
    r"(?:type object\s+)?'?(\w+)'?(?:\s+object)?\s+has\s+no\s+attribute\s+'(kclsid\w*)'",
    re.IGNORECASE,
)


def detect_class_id_constant_error(error_msg: str) -> dict:
    """Detect access to non-existent `kclsid*` class-id constants.

    The C# `kclsid<ClassName>` static constants aren't projected by pythonnet,
    so `IWfiGloss.kclsidWfiGloss` raises AttributeError. Rather than the generic
    "has no attribute" path (which can't help -- there is no correctly-spelled
    replacement attribute), steer the caller to `obj.ClassName` / `obj.ClassID`,
    which live on ICmObject and need no cast.

    Returns dict with:
      - is_class_id_error: bool
      - object_type: str | None    - the type the constant was accessed on
      - constant_name: str | None  - the kclsid* name that failed
      - suggestion: str            - how to discriminate concrete types instead
    """
    if not error_msg or "kclsid" not in error_msg.lower():
        return {"is_class_id_error": False}

    match = _PATTERN_KCLSID.search(error_msg)
    if not match:
        return {"is_class_id_error": False}

    object_type, constant_name = match.groups()
    # kclsidWfiGloss -> WfiGloss (strip the "kclsid" prefix for the ClassName hint).
    class_name = constant_name[len("kclsid"):] or None

    if class_name:
        check_hint = f'obj.ClassName == "{class_name}"'
    else:
        check_hint = 'obj.ClassName == "WfiGloss"'

    return {
        "is_class_id_error": True,
        "object_type": object_type,
        "constant_name": constant_name,
        "suggestion": (
            f"'{constant_name}' is a C# class-id constant that pythonnet does NOT "
            f"project onto '{object_type}'. There is no correctly-spelled "
            f"replacement -- these constants simply don't exist on the Python side. "
            f"To identify or discriminate an object's concrete type at runtime, use "
            f"the instance members every LCM object exposes via ICmObject (no cast "
            f"needed): obj.ClassName (str, e.g. \"{class_name or 'WfiGloss'}\") or "
            f"obj.ClassID (int). Example: if {check_hint}: ... . "
            f"See the 'analysis-subtype-disambiguation' worked example "
            f"(flextools_find_examples) for the IWfiWordform/IWfiAnalysis/IWfiGloss case."
        ),
    }


# Issue #75: pythonnet overload-resolution failures ("No method matches given
# arguments") are a DIFFERENT failure class from the polymorphic-cast gates
# above (#39/#48, PolymorphicAttributeError / casting_issues_detected). Those
# gates fire when an attribute/property genuinely doesn't exist on an
# interface; this fires when pythonnet can't match a call's argument SHAPE
# (count/types/order) to any overload of a real .NET method that DOES exist.
# Observed at IFwMetaDataCache.GetFields and IPartOfSpeechFactory.Create.
#
# pythonnet's message format (observed across versions): the method name
# always follows "for", and is often (not always) followed by a colon and a
# parenthesized tuple of the Python types pythonnet was given, e.g.:
#   "No method matches given arguments for Create: (<class 'System.Guid'>, <class 'NoneType'>)"
_PATTERN_NO_METHOD_MATCHES = re.compile(
    r"No method matches given arguments for\s+([\w\.]+)(?:\s*:\s*\(([^)]*)\))?"
)


def _find_method_overloads(
    method_name: str, api_index: Optional[Any], entity_hint: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Search all loaded API sources for every overload of `method_name`.

    Returns a list of {entity, signature, parameters, source} dicts, one per
    overload found. Searched in liblcm -> flexicon -> flexlibs_stable order
    (liblcm is the most likely source of raw pythonnet overload errors, since
    those come from direct SIL.LCModel/.NET calls). When entity_hint is given,
    only that entity's overloads are returned.
    """
    if api_index is None:
        return []

    candidates: List[Dict[str, Any]] = []
    for attr in ("liblcm", "flexicon", "flexlibs_stable"):
        source_data = getattr(api_index, attr, None)
        if not source_data:
            continue
        entities = source_data.get("entities", {}) or {}
        for entity_name, entity in entities.items():
            if entity_hint and entity_name != entity_hint:
                continue
            for m in entity.get("methods", []) or []:
                if m.get("name") == method_name:
                    candidates.append({
                        "entity": entity_name,
                        "signature": m.get("signature") or method_name,
                        "parameters": m.get("parameters", []) or [],
                        "source": attr,
                    })
    return candidates


def detect_overload_resolution_error(
    error_msg: str,
    api_index: Optional[Any] = None,
    entity_hint: Optional[str] = None,
    max_candidates: int = 15,
) -> dict:
    """Detect pythonnet overload-resolution failures and surface candidates.

    Recognizes pythonnet's "No method matches given arguments for <Method>"
    message and, using the indexed API docs, lists the candidate overload
    signatures (with parameter types) for that method name -- instead of
    leaving the AI to flail on raw argument-shape guessing (#75).

    Args:
        error_msg: the raw error text (e.g. execution_result["error"]).
        api_index: the loaded APIIndex (or compatible object with .liblcm /
            .flexicon / .flexlibs_stable attributes); when None, no candidates
            can be looked up but the error is still recognized/parsed.
        entity_hint: optional interface/class name (e.g. "IPartOfSpeechFactory")
            to narrow the search to a single entity. Without it, common method
            names (Create, GetFields, ...) can match dozens of unrelated
            entities, so results are additionally narrowed by argument arity
            when the message includes given argument types.
        max_candidates: cap on the number of candidate signatures surfaced.

    Returns dict with:
      - is_overload_error: bool
      - method_name: str | None - the method pythonnet failed to resolve
      - given_arg_types: list[str] - argument types pythonnet reports it was
        given (best-effort; empty if the message doesn't include them)
      - candidates: list[dict] - {entity, signature, parameters, source} for
        overloads of method_name found in the indexed API docs (capped, and
        arity-filtered first when given_arg_types is known)
      - total_candidates_found: int - count before capping
      - suggestion: str - human-readable hint listing candidate signatures
    """
    if not error_msg:
        return {"is_overload_error": False}

    match = _PATTERN_NO_METHOD_MATCHES.search(error_msg)
    if not match:
        return {"is_overload_error": False}

    qualified_name = match.group(1)
    if "." in qualified_name:
        entity_from_error, method_name = qualified_name.rsplit(".", 1)
    else:
        entity_from_error = None
        method_name = qualified_name
    given_types_raw = match.group(2) or ""
    given_arg_types = [
        t.strip().replace("<class '", "").rstrip("'>").strip("'")
        for t in given_types_raw.split(",") if t.strip()
    ]

    # Issue #111: pythonnet often qualifies the method (e.g.
    # ISilDataAccess.BeginUndoTask). Without narrowing, shared names like
    # BeginUndoTask match unrelated entities and the hint misleads.
    resolved_entity_hint = entity_hint or entity_from_error
    all_candidates = _find_method_overloads(
        method_name, api_index, resolved_entity_hint
    )

    given_arity = len(given_arg_types) if given_arg_types else None
    if given_arity is not None and all_candidates:
        arity_matched = [c for c in all_candidates if len(c["parameters"]) == given_arity]
        arity_mismatched = [c for c in all_candidates if len(c["parameters"]) != given_arity]
        ordered = arity_matched + arity_mismatched
    else:
        ordered = all_candidates

    result: Dict[str, Any] = {
        "is_overload_error": True,
        "method_name": method_name,
        "entity_hint": resolved_entity_hint,
        "given_arg_types": given_arg_types,
        "candidates": ordered[:max_candidates],
        "total_candidates_found": len(all_candidates),
    }

    if ordered:
        lines = [
            f"- {c['entity']}.{c['signature']}" for c in ordered[:max_candidates]
        ]
        given_str = (
            f" Given argument types: ({', '.join(given_arg_types)})."
            if given_arg_types else ""
        )
        truncated_note = (
            f"\n(showing {max_candidates} of {len(all_candidates)} candidates found)"
            if len(all_candidates) > max_candidates else ""
        )
        result["suggestion"] = (
            f"pythonnet could not match your call to any overload of '{method_name}'."
            f"{given_str} Candidate overload signatures from the indexed API docs:\n"
            + "\n".join(lines) + truncated_note +
            "\nMatch your call's argument count, types, and order to one of these "
            "signatures. If none fit, call flextools_get_object_api on the "
            "containing interface to double-check."
        )
    else:
        result["suggestion"] = (
            f"pythonnet could not match your call to any overload of '{method_name}', "
            f"and no candidate signatures were found in the indexed API docs. "
            f"Double-check the argument count/types/order against the LibLCM source, "
            f"or call flextools_get_object_api to inspect the containing interface."
        )

    return result


def _collect_all_imported_names(code: str) -> Optional[Set[str]]:
    """Collect every name bound by an import in `code` via AST.

    Issue #41: the old regex (`from \\w+ import ([^#\\n]+)`) only saw the first
    physical line of an import, so parenthesized / multi-line forms like

        from flexicon import (
            SegmentOperations,
            WordformOperations,
        )

    left SegmentOperations / WordformOperations out of the imported set and the
    missing-imports gate then false-rejected valid code. AST parsing normalizes
    all import shapes (parenthesized, multi-line, aliased) into one name list.

    Both the original name and any alias are recorded (the missing-imports gate
    compares against the original Operations-class names). Returns None when the
    code can't be parsed, signalling the caller to fall back to the regex scan.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name and alias.name != "*":
                    names.add(alias.name)
                if alias.asname:
                    names.add(alias.asname)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name:
                    names.add(alias.name)
                    names.add(alias.name.rsplit(".", 1)[-1])
                if alias.asname:
                    names.add(alias.asname)
    return names


def _names_only_used_as_project_attribute(code: str, names: Set[str]) -> Set[str]:
    """The subset of ``names`` that appear ONLY as ``project.<name>`` (issue #304)."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return set()
    as_project_attr: Set[str] = set()
    as_other: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in names:
            as_other.add(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in names:
            if isinstance(node.value, ast.Name) and node.value.id == "project":
                as_project_attr.add(node.attr)
            else:
                as_other.add(node.attr)
    return as_project_attr - as_other


def detect_missing_operations_imports(code: str, api_mode: str) -> dict:
    """Detect Operations classes used without imports and suggest what to add.

    Args:
        code: User's module/operation code
        api_mode: Selected API mode ('flexlibs_stable', 'flexicon', 'liblcm')

    Returns:
        dict with 'missing_imports', 'has_missing', and 'suggestion'
    """
    result = {
        "missing_imports": [],
        "has_missing": False,
        "suggestion": ""
    }

    # Find all words that match Operations class names using compiled pattern
    matches = _PATTERN_KNOWN_OPS.findall(_code_for_pattern_scan(code))

    if not matches:
        return result

    # Issue #41: collect imported names via AST so parenthesized / multi-line
    # imports are seen. Fall back to the single-line regex only when the code
    # can't be parsed (it can't run in that state either, but the regex keeps
    # behavior unchanged for the unparsable path).
    imported = _collect_all_imported_names(code)
    if imported is None:
        import_lines = _PATTERN_IMPORT_STMT.findall(code)
        imported = set()
        for line in import_lines:
            # Parse comma-separated imports; strip `X as Y` aliases to the name.
            parts = [p.strip().split(" as ")[0].strip() for p in line.split(',')]
            imported.update(parts)

    # Find missing imports
    used = set(matches)
    missing = used - imported
    # Issue #304: `project.WordformOperations` is an attribute on project,
    # not a use of the class -- importing it fixes nothing (the attribute
    # still does not exist), so never suggest the import for a name that
    # only appears that way. invalid_api_chain names the real accessor.
    if missing:
        missing -= _names_only_used_as_project_attribute(code, missing)

    if missing:
        result["has_missing"] = True
        result["missing_imports"] = sorted(list(missing))

        library = "flexicon" if api_mode == "flexicon" else "flexlibs"
        import_stmt = f"from {library} import {', '.join(sorted(missing))}"

        result["suggestion"] = (
            f"Code uses {len(missing)} Operations class(es) without importing: {', '.join(sorted(missing))}. "
            f"Add this import at the top:\n\n    {import_stmt}\n"
        )

    return result


def detect_wrong_library_imports(code: str, api_mode: str) -> dict:
    """Gate #2: Detect if user code imports from the wrong library for the selected API mode.

    Args:
        code: User's module/operation code
        api_mode: Selected API mode ('flexlibs_stable', 'flexicon', 'liblcm')

    Returns:
        dict with 'has_wrong_imports', 'wrong_imports', and 'suggestion'
    """
    result = {
        "has_wrong_imports": False,
        "wrong_imports": [],
        "suggestion": ""
    }

    # Extract all import statements
    import_pattern = r'(?:from|import)\s+([\w.]+)'
    imports = re.findall(import_pattern, _code_for_pattern_scan(code))

    if api_mode == "flexicon":
        # In flexicon mode, flag imports from stable flexlibs. `flexlibs2` is the
        # deprecated import alias for flexicon (it still resolves), so it is NOT
        # wrong here -- only true stable-flexlibs imports are.
        wrong_libs = [
            imp for imp in imports
            if imp.startswith('flexlibs') and not imp.startswith('flexlibs2')
        ]
        if wrong_libs:
            result["has_wrong_imports"] = True
            result["wrong_imports"] = wrong_libs
            result["suggestion"] = (
                f"Code in flexicon mode is importing from flexlibs (stable). "
                f"Detected: {', '.join(set(wrong_libs))}. "
                f"Use 'from flexicon import ...' instead for API consistency."
            )

    elif api_mode == "flexlibs_stable":
        # In stable mode, warn about flexicon imports (including the deprecated
        # flexlibs2 alias) that target the wrong library.
        wrong_libs = [
            imp for imp in imports
            if imp.startswith('flexicon') or imp.startswith('flexlibs2')
        ]
        if wrong_libs:
            result["has_wrong_imports"] = True
            result["wrong_imports"] = wrong_libs
            result["suggestion"] = (
                f"Code in flexlibs (stable) mode is importing from flexicon. "
                f"Detected: {', '.join(set(wrong_libs))}. "
                f"Use 'from flexlibs import ...' for API consistency."
            )

    return result


def detect_unknown_flexicon_imports(
    code_tree: Optional[ast.AST], api_index: Optional[Any] = None
) -> dict:
    """Issue #305: flag ``from flexicon import X`` / ``import flexicon.X`` names
    that flexicon does not export, with did-you-mean candidates.

    Thin wrapper over ``flexicon_imports.check_imports`` (static read of the
    installed package, index fallback, fail open) that supplies the
    FLExProject accessor map so an accessor imported as if it were a class
    (``InflectionFeatures``) is answered with ``project.InflectionFeatures``.
    """
    try:
        try:
            from .flexicon_imports import check_imports
        except (ImportError, ValueError) as _dual_first_exc:
            try:
                from server.flexicon_imports import check_imports
            except (ImportError, ValueError) as _dual_second_exc:
                raise _dual_second_exc from _dual_first_exc
        return check_imports(code_tree, api_index, _accessor_to_ops_map(api_index))
    except (ImportError, ValueError):
        raise
    except Exception:  # noqa: BLE001 -- a checker bug must never block a run
        return {"has_unknown": False, "issues": [], "did_you_mean": [], "suggestion": ""}


def detect_unknown_import_error(error_msg: str, api_index: Optional[Any] = None) -> dict:
    """Issue #305 runtime twin: candidates for a raised flexicon ImportError."""
    try:
        try:
            from .flexicon_imports import diagnose_import_error
        except (ImportError, ValueError) as _dual_first_exc:
            try:
                from server.flexicon_imports import diagnose_import_error
            except (ImportError, ValueError) as _dual_second_exc:
                raise _dual_second_exc from _dual_first_exc
        return diagnose_import_error(error_msg, api_index, _accessor_to_ops_map(api_index))
    except (ImportError, ValueError):
        raise
    except Exception:  # noqa: BLE001 -- enrichment only
        return {"is_unknown_import": False}


# ============================================================
# getall-contract SPEC (specs/getall-contract/SPEC.md) Level 3:
# raw one-shot iterator/generator unsafe-idiom advisory
# (flexlibs_stable mode only -- see cycle-4 reversal below)
# ============================================================
#
# HISTORY / REVERSAL NOTE (cycle-4, getall-contract):
# This detector previously fired in FLEXICON mode, keyed off the reconciled
# `returns.type` container-shape wording (shape (a) list / (b) smart
# collection / (c) `EnumerableWrapper`) applied by a since-removed
# flexicon_analyzer post-process step. Flexicon 4.3.0 standardized
# `EnumerableWrapper.GetAll()` docstrings and upgraded the class itself
# (`flexicon/code/BaseOperations.py`, commit 205d5a9) so it now *safely*
# supports `len()`, subscript/slice, and repeat iteration by caching the
# materialized list on first access (`_ensure_list()`) -- it is a genuine
# behavioral collection, not a one-shot generator. The flexicon-mode shape
# taxonomy and this detector's advisory are therefore obsolete for flexicon
# mode and the scope is INVERTED: silent in flexicon mode, active only in
# `flexlibs_stable` mode, where FLExProject exposes several methods that are
# still raw one-shot C# iterators/IronPython generators.
#
# Flexlibs stable has no per-return-type index data to key off (the stable
# index's `return_type` field is blank for every function/method today), so
# unlike the removed flexicon-mode approach this is a conservative,
# hand-curated allowlist rather than an index-derived resolution. Membership
# is based on `../flexlibs/flexlibs/code/FLExProject.py` docstrings that
# explicitly say "iterator" or "generator" (verified 2026-07-20 against
# flexlibs stable v1.2.8's `FLExProject.py`):
#   - LexiconAllEntries       -- "Returns an iterator over all entries..."
#   - LexiconAllEntriesSorted -- generator (`yield`)
#   - ObjectsIn               -- "Returns an iterator over all the objects..."
#   - GetLexicalRelationTypes -- "Returns an iterator over LexRefType objects..."
#   - ReversalEntries         -- "Returns an iterator for the reversal entries..."
#   - TextsGetAll             -- "A generator that returns all the texts..."
# Explicitly NOT included (confirmed safe by docstring/return type): the
# `GetAllSemanticDomains` real Python `list`, and the `GetAllVernacularWSs`/
# `GetAllAnalysisWSs` `set` (len()-safe; subscript is a separate, unrelated
# concern not covered by this detector).
#
# LIMITATION: this allowlist is not exhaustive -- new stable-mode functions
# with the same raw-iterator hazard won't be flagged until added here. This
# is a deliberate conservative/low-false-positive tradeoff (SPEC.md cycle-4
# guidance) rather than a fragile source-text heuristic. Re-verified
# 2026-09-27 against flexlibs stable v1.2.8's bundled index
# (`flexlibs_api_v1.2.8.json`): `return_type` is still blank for all 71
# FLExProject methods (`methods_with_return_type: 0`), so the allowlist
# remains index-independent. Revisit only if a future flexlibs stable
# ships reliable return-type index data.
STABLE_ONE_SHOT_METHODS = {
    "LexiconAllEntries",
    "LexiconAllEntriesSorted",
    "ObjectsIn",
    "GetLexicalRelationTypes",
    "ReversalEntries",
    "TextsGetAll",
}


def _stable_one_shot_call(call: ast.Call) -> Optional[str]:
    """Resolve a `project.<StableOneShotMethod>(...)` call to its method name.

    Only matches the flat `FLExProject` calling convention used by flexlibs
    stable (`project.MethodName(...)`); returns None otherwise.
    """
    func = call.func
    if not isinstance(func, ast.Attribute):
        return None
    if func.attr not in STABLE_ONE_SHOT_METHODS:
        return None
    receiver = func.value
    if isinstance(receiver, ast.Name) and receiver.id == "project":
        return func.attr
    return None


def _is_name(node: Optional[ast.AST], name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def detect_getall_unsafe_idiom(
    code_tree: Optional[ast.AST],
    api_mode: str,
    api_index: Optional[Any] = None,
) -> dict:
    """getall-contract SPEC §6 Level 3 (cycle-4 reversal): flag unsafe idioms
    on a raw one-shot FLExProject iterator/generator result.

    Scoped to `api_mode == 'flexlibs_stable'` ONLY -- silent in flexicon mode
    (flexicon 4.3.0's `EnumerableWrapper.GetAll()` is a genuine, safe
    behavioral collection; see the module-level HISTORY note above) and
    silent in any other mode.

    Flags `len()`, subscript/slice, truthiness (`if not x` / `if x`), and
    double/multi-consume (repeated `for` iteration) on the result of a
    `project.<StableOneShotMethod>(...)` call (see `STABLE_ONE_SHOT_METHODS`
    for the allowlist and its docstring-sourced rationale).

    Non-blocking (advisory only) -- this never rejects code, it only attaches
    guidance.

    No false positive on plain `for x in ...():` (single-pass iteration) or a
    single-pass `next(...)` consume -- both are safe on a one-shot iterator.

    `api_index` is accepted for call-site compatibility but unused (the
    stable-mode allowlist above is not index-derived; see LIMITATION note).

    Returns dict with:
      - has_unsafe_idiom: bool
      - issues: list[dict] -- {variable, entity, shape, idioms, lineno, suggestion}
      - suggestion: combined human-readable advisory
    """
    result: Dict[str, Any] = {"has_unsafe_idiom": False, "issues": [], "suggestion": ""}
    if api_mode != "flexlibs_stable" or code_tree is None:
        return result

    # Track `var = project.<StableOneShotMethod>(...)` assignments.
    tracked: Dict[str, Dict[str, Any]] = {}
    for node in ast.walk(code_tree):
        if not (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Call)
        ):
            continue
        method_name = _stable_one_shot_call(node.value)
        if method_name is None:
            continue
        tracked[node.targets[0].id] = {
            "entity": method_name,
            "shape": "c",
            "lineno": node.lineno,
        }

    issues: List[Dict[str, Any]] = []

    # --- len() / subscript / truthiness, via a tracked variable OR directly
    # on the inline `project.<method>(...)` call. ---
    for node in ast.walk(code_tree):
        target_entity: Optional[str] = None
        idiom: Optional[str] = None
        var_name = "<inline result>"
        lineno = getattr(node, "lineno", 0)

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len" and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Name) and arg.id in tracked:
                var_name = arg.id
                target_entity = tracked[arg.id]["entity"]
                idiom = "len()"
            elif isinstance(arg, ast.Call):
                method_name = _stable_one_shot_call(arg)
                if method_name:
                    target_entity, idiom = method_name, "len()"
        elif isinstance(node, ast.Subscript):
            base = node.value
            if isinstance(base, ast.Name) and base.id in tracked:
                var_name = base.id
                target_entity = tracked[base.id]["entity"]
                idiom = "subscript/slice"
            elif isinstance(base, ast.Call):
                method_name = _stable_one_shot_call(base)
                if method_name:
                    target_entity, idiom = method_name, "subscript/slice"
        elif isinstance(node, (ast.If, ast.While)):
            test = node.test
            name_node = test if isinstance(test, ast.Name) else (
                test.operand if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) else None
            )
            if isinstance(name_node, ast.Name) and name_node.id in tracked:
                var_name = name_node.id
                target_entity = tracked[name_node.id]["entity"]
                idiom = "truthiness"

        if idiom and target_entity:
            issues.append({
                "variable": var_name,
                "entity": target_entity,
                "shape": "c",
                "idioms": [idiom],
                "lineno": lineno,
                "suggestion": (
                    f"{('`' + var_name + '` =') if var_name != '<inline result>' else 'The result of'} "
                    f"project.{target_entity}(...) is a raw one-shot iterator/generator (flexlibs "
                    f"stable); {idiom} on it directly is unsafe. Wrap it once: "
                    f"list(project.{target_entity}(...)) before using len(), subscripting, or "
                    f"iterating more than once."
                ),
            })

    # --- double/multi-consume via repeated `for x in var:` over the same
    # tracked variable. ---
    for var_name, info in tracked.items():
        for_loop_count = sum(
            1
            for node in ast.walk(code_tree)
            if isinstance(node, ast.For) and _is_name(node.iter, var_name)
        )
        if for_loop_count > 1:
            issues.append({
                "variable": var_name,
                "entity": info["entity"],
                "shape": "c",
                "idioms": ["double-consume (repeated iteration)"],
                "lineno": info["lineno"],
                "suggestion": (
                    f"`{var_name}` = project.{info['entity']}(...) is iterated more than once "
                    f"(double/multi-consume). This is a raw one-shot iterator/generator (flexlibs "
                    f"stable) -- wrap it once: {var_name} = list(project.{info['entity']}(...)) "
                    f"before iterating it more than once."
                ),
            })

    if not issues:
        return result

    result["has_unsafe_idiom"] = True
    result["issues"] = issues
    result["suggestion"] = " ".join(i["suggestion"] for i in issues)
    return result


def detect_undefined_variables(code: str, tree: ast.AST | None = None) -> dict:
    """Detect likely undefined variables in code using static analysis.

    Looks for variable usage patterns that suggest undefined names:
    - CapitalizedName(...) - likely undeclared class/function (e.g., API_MODE_IMPORTS, SomeOperations)
    - UPPERCASE_VAR - likely internal variable or constant
    - References to MCP internals

    Args:
        code: Python source code string
        tree: Optional pre-parsed AST (if provided, code is not re-parsed)

    Returns dict with:
      - has_undefined: bool - whether undefined variables detected
      - undefined_vars: list - variable names that appear undefined
      - suggestion: str - guidance for fixing
    """
    try:
        # Use pre-parsed tree if provided, otherwise parse
        if tree is None:
            tree = ast.parse(code)
        defined_names = set()
        used_names = set()

        def _bind_target(target: ast.AST) -> None:
            """Recursively mark every name bound by `target` as defined.

            Issue #121 sibling: a binding target isn't always a bare
            `ast.Name` -- tuple/list unpacking (`for K, V2 in ...`) and
            starred targets (`a, *rest = ...`) are also binding forms. This
            single recursive helper is shared by every visitor below so
            adding a new binding *statement* (for/with/comprehension/...)
            never needs to re-derive the Name/Tuple/List/Starred ladder.
            """
            if isinstance(target, ast.Name):
                defined_names.add(target.id)
            elif isinstance(target, (ast.Tuple, ast.List)):
                for elt in target.elts:
                    _bind_target(elt)
            elif isinstance(target, ast.Starred):
                _bind_target(target.value)
            # Other target shapes (Attribute, Subscript) bind an attribute/item
            # on an already-existing object, not a new name -- nothing to add.

        def _bind_args(args: ast.arguments) -> None:
            """Mark every name bound by a function/lambda parameter list."""
            for arg in (
                list(getattr(args, "posonlyargs", []) or [])
                + list(args.args)
                + list(args.kwonlyargs)
            ):
                defined_names.add(arg.arg)
            if args.vararg:
                defined_names.add(args.vararg.arg)
            if args.kwarg:
                defined_names.add(args.kwarg.arg)

        class NameCollector(ast.NodeVisitor):
            def visit_FunctionDef(self, node):
                defined_names.add(node.name)
                _bind_args(node.args)
                self.generic_visit(node)

            def visit_AsyncFunctionDef(self, node):
                defined_names.add(node.name)
                _bind_args(node.args)
                self.generic_visit(node)

            def visit_Lambda(self, node):
                _bind_args(node.args)
                self.generic_visit(node)

            def visit_ClassDef(self, node):
                defined_names.add(node.name)
                self.generic_visit(node)

            def visit_Assign(self, node):
                # Track assignments (x = value), including tuple/list/starred
                # unpacking targets (a, b = ... / a, *rest = ...).
                for target in node.targets:
                    _bind_target(target)
                self.generic_visit(node)

            def visit_AnnAssign(self, node):
                # x: int = value (and bare annotations x: int, which don't
                # actually bind at runtime -- but treating them as bound is
                # the safe direction for a "reject" gate: it only reduces
                # false positives).
                _bind_target(node.target)
                self.generic_visit(node)

            def visit_AugAssign(self, node):
                # x += 1 -- also a Load of x, but visit_Name already records
                # that; here we just make sure the target counts as defined.
                _bind_target(node.target)
                self.generic_visit(node)

            def visit_NamedExpr(self, node):
                # Walrus: (N := 5)
                _bind_target(node.target)
                self.generic_visit(node)

            def visit_For(self, node):
                _bind_target(node.target)
                self.generic_visit(node)

            def visit_AsyncFor(self, node):
                _bind_target(node.target)
                self.generic_visit(node)

            def visit_With(self, node):
                for item in node.items:
                    if item.optional_vars is not None:
                        _bind_target(item.optional_vars)
                self.generic_visit(node)

            def visit_AsyncWith(self, node):
                for item in node.items:
                    if item.optional_vars is not None:
                        _bind_target(item.optional_vars)
                self.generic_visit(node)

            def visit_ExceptHandler(self, node):
                # except SomeError as e:
                if node.name:
                    defined_names.add(node.name)
                self.generic_visit(node)

            def visit_Global(self, node):
                for name in node.names:
                    defined_names.add(name)
                self.generic_visit(node)

            def visit_Nonlocal(self, node):
                for name in node.names:
                    defined_names.add(name)
                self.generic_visit(node)

            def _visit_comprehension_generators(self, node):
                for gen in node.generators:
                    _bind_target(gen.target)
                self.generic_visit(node)

            visit_ListComp = _visit_comprehension_generators
            visit_SetComp = _visit_comprehension_generators
            visit_DictComp = _visit_comprehension_generators
            visit_GeneratorExp = _visit_comprehension_generators

            def visit_ImportFrom(self, node):
                # Track imports
                for alias in node.names:
                    defined_names.add(alias.asname or alias.name)
                self.generic_visit(node)

            def visit_Import(self, node):
                # Track imports
                for alias in node.names:
                    defined_names.add(alias.asname or alias.name)
                self.generic_visit(node)

            def visit_Name(self, node):
                # Track name usage
                if isinstance(node.ctx, ast.Load):  # Reading, not writing
                    used_names.add(node.id)
                self.generic_visit(node)

        collector = NameCollector()
        collector.visit(tree)

        # Add built-in names (module-level constant, not recreated per call)
        defined_names.update(_BUILTIN_NAMES)

        # Find undefined variables
        undefined = used_names - defined_names

        # Filter out likely false positives (imported in patterns, etc)
        suspicious = []
        for var in undefined:
            # Flag internal-looking names and MCP variables
            if (var.startswith("API_") or var.isupper() or
                var[0].isupper() and "Operations" in var or
                "API_MODE" in var):
                suspicious.append(var)

        if suspicious:
            return {
                "has_undefined": True,
                "undefined_vars": sorted(suspicious),
                "suggestion": f"Undefined variables detected: {', '.join(suspicious)}. Make sure all classes and modules are imported (e.g., 'from flexicon import ...'). Do not use internal MCP variables like API_MODE_IMPORTS."
            }

        return {"has_undefined": False, "undefined_vars": []}

    except SyntaxError:
        # Can't parse code, skip check
        return {"has_undefined": False, "undefined_vars": []}


def validate_project_context(project_name: str, write_enabled: bool, session_initialized: bool = False) -> dict:
    """Validate project context and show what will be affected."""

    if not project_name:
        return {
            "error": "project_name_required",
            "message": "Project name must be set before running operations",
            "how_to_set": [
                "Option 1: Set in start(project_name='MyProject')",
                "Option 2: Set in this call with project_name='MyProject' parameter"
            ],
        }

    return {
        "project_validated": True,
        "target_project": project_name,
        "write_mode": "ENABLED - will modify project" if write_enabled else "READ-ONLY - safe exploration",
        "ready_to_execute": True
    }


def format_cud_warning(cud_info: dict, write_enabled: bool, confirmed: bool = False) -> dict:
    """Format enhanced warning with staged confirmation for data-affecting operations.

    Args:
        cud_info: Dict with 'operations', 'risks', 'affected_types'
        write_enabled: Whether write mode is enabled
        confirmed: Whether user has confirmed code review

    Shows clear progression through safety stages.
    """
    if not confirmed:
        # Stage 1: Code review
        return {
            "confirmation_required": True,
            "stage": "code_review",
            "reason": "This operation involves Create/Update/Delete actions",
            "detected_operations": cud_info["operations"],
            "potential_risks": cud_info["risks"],
            "affected_data": cud_info["affected_types"],
            "current_state": {
                "write_mode": "ENABLED" if write_enabled else "DISABLED (dry-run)",
                "confirmed": False
            },
            "progress": "1/3 - YOU ARE HERE: Review the code",
            "what_happens_next": (
                "Set confirmed=True to proceed to dry-run mode (RECOMMENDED: write_enabled will remain False)"
                if not write_enabled
                else "DANGER: Write mode is enabled. STRONGLY recommend setting write_enabled=False first"
            ),
            "safe_progression": [
                "1. Review the code carefully (YOU ARE HERE)",
                "2. Set confirmed=True with write_enabled=False to dry-run",
                "3. Review dry-run output",
                "4. Backup your project",
                "5. Set confirmed=True with write_enabled=True to execute"
            ]
        }

    if confirmed and not write_enabled:
        # Stage 2: Dry-run
        return {
            "executing": "dry_run",
            "stage": "dry_run",
            "confirmed": True,
            "write_mode": "DISABLED",
            "progress": "2/3 - DRY-RUN: Showing what WOULD happen",
            "will_modify_database": False,
            "note": "This shows exactly what would happen if write_enabled=True",
            "next_steps": [
                "1. Review the dry-run output above carefully",
                "2. Backup your project (if output looks good)",
                "3. Run again with write_enabled=True to execute"
            ]
        }

    if confirmed and write_enabled:
        # Stage 3: Execute
        return {
            "executing": "live",
            "stage": "execute",
            "confirmed": True,
            "write_mode": "ENABLED",
            "progress": "3/3 - EXECUTING: Making changes to database",
            "will_modify_database": True,
            "operations_that_will_execute": cud_info["operations"],
            "affected_data": cud_info["affected_types"],
            "warning": "DATABASE WILL BE MODIFIED - MAKE SURE YOU HAVE A BACKUP!",
            "final_check": "Backup complete? Ready to proceed?"
        }

    # Unreachable - covers all cases (confirmed: bool, write_enabled: bool)
    return {}


def _collect_assign_call_nodes(
    tree: ast.AST,
) -> Tuple[List[ast.Assign], List[ast.Call], List[_BindingNode]]:
    """One ast.walk pass producing Assign, Call, and sibling-binding lists for
    the alias/mutation helpers below to consume. Replaces the four separate
    walks the helpers used to do.

    The returned `assigns` list is `ast.Assign` nodes ONLY -- unchanged from
    before Cycle 2 / Finding B -- because `_find_cast_alias_property_writes`
    and `_iter_assign_pairs`'s own tuple-unpacking special case both iterate
    `.targets` directly and would raise `AttributeError` on an `ast.AnnAssign`/
    `ast.NamedExpr`/`ast.For`/`ast.withitem` node (none of which has a
    `.targets` attribute). The third return value, `bindings`, carries exactly
    those sibling forms (never `ast.Assign`, to avoid double-processing when a
    caller concatenates `assigns + bindings` for `_resolve_facade_names`/
    `_resolve_alias_maps`, the only two consumers that should ever see them).
    """
    assigns: List[ast.Assign] = []
    calls: List[ast.Call] = []
    bindings: List[_BindingNode] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            assigns.append(node)
        elif isinstance(node, ast.Call):
            calls.append(node)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr, ast.For, ast.withitem)):
            bindings.append(node)
    return assigns, calls, bindings


def _resolve_alias_maps(
    assigns: List[_BindingNode],
    facade_names: Optional[Set[str]] = None,
    accessor_to_ops: Optional[Dict[str, str]] = None,
) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Build (operations_aliases, cast_aliases) in a single pass over Assigns.

    Operations alias shape:   posOps = POSOperations(project)
                              lex = fx.LexEntry           (facade accessor)
                              lex, lists = fx.LexEntry, fx.PossibilityLists
                              b = a   (chained -- b inherits a's class)
    Cast alias shape:         s_typed = ILexSense(sense)

    Generic operations match (Name ending in 'Operations', single positional
    arg) survives flexicon adding new Operations classes in parallel without
    us touching a hardcoded list. Generic cast match ('I' + Uppercase) avoids
    false positives like 'IndexCounter' (lowercase second char).

    The facade-accessor shapes need both `facade_names` (from
    `_resolve_facade_names`) and `accessor_to_ops` (from
    `_accessor_to_ops_map`); omit either and only the pre-#130 shapes are
    recognized. They are what makes `lex = fx.LexEntry` followed by
    `lex.SetLexemeForm(...)` reach the index's `is_mutating` lookup instead of
    being certified read-only (issue #130, scope table rows 4 and 5).

    Note: deliberately does NOT clear aliases on reassignment to something
    unrelated. False positives are safer than false negatives (#8); the
    downstream API-index lookup still determines whether a method is
    actually mutating.
    """
    facades = _FACADE_INJECTED_NAMES if facade_names is None else facade_names
    accessors = accessor_to_ops or {}
    operations: Dict[str, str] = {}
    casts: Dict[str, str] = {}
    for node in assigns:
        for target, rhs in _iter_assign_pairs(node):
            if not isinstance(target, ast.Name):
                continue
            target_name = target.id
            if isinstance(rhs, ast.Call) and isinstance(rhs.func, ast.Name):
                func_id = rhs.func.id
                if func_id.endswith("Operations") and len(rhs.args) == 1:
                    operations[target_name] = func_id
                elif (
                    len(func_id) >= 2
                    and func_id[0] == "I"
                    and func_id[1].isupper()
                    and len(rhs.args) >= 1
                ):
                    casts[target_name] = func_id
            elif (
                isinstance(rhs, ast.Attribute)
                and isinstance(rhs.value, ast.Name)
                and rhs.value.id in facades
            ):
                # `lex = fx.LexEntry` / `lex = project.LexEntry`: bind the name
                # to the Operations class the facade accessor returns, so a
                # later `lex.SetLexemeForm(...)` resolves the same way an
                # inline `fx.LexEntry.SetLexemeForm(...)` does.
                ops_class = accessors.get(rhs.attr)
                if ops_class:
                    operations[target_name] = ops_class
            elif (
                isinstance(rhs, ast.Attribute)
                and isinstance(rhs.value, ast.Name)
                and rhs.value.id in casts
            ):
                parent_iface = casts[rhs.value.id]
                inferred = _CAST_ALIAS_FROM_TYPED_PROPERTY.get(
                    (parent_iface, rhs.attr)
                )
                if inferred:
                    casts[target_name] = inferred
            elif isinstance(rhs, ast.Name):
                # Chained rebind: propagate both alias kinds symmetrically so
                #     a = ILexEntry(x)
                #     b = a
                # gives casts['b'] == 'ILexEntry'. Without this, detect_casting_needs
                # (issue #15 fix) would still flag b.LexemeFormOA even though `a` is
                # a known cast.
                if rhs.id in operations:
                    operations[target_name] = operations[rhs.id]
                elif rhs.id in casts:
                    casts[target_name] = casts[rhs.id]
    return operations, casts


def _find_receiver_resolved_operations_calls(
    calls: List[ast.Call],
    accessor_to_ops: Dict[str, str],
    operations_aliases: Dict[str, str],
    facade_names: Optional[Set[str]] = None,
) -> List[Tuple[str, str, int]]:
    """Find `<receiver>.method(...)` calls whose receiver types to an Operations class.

    Every shape `_resolve_receiver_ops_class` knows is covered in one pass:

        posOps.Create(...)                    alias of POSOperations(project)
        lex.SetLexemeForm(...)                alias of fx.LexEntry (#130)
        LexEntryOperations(project).Create()  inline construction
        project.Senses.SetGloss(...)          injected facade accessor
        fx.LexEntry.SetLexemeForm(...)        attached facade accessor (#130)

    Returns (class_name, method_name, line_num) triples to be merged with the
    regex-detected operations calls. Was alias-only before issue #130, which
    is why the facade shapes reached no index lookup at all.
    """
    results: List[Tuple[str, str, int]] = []
    for node in calls:
        if not isinstance(node.func, ast.Attribute):
            continue
        ops_class = _resolve_receiver_ops_class(
            node.func.value, accessor_to_ops, operations_aliases, facade_names
        )
        if ops_class:
            results.append((ops_class, node.func.attr, node.lineno))
    return results


def _describe_receiver(node: ast.AST) -> str:
    """Best-effort dotted source text for a call receiver, for user-facing rows.

    `fx.LexEntry` -> "fx.LexEntry"; anything that isn't a plain Name/Attribute
    chain degrades to a placeholder rather than failing, since this only ever
    feeds a message.
    """
    parts: List[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    elif isinstance(current, ast.Call):
        parts.append("<call>")
    else:
        parts.append("<expr>")
    return ".".join(reversed(parts))


def _indexed_mutating_method_names(api_index: Optional[Any]) -> Set[str]:
    """Every method name the flexicon index marks `is_mutating` on ANY entity.

    Issue #130 suggestion 3 (fail closed): an unresolvable receiver reaching a
    mutating method was silently treated as read-only, which turns a stale or
    incomplete index from a reporting gap into a SAFETY hole -- the next
    un-annotated bridge constructor would reopen exactly this bug. Names in
    this set are enough to treat such a call as a SUSPECTED mutation, which
    fails the unprotected_writes gate instead of certifying it away.

    Deliberately index-derived rather than a verb-prefix guess: the index is
    the same authority Step 2 consults, so nothing is flagged mutating here
    that flexicon does not itself declare mutating somewhere.
    """
    if api_index is None:
        return set()
    flexicon = getattr(api_index, "flexicon", None) or {}
    names: Set[str] = set()
    for entity in (flexicon.get("entities") or {}).values():
        for method in entity.get("methods", []) or []:
            if method.get("is_mutating") and method.get("name"):
                names.add(method["name"])
    return names


def _indexed_operations_class_names(api_index: Optional[Any]) -> Set[str]:
    """Every indexed entity name that ends in "Operations" (64 in the shipped
    flexicon_api_v4.7.0.json).

    Cycle 2 / Finding A: Step 2b's fallback for Step 1's static
    `LexSenseOperations.Method(...)` receiver form -- `_resolve_receiver_ops_class`
    does not itself cover a bare class-name-as-receiver, only facade accessors,
    inline construction, and local aliases. The fallback membership-tests
    against THIS set rather than doing a bare `receiver.id.endswith("Operations")`
    suffix test: a suffix-only check grants authoritatively-classified status
    (`continue`, meaning "Step 2 already handled this") to any name that merely
    LOOKS like an Operations class -- a local variable
    (`myOperations = get_agent_ops()`), or a class the index has never heard of
    (`ZzzOperations`) -- with no index lookup at all. That directly contradicts
    the design principle documented in the closing paragraph of
    `_indexed_mutating_method_names` above ("Deliberately index-derived rather
    than a verb-prefix guess"): the index is the same authority Step 2 consults, so nothing
    is treated as authoritatively classified here that the index does not
    itself know about. Deliberately does NOT reuse the `entities` local built
    in `certify_script_readonly` -- that name is rebound to `{}` in the
    `else` branch when `api_index.flexicon` is falsy, so a stale reference
    would silently go empty at the wrong times.
    """
    if api_index is None:
        return set()
    flexicon = getattr(api_index, "flexicon", None) or {}
    return {
        name
        for name in (flexicon.get("entities") or {}).keys()
        if name.endswith("Operations")
    }


def _ops_class_member_records(
    api_index: Optional[Any], class_name: str
) -> Optional[Tuple[Dict[str, Dict[str, Any]], Set[str]]]:
    """(methods by name, property names) for an indexed class, inherited ones
    included, or None when the class or ANY of its ancestors is not indexed.

    Issue #306: `project.LexEntry.MoveUp(...)` is defined on BaseOperations,
    not LexEntryOperations, so an own-methods-only lookup misreads every
    inherited call as "method not in index". Own records win over inherited
    ones. None means "membership cannot be decided" -- callers must not treat
    a name as unknown on a class whose ancestry the index does not fully
    cover.
    """
    if api_index is None:
        return None
    flexicon = getattr(api_index, "flexicon", None) or {}
    entities = flexicon.get("entities") or {}
    methods: Dict[str, Dict[str, Any]] = {}
    properties: Set[str] = set()
    pending = [class_name]
    seen: Set[str] = set()
    while pending:
        name = pending.pop(0)
        if name in seen or name == "object":
            continue
        seen.add(name)
        entity = entities.get(name)
        if not entity:
            return None
        for m in entity.get("methods", []) or []:
            m_name = m.get("name")
            if m_name and m_name not in methods:
                methods[m_name] = m
        for p in entity.get("properties", []) or []:
            if p.get("name"):
                properties.add(p["name"])
        pending.extend(entity.get("base_classes") or [])
    return methods, properties


def _ops_class_membership_decidable(
    class_name: str,
    members: Optional[Tuple[Dict[str, Dict[str, Any]], Set[str]]],
) -> bool:
    """True when "method not found on `class_name`" really means "no such
    method": an Operations class whose whole ancestry is indexed and has at
    least one method. Used by detect_unknown_operations_methods (issue #306);
    certify_script_readonly keys its unknown-method branch on that gate's
    findings, so it inherits this test rather than restating it.
    """
    return class_name.endswith("Operations") and bool(members and members[0])


def _ambiguously_bound_names(
    tree: ast.AST,
    bindings: List[_BindingNode],
    accessor_to_ops: Dict[str, str],
    operations_aliases: Dict[str, str],
    facade_names: Set[str],
) -> Set[str]:
    """Names bound to more than one distinct thing anywhere in the script.

    `_resolve_alias_maps` is whole-script and last-write-wins (deliberately,
    for the over-reporting write gate -- #8). The unknown_method gate
    (#306) REJECTS, so it must not trust an alias that may point elsewhere at
    the call site: `ops` bound to ParserOperations in one function and
    LexEntryOperations in another, or rebound to a non-Operations value, or
    also a function parameter / loop / import / except name.

    Each assignment-style binding gets a signature (its resolved Operations
    class, else its right-hand side's AST dump); every other way of binding
    the name (parameters, imports, except-as, unpaired Store targets) gets a
    signature of its own. More than one distinct signature = ambiguous.
    """
    signatures: Dict[str, Set[str]] = {}
    paired_counts: Dict[str, int] = {}

    def _sig(rhs: ast.AST) -> str:
        if isinstance(rhs, ast.Call) and isinstance(rhs.func, ast.Name):
            if rhs.func.id.endswith("Operations") and len(rhs.args) == 1:
                return "ops:" + rhs.func.id
        if (
            isinstance(rhs, ast.Attribute)
            and isinstance(rhs.value, ast.Name)
            and rhs.value.id in facade_names
            and rhs.attr in accessor_to_ops
        ):
            return "ops:" + accessor_to_ops[rhs.attr]
        if isinstance(rhs, ast.Name) and rhs.id in operations_aliases:
            return "ops:" + operations_aliases[rhs.id]
        return "expr:" + ast.dump(rhs)

    for node in bindings:
        for target, rhs in _iter_assign_pairs(node):
            if isinstance(target, ast.Name):
                signatures.setdefault(target.id, set()).add(_sig(rhs))
                paired_counts[target.id] = paired_counts.get(target.id, 0) + 1

    store_counts: Dict[str, int] = {}
    other = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            store_counts[node.id] = store_counts.get(node.id, 0) + 1
        elif isinstance(node, ast.arg):
            other += 1
            signatures.setdefault(node.arg, set()).add(f"other:{other}")
        elif isinstance(node, ast.ExceptHandler) and node.name:
            other += 1
            signatures.setdefault(node.name, set()).add(f"other:{other}")
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                other += 1
                bound = alias.asname or alias.name.split(".")[0]
                signatures.setdefault(bound, set()).add(f"other:{other}")
    for name, count in store_counts.items():
        if count > paired_counts.get(name, 0):
            other += 1
            signatures.setdefault(name, set()).add(f"other:{other}")

    return {name for name, sigs in signatures.items() if len(sigs) > 1}


#: Issue #32: name prefixes that are unambiguously read-only, so an unindexed
#: method with one is never a suspected write, and is an unknown_method /
#: invalid_api_chain finding only when _has_confident_member_typo_match says
#: it is a typo of a real method.
_UNINDEXED_READONLY_PREFIXES = ("Get", "Find", "Is", "Has", "Count", "Contains")

#: Similarity a read-prefixed unindexed name needs to an indexed method before
#: it is treated as a typo of it rather than a newer getter (same floor as the
#: #46 typo auto-fix).
_CONFIDENT_MEMBER_TYPO_RATIO = 0.9


def _is_plausible_member_extension(base: str, tail: str) -> bool:
    """True when `base + tail` reads as a different member, not a typo."""
    if not tail:
        return False
    if tail[0].isupper():
        return True
    return tail in ("s", "es") and tail[0] != base[-1:]


def _has_confident_member_typo_match(name: str, candidates: List[str]) -> bool:
    """True when `name` is very probably a misspelling of one of `candidates`.

    Issue #306 QC: shared by the unknown_method and invalid_api_chain gates
    for Get*/Find*/Is*/Has*/Count*/Contains* names (#32), so a getter newer
    than the index still runs while `GetLexemeFrom` (GetLexemeForm) is caught.
    A candidate counts when the case-insensitive similarity is at least
    _CONFIDENT_MEMBER_TYPO_RATIO and `name` is not a plausible extension of
    it: a new camelCase word (`GetGlossText` after GetGloss) or a plural
    ("s"/"es": `GetForms`, `GetGlosses`) is what a newer method looks like.
    A doubled final letter (`GetGlosss`) or any other lowercase tail is
    still a typo.
    """
    import difflib

    lowered = name.lower()
    for cand in candidates:
        if name.startswith(cand) and _is_plausible_member_extension(cand, name[len(cand):]):
            continue
        if difflib.SequenceMatcher(None, lowered, cand.lower()).ratio() >= _CONFIDENT_MEMBER_TYPO_RATIO:
            return True
    return False


def detect_unknown_operations_methods(
    code_tree: Optional[ast.AST], api_index: Optional[Any] = None
) -> dict:
    """Pre-flight: calls to a method an indexed Operations class does not have.

    Issue #306: a TryWord call on `project.Parser` -- ParserOperations has no
    TryWord -- was classified as a mutating call (fail-closed for "method not
    in index") and rejected as unprotected_writes, so the model kept adding
    guards to a call that could never work. A method absent from a known,
    fully-indexed class is a wrong NAME, not a write: report it as such, with
    the class's real methods as did-you-mean candidates.

    Receivers are typed by the same resolver certify_script_readonly uses, so
    the direct form and the aliased forms agree:

        project.Parser.TryWord(w)                   facade accessor  # doc-check: ignore
        p = project.Parser; p.TryWord(w)            facade alias
        ParserOperations(project).TryWord(w)        inline construction
        ops = ParserOperations(project); ops.TryWord(w)
        ParserOperations.TryWord(w)                 static form

    Conservative: a class not in the index, or whose base classes are not all
    indexed, is skipped; so are `_`-prefixed names and property names. So are
    Get*/Find*/Is*/Has*/Count*/Contains* names (issue #32) unless
    _has_confident_member_typo_match calls them a typo of a real method: a
    getter added to flexicon after the index was built must still run, and a
    less certain wrong getter name fails at runtime with an AttributeError the
    runner already turns into a `did_you_mean` (runtime_error).

    Returns dict with:
      - has_unknown: bool
      - issues: list of {class, method, expr, lineno, col_offset,
        did_you_mean, available_methods, suggestion}
      - suggestion: combined human-readable hint
    """
    if code_tree is None or api_index is None:
        return {"has_unknown": False, "issues": []}
    flexicon = getattr(api_index, "flexicon", None) or {}
    if not flexicon.get("entities"):
        return {"has_unknown": False, "issues": []}

    accessor_to_ops = _accessor_to_ops_map(api_index)
    assigns, calls, bindings = _collect_assign_call_nodes(code_tree)
    facade_names = _resolve_facade_names(assigns + bindings, api_index)
    operations_aliases, _cast_aliases = _resolve_alias_maps(
        assigns + bindings, facade_names, accessor_to_ops
    )
    known_ops_classes = _indexed_operations_class_names(api_index)
    ambiguous = _ambiguously_bound_names(
        code_tree, assigns + bindings, accessor_to_ops, operations_aliases, facade_names
    )

    issues: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str, int]] = set()
    member_cache: Dict[str, Optional[Tuple[Dict[str, Dict[str, Any]], Set[str]]]] = {}
    for node in calls:
        if not isinstance(node.func, ast.Attribute):
            continue
        method_name = node.func.attr
        if method_name.startswith("_"):
            continue
        receiver = node.func.value
        # A receiver (or facade root) whose name is bound to more than one
        # thing cannot be typed at this call site: leave it to the write gate
        # and to runtime rather than hard-reject a possibly valid call.
        _root = receiver.value if isinstance(receiver, ast.Attribute) else receiver
        if isinstance(_root, ast.Name) and _root.id in ambiguous:
            continue
        cls = _resolve_receiver_ops_class(
            receiver, accessor_to_ops, operations_aliases, facade_names
        )
        if cls is None and isinstance(receiver, ast.Name) and receiver.id in known_ops_classes:
            cls = receiver.id
        if cls is None or cls not in known_ops_classes:
            continue
        if cls not in member_cache:
            member_cache[cls] = _ops_class_member_records(api_index, cls)
        members = member_cache[cls]
        if not _ops_class_membership_decidable(cls, members):
            continue
        methods, properties = members
        if method_name in methods or method_name in properties:
            continue
        public = sorted(m for m in methods if not m.startswith("_"))
        # Issue #32 / #306 QC: a read-prefixed name absent from the index may
        # be a getter newer than it, so it is only reported when it is a
        # confident typo of a real method (the chain gate uses the same rule).
        if method_name.startswith(_UNINDEXED_READONLY_PREFIXES) and not _has_confident_member_typo_match(
            method_name, public
        ):
            continue
        key = (cls, method_name, node.lineno)
        if key in seen:
            continue
        seen.add(key)
        close = _suggest_attribute_matches(method_name, public, cutoff=0.5)
        if isinstance(receiver, ast.Call) and isinstance(receiver.func, ast.Name):
            expr = f"{receiver.func.id}(...).{method_name}"
        else:
            expr = f"{_describe_receiver(receiver)}.{method_name}"
        if close:
            hint = "Did you mean: " + ", ".join(close) + "?"
        else:
            hint = (
                "Call flextools_get_object_api(\"" + cls + "\") or "
                "flextools_search_by_capability to find the right method."
            )
        issues.append({
            "class": cls,
            "method": method_name,
            "expr": expr,
            "lineno": node.lineno,
            "col_offset": node.col_offset,
            "did_you_mean": close,
            "available_methods": public,
            "suggestion": f"'{method_name}' is not a method on {cls} ({expr}, line {node.lineno}). {hint}",
        })

    if not issues:
        return {"has_unknown": False, "issues": []}
    issues.sort(key=lambda i: (i["lineno"], i["col_offset"]))
    return {
        "has_unknown": True,
        "issues": issues,
        "suggestion": " ".join(i["suggestion"] for i in issues),
    }


def _iter_property_write_targets(
    tree: ast.AST,
) -> Iterator[Tuple[Union[ast.Assign, ast.AugAssign, ast.AnnAssign], ast.AST]]:
    """Yield every assignment target that could be a raw property write."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                yield node, target
        elif isinstance(node, ast.AugAssign):
            yield node, node.target
        elif isinstance(node, ast.AnnAssign):
            yield node, node.target


def _typed_property_write_target(
    target: ast.AST, cast_aliases: Dict[str, str]
) -> Optional[Tuple[str, str, str]]:
    """Return (interface, chain, context_expr) for a typed raw-LCM property write.

    Recognized typed roots:
      - cast aliases:        `s = ILexSense(x)` then `s.Gloss = ...`
      - inline casts:        `ILexSense(x).Gloss = ...`
      - subscripts rooted in either of the above:
                             `ILexEntry(e).SensesOS[0].Gloss = ...`
    """
    current = target
    attr_chain: List[str] = []
    while True:
        if isinstance(current, ast.Attribute):
            attr_chain.append(current.attr)
            current = current.value
            continue
        if isinstance(current, ast.Subscript):
            current = current.value
            continue
        break

    if not attr_chain:
        return None

    interface: Optional[str] = None
    if isinstance(current, ast.Name) and current.id in cast_aliases:
        interface = cast_aliases[current.id]
    elif isinstance(current, ast.Call):
        interface = _direct_cast_call_interface(current)

    if not interface:
        return None

    chain_str = '.'.join(reversed(attr_chain))
    try:
        context_expr = ast.unparse(target)
    except Exception:
        context_expr = chain_str
    return interface, chain_str, context_expr


def _find_cast_alias_property_writes(
    tree: ast.AST, cast_aliases: Dict[str, str]
) -> List[Dict[str, Any]]:
    """Find typed raw-LCM property writes invisible to line-based regexes.

    Detects:
        s_typed.MorphoSyntaxAnalysisRA.PartOfSpeechRA = pos
        IFsClosedValue(t).FeatureRA = None
        ILexEntry(e).SensesOS[0].Gloss = "x"

    Returns mutation dicts compatible with find_liblcm_mutations() output.
    """
    mutations: List[Dict[str, Any]] = []
    for node, target in _iter_property_write_targets(tree):
        if not isinstance(target, ast.Attribute):
            continue
        resolved = _typed_property_write_target(target, cast_aliases)
        if resolved is None:
            continue
        interface, chain_str, context_expr = resolved
        mutations.append({
            'method': f'{interface}.{chain_str}=',
            'line': node.lineno,
            'category': 'Update',
            'context': f'{context_expr} = ...',
        })
    return mutations


# Issue #97 Bug 2 (branch-aware cast tracking) ------------------------------
#
# `_resolve_alias_maps` above builds a single, whole-function `cast_aliases`
# dict keyed only by variable name: iterating every Assign in document order
# via `ast.walk`, the LAST assignment to a given name silently overwrites all
# earlier ones. That is correct for straight-line code but wrong across
# mutually exclusive `if`/`elif`/`else` arms that all cast the SAME variable
# name to a DIFFERENT interface -- every arm's usage gets attributed to
# whichever arm's cast happened to come last in the source, producing
# spurious "does not exist on <wrong interface>" rejections on code that was
# actually correct in its own arm.
#
# The functions below are a branch-aware REPLACEMENT lookup used only by the
# two casting-gate functions (`detect_casting_needs`,
# `detect_interface_attribute_typos`) that were shown to misfire on this
# shape. They are deliberately NOT wired into `_resolve_alias_maps` itself or
# into `certify_script_readonly` (the unprotected_writes / mutation-detection
# gate) -- that gate's blast radius is out of scope for this fix and the flat
# dict's "false positives over false negatives" posture (see
# `_resolve_alias_maps`'s own docstring) is deliberate there.
#
# Algorithm: given the AST node where a variable is USED, walk outward
# through the enclosing statement lists (function body, then the enclosing
# if-body/orelse if any, then whatever contains THAT, ...). At each level,
# scan backward through the statements that come BEFORE the current position
# in that SAME list for an assignment to the variable. Because each
# if/elif/else arm's statements live in that arm's OWN `body`/`orelse` list
# (never in a sibling arm's list), an assignment in one arm is structurally
# invisible while resolving a usage in a different arm -- it is only visible
# to later statements in the SAME arm, or via a list that CONTAINS the whole
# if/elif chain (i.e. code before the conditional altogether, which
# legitimately applies to every arm).


def _direct_cast_call_interface(rhs: ast.AST) -> Optional[str]:
    """If `rhs` is `I<Concrete>(...)`, return the interface name, else None."""
    if (
        isinstance(rhs, ast.Call)
        and isinstance(rhs.func, ast.Name)
        and len(rhs.func.id) >= 2
        and rhs.func.id[0] == "I"
        and rhs.func.id[1].isupper()
        and len(rhs.args) >= 1
    ):
        return rhs.func.id
    return None


# Compound statements safe to recurse into when scanning backward for a
# prior cast: a `try`/`with` block always attempts (or fully runs) its body
# on the taken path. Deliberately EXCLUDES `ast.If` (mutually exclusive arms
# -- the whole point of this fix) and `ast.For`/`ast.While` (the body may run
# zero times, so an assignment inside one is not guaranteed).
_CAST_SCAN_RECURSE_INTO = (ast.Try, ast.With)


def _scan_backward_for_cast(
    stmt_list: List[ast.stmt],
    upto_index: int,
    var_name: str,
    parents: Dict[ast.AST, ast.AST],
) -> Optional[str]:
    """Scan `stmt_list[:upto_index]` in reverse for the nearest assignment
    that types `var_name`. Handles a direct cast call (`v = IFoo(...)`) and
    a chained rebind (`v = other`), resolving the rebind's source
    recursively AT THE REBIND'S OWN POSITION (via `_resolve_cast_type_at`)
    so branch-awareness and further chaining both apply. A rebind to
    anything else stops the scan -- a genuine reassignment must not let a
    stale, earlier cast of the same name leak forward."""
    for stmt in reversed(stmt_list[:upto_index]):
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and stmt.targets[0].id == var_name
        ):
            direct = _direct_cast_call_interface(stmt.value)
            if direct is not None:
                return direct
            if isinstance(stmt.value, ast.Name):
                return _resolve_cast_type_at(stmt, parents, stmt.value.id)
            if (
                isinstance(stmt.value, ast.Attribute)
                and isinstance(stmt.value.value, ast.Name)
            ):
                # Issue #40: `lexdb = lp.LexDbOA` after a typed `lp` is as
                # safe as an explicit ILexDb(...) cast for downstream reads.
                parent_var = stmt.value.value.id
                parent_iface = _resolve_cast_type_at(
                    stmt.value, parents, parent_var
                )
                if parent_iface is None:
                    parent_idx = stmt_list.index(stmt)
                    parent_iface = _scan_backward_for_cast(
                        stmt_list, parent_idx, parent_var, parents
                    )
                if parent_iface:
                    inferred = _CAST_ALIAS_FROM_TYPED_PROPERTY.get(
                        (parent_iface, stmt.value.attr)
                    )
                    if inferred:
                        return inferred
            return None
        if isinstance(stmt, _CAST_SCAN_RECURSE_INTO):
            for field in ("body", "orelse", "finalbody"):
                sub = getattr(stmt, field, None)
                if isinstance(sub, list):
                    found = _scan_backward_for_cast(sub, len(sub), var_name, parents)
                    if found is not None:
                        return found
            # Issue #39/#97 P1-1 (d), QC P2-1: `ExceptHandler.body` is NOT
            # reachable via body/orelse/finalbody -- each handler's body is
            # its own statement list, one level deeper than Try's own
            # fields, so it was silently skipped even though `stmt` here IS
            # a `Try`. A cast made inside an `except:` clause, used AFTER
            # the whole try/except, was invisible to backward scanning even
            # though the try/except always finishes running one of its
            # bodies before "after" code can run at all (an uncaught
            # exception propagates instead). Safe unlike `ast.If`: each
            # handler's body is its own list, so branch-awareness still
            # applies to it.
            for handler in getattr(stmt, "handlers", None) or ():
                hbody = getattr(handler, "body", None)
                if isinstance(hbody, list):
                    found = _scan_backward_for_cast(hbody, len(hbody), var_name, parents)
                    if found is not None:
                        return found
    return None


def _find_enclosing_stmt_list(
    node: ast.AST, parents: Dict[ast.AST, ast.AST]
) -> Tuple[Optional[ast.AST], Optional[List[ast.stmt]]]:
    """Climb from `node` to the nearest ancestor that is itself a direct
    element of some ancestor's body/orelse/finalbody list. Returns
    (stmt, list) or (None, None) once we reach the tree root."""
    current = node
    while current in parents:
        parent = parents[current]
        for field in ("body", "orelse", "finalbody"):
            lst = getattr(parent, field, None)
            if isinstance(lst, list) and current in lst:
                return current, lst
        current = parent
    return None, None


def _build_parent_map(tree: ast.AST) -> Dict[ast.AST, ast.AST]:
    """Map each AST node to its immediate parent, for `_resolve_cast_type_at`."""
    parents: Dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def _resolve_cast_type_at(
    node: ast.AST, parents: Dict[ast.AST, ast.AST], var_name: str
) -> Optional[str]:
    """Issue #97 Bug 2: branch-aware replacement for a flat `cast_aliases`
    lookup. Resolves the interface `var_name` was cast to, as OBSERVED AT
    `node`'s position in the source, by walking outward through the
    enclosing statement lists rather than consulting a single whole-function
    dict. See the module comment above `_direct_cast_call_interface` for the
    full rationale."""
    current = node
    while True:
        stmt, lst = _find_enclosing_stmt_list(current, parents)
        if stmt is None:
            return None
        idx = lst.index(stmt)
        found = _scan_backward_for_cast(lst, idx, var_name, parents)
        if found is not None:
            return found
        current = parents.get(stmt)
        if current is None:
            return None


# Issue #39/#97 P1-1 + QC P2-1 -- candidate-union fallback ------------------
#
# `_resolve_cast_type_at` is deliberately branch-aware and returns `None`
# whenever it can't confidently attribute a SINGLE interface to a usage
# (e.g. mutually exclusive if/elif arms that both cast the same name, a cast
# inside a `for`/`while` body used after the loop, or a cast in `try` used
# in `except`). Cycle 4 found that when a caller's response to `None` is
# "give up entirely" (as `detect_interface_attribute_typos` did), that
# silently DROPS a genuine typo -- the property doesn't exist on ANY
# interface, but the caller never checks any interface at all. The lead's
# ruling (see specs/swahili-audit-2026-09/tasks-bugfix-campaign.md,
# "CYCLE-4 GATE FINDINGS") is a candidate-union fallback: when positional
# resolution fails but the name IS cast somewhere in the tree, collect
# EVERY interface it's ever cast to (branch-unaware, deliberately coarse)
# and flag/suppress based on membership across the whole set rather than
# picking one arbitrarily. This is the same mechanism used both by the typo
# detector (flag only if the attribute exists on NONE of the candidates)
# and by the casting gate (suppress if it exists on AT LEAST one).
#
# Built LOCALLY by each caller that needs it -- deliberately NOT merged into
# `_resolve_alias_maps`, which is shared with mutation detection and
# `detect_hvo_literal_args`. Keeping out of other gates' blast radius is the
# discipline that has held since cycle 1.
#
# Cycle 6 (QC P2-1 + the lead's refinement): the walk below is NOT whole-tree
# any more. A whole-tree walk leaks casts across `def` boundaries in BOTH
# directions -- a cast+typo in one function's body wrongly satisfies a typo
# check in an unrelated function (209 such false-positive combos among just
# 12 common interfaces), AND a cast of the same variable NAME in an unrelated
# function wrongly suppresses a genuine uncast access in another (the P1-1
# false-negative direction). QC's literal suggestion -- "scope to the nearest
# enclosing FunctionDef" -- breaks two dominant shapes if implemented that
# way: bare module-level snippets (CLAUDE.md's documented "Lightweight op
# form", no `def` anywhere) would get an EMPTY candidate map, and a
# module-level cast legitimately used inside a function would be lost. The
# correct scope is the usage's LEXICAL SCOPE CHAIN -- see
# `_lexical_scope_chain` -- which always ends at the module root, so both of
# those shapes keep full coverage while sibling/unrelated function bodies are
# excluded.
_SCOPE_DEF_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_SCOPE_BOUNDARY_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _owning_scope(node: ast.AST, parents: Dict[ast.AST, ast.AST], tree: ast.AST) -> ast.AST:
    """Nearest STRICT ancestor of `node` that is a FunctionDef /
    AsyncFunctionDef / Lambda, or `tree` (the module root) if none exists --
    e.g. a module-level bare snippet with no `def` anywhere, or `node` itself
    being a top-level statement."""
    current = parents.get(node)
    while current is not None:
        if isinstance(current, _SCOPE_DEF_TYPES):
            return current
        current = parents.get(current)
    return tree


def _lexical_scope_chain(
    node: ast.AST, parents: Dict[ast.AST, ast.AST], tree: ast.AST
) -> List[ast.AST]:
    """`[innermost_scope, ..., tree]` for `node`: its own nearest enclosing
    FunctionDef/AsyncFunctionDef/Lambda, then each further enclosing
    function outward (so a nested helper still sees its enclosing
    function's casts), then the module root `tree`. `tree` is always the
    last element, so a usage with no enclosing `def` at all -- or a usage
    inside a function that closes over a module-level cast -- still resolves
    against module scope. Sibling and unrelated function bodies never appear
    in this chain."""
    chain: List[ast.AST] = []
    scope = _owning_scope(node, parents, tree)
    while True:
        chain.append(scope)
        if scope is tree:
            break
        scope = _owning_scope(scope, parents, tree)
    return chain


def _walk_scope_body(scope: ast.AST) -> Iterator[ast.AST]:
    """Yield every node lexically owned by `scope` (its own statements,
    including inside `if`/`for`/`while`/`try` -- those don't create a new
    scope in Python), WITHOUT descending into a nested
    FunctionDef/AsyncFunctionDef/Lambda/ClassDef -- each of those is a
    separate scope, walked on its own when ITS chain is resolved. `scope`
    itself is not yielded, only its descendants."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        n = stack.pop()
        yield n
        if isinstance(n, _SCOPE_BOUNDARY_TYPES):
            continue
        stack.extend(ast.iter_child_nodes(n))


def _build_cast_candidate_set(
    node: ast.AST, parents: Dict[ast.AST, ast.AST], tree: ast.AST
) -> Dict[str, Set[str]]:
    """For every Name target directly assigned from an inline cast call
    (`v = IFoo(...)`) visible to `node`'s LEXICAL SCOPE CHAIN (see
    `_lexical_scope_chain`), collect the set of interfaces that name is
    ever cast to. Deliberately branch-UNAWARE within each scope in the
    chain (a flat scan, unlike `_resolve_cast_type_at`) -- it exists only as
    a fallback for when the branch-aware resolver can't confidently pick a
    single interface.
    """
    candidates: Dict[str, Set[str]] = {}
    for scope in _lexical_scope_chain(node, parents, tree):
        for n in _walk_scope_body(scope):
            if (
                isinstance(n, ast.Assign)
                and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name)
            ):
                direct = _direct_cast_call_interface(n.value)
                if direct is not None:
                    candidates.setdefault(n.targets[0].id, set()).add(direct)
    return candidates


# Issue #278: `if var.ClassName == "MoStemMsa":` (or `in (...)`) narrows `var`
# to the matching concrete interface inside that branch, the same way an
# explicit `var = IMoStemMsa(var)` cast satisfies the casting gate.


def _is_classname_access_on_var(expr: ast.AST, var_name: str) -> bool:
    if isinstance(expr, ast.Attribute):
        return (
            isinstance(expr.value, ast.Name)
            and expr.value.id == var_name
            and expr.attr == "ClassName"
        )
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
        if expr.func.id != "getattr" or len(expr.args) < 2:
            return False
        obj, attr = expr.args[0], expr.args[1]
        if not (isinstance(obj, ast.Name) and obj.id == var_name):
            return False
        if isinstance(attr, ast.Constant) and attr.value == "ClassName":
            return True
    return False


def _class_name_literals_from_compare(test: ast.AST, var_name: str) -> Set[str]:
    """LCM class names proven by `var.ClassName == "X"` or `in (...)`.

    Issue #308: an `and` chain proves every narrowing conjunct at once, so
    `c.ClassName == "LexEntry" and ...` narrows `c` just like the bare
    compare (intersection when several conjuncts narrow the same name).
    """
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        proven: Optional[Set[str]] = None
        for value in test.values:
            found = _class_name_literals_from_compare(value, var_name)
            if found:
                proven = found if proven is None else proven & found
        return proven or set()
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return set()
    if not _is_classname_access_on_var(test.left, var_name):
        return set()
    op = test.ops[0]
    comparator = test.comparators[0]
    if isinstance(op, ast.Eq):
        if isinstance(comparator, ast.Constant) and isinstance(comparator.value, str):
            return {comparator.value}
        return set()
    if isinstance(op, ast.In):
        names: Set[str] = set()
        if isinstance(comparator, (ast.Tuple, ast.List)):
            for elt in comparator.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    names.add(elt.value)
        return names
    return set()


def _stmt_list_contains_node(stmts: List[ast.stmt], node: ast.AST) -> bool:
    for stmt in stmts:
        for desc in ast.walk(stmt):
            if desc is node:
                return True
    return False


def _elif_if_containing(
    orelse: List[ast.stmt], node: ast.AST
) -> Optional[ast.If]:
    """Innermost ``elif`` (``If`` in ``orelse``) whose body contains ``node``."""
    for stmt in orelse:
        if not isinstance(stmt, ast.If):
            continue
        if _stmt_list_contains_node(stmt.body, node):
            return stmt
        nested = _elif_if_containing(stmt.orelse, node)
        if nested is not None:
            return nested
    return None


def _class_name_literals_from_classname_guard(
    node: ast.AST, parents: Dict[ast.AST, ast.AST], var_name: str
) -> Set[str]:
    """Innermost enclosing ``if``/``elif`` arm that narrows ``var_name``.

    Issue #308: the expression-level guards are honored too, since a weak
    model reaches for them first inside a comprehension, where an ``if``
    statement can't go:

      ``f(c) if c.ClassName == "LexEntry" else ...``   (IfExp body)
      ``[f(c) for c in xs if c.ClassName == "LexEntry"]``  (comprehension filter)
      ``c.ClassName == "LexEntry" and f(c)``           (short-circuit ``and``)
    """
    current: ast.AST = node
    while current in parents:
        parent = parents[current]
        if isinstance(parent, ast.IfExp):
            if current is parent.body:
                found = _class_name_literals_from_compare(parent.test, var_name)
                if found:
                    return found
        elif isinstance(parent, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            _results = (
                (parent.key, parent.value)
                if isinstance(parent, ast.DictComp)
                else (parent.elt,)
            )
            if any(current is r for r in _results):
                for gen in parent.generators:
                    for cond in gen.ifs:
                        found = _class_name_literals_from_compare(cond, var_name)
                        if found:
                            return found
        elif isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.And):
            for value in parent.values:
                if value is current:
                    break
                found = _class_name_literals_from_compare(value, var_name)
                if found:
                    return found
        elif isinstance(parent, ast.If):
            if _stmt_list_contains_node(parent.body, node):
                found = _class_name_literals_from_compare(parent.test, var_name)
                if found:
                    return found
            elif _stmt_list_contains_node(parent.orelse, node):
                elif_if = _elif_if_containing(parent.orelse, node)
                if elif_if is not None:
                    found = _class_name_literals_from_compare(elif_if.test, var_name)
                    if found:
                        return found
        current = parent
    return set()


def _interfaces_from_classname_guard_at_line(
    tree: ast.AST,
    parents: Dict[ast.AST, ast.AST],
    line_num: int,
    var_name: str,
    class_name_mapping: Dict[str, str],
) -> Set[str]:
    ifaces: Set[str] = set()
    for n in ast.walk(tree):
        if getattr(n, "lineno", None) != line_num:
            continue
        if not (isinstance(n, ast.Name) and n.id == var_name):
            continue
        ifaces |= _interfaces_from_classname_guard_for_node(
            n, parents, var_name, class_name_mapping
        )
    return ifaces


def _interfaces_from_classname_guard_for_node(
    node: ast.AST,
    parents: Dict[ast.AST, ast.AST],
    var_name: str,
    class_name_mapping: Dict[str, str],
) -> Set[str]:
    """Interfaces a ClassName guard proves for THIS occurrence of `var_name`.

    Issue #308: the line-keyed variant above unions every occurrence on the
    line, so on a one-line `f(c) if c.ClassName == "LexEntry" else g(c)` the
    guarded `f(c)` would also clear the unguarded `g(c)`. Rule B checks one
    argument node at a time and uses this node-precise form.
    """
    return {
        class_name_mapping[c]
        for c in _class_name_literals_from_classname_guard(node, parents, var_name)
        if c in class_name_mapping
    }


# Issue #103: hvo instability. liblcm states this outright --
# `src/SIL.LCModel/Application/Impl/DomainDataByFlid.cs:40-44`:
#   "The hvo values are true 'handles' in that they are valid for one
#    session, but may not be the same integer for another session for the
#    'same' object. Therefore, one should not use them for multi-session
#    identity. CmObject identity can only be guaranteed by using their
#    Guids (or using '==' in code)."
# Field evidence: 2440/2440 entry hvos changed across two consecutive
# read-only run_module calls (0 writes between them); 0/2440 guids
# changed. flexicon suffixes every hvo-accepting parameter name with
# `_or_hvo` (verified against the live index: entry_or_hvo, sense_or_hvo,
# agent_or_hvo, ...), so a static AST check can key off that suffix
# without needing a live LCM connection.
_HVO_PARAM_SUFFIX = "_or_hvo"


def _method_param_names(
    api_index: Optional[Any], operations_class: str, method_name: str
) -> Optional[List[str]]:
    """Ordered positional parameter names for `operations_class.method_name`.

    Returns None (not an empty list) when the method can't be found, so
    callers can distinguish "no params" from "unresolved" -- an unresolved
    method must not silently suppress the check on args it does have.
    """
    if api_index is None:
        return None
    flexicon = getattr(api_index, "flexicon", None) or {}
    entity = (flexicon.get("entities") or {}).get(operations_class, {})
    for m in entity.get("methods", []) or []:
        if m.get("name") == method_name:
            return [p.get("name", "") for p in (m.get("parameters") or [])]
    return None


def _is_int_literal(node: Optional[ast.AST]) -> TypeGuard[ast.Constant]:
    """True for a bare integer literal (excludes bool -- isinstance(True, int) is True).

    Typed as a TypeGuard so callers that branch on this get `.value` narrowed
    to `ast.Constant` without a separate isinstance check at the call site.
    """
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
    )


def detect_hvo_literal_args(
    code: str, tree: Optional[ast.AST] = None, api_index: Optional[Any] = None
) -> dict:
    """Detect an integer LITERAL reaching an `*_or_hvo` parameter (issue #103).

    Within a single run_module call, any hvo the script legitimately holds
    comes from a live object read THIS run (`entry.Hvo`) -- there is no
    reason to spell one as a bare integer literal in source. A literal
    integer reaching an `*_or_hvo` parameter (or `project.Object(<int>)`)
    can therefore only have been copied from a PRIOR call's output or typed
    by hand from the FLEx UI -- exactly the situation where the hvo may now
    resolve to a different, real object, silently, because liblcm
    renumbers hvos on every cache load (see the module comment above
    `_HVO_PARAM_SUFFIX`). A variable holding `.Hvo` is NOT flagged --
    only literal digits written directly in the call.

    Detects:
      - `<call>(..., some_or_hvo=123, ...)` -- keyword arg name ending in
        `_or_hvo` bound to an integer literal.
      - `<call>(123, ...)` where the resolved method's positional
        parameter at that index is named `*_or_hvo`. Resolution covers
        `project.<Accessor>.<Method>(...)`, `<OpsClass>(project).<Method>(...)`,
        and local aliases (`x = <OpsClass>(project)`); unresolvable
        receivers are skipped rather than guessed at (false negatives are
        safer here than false positives on plain non-hvo integer args).
      - `project.Object(123)` -- the GUID/hvo round-trip helper itself,
        called with a bare int literal instead of a GUID string.

    Args:
        code: Python source (used only if `tree` is not supplied).
        tree: Optional pre-parsed AST.
        api_index: APIIndex instance, used to resolve positional parameter
            names for non-keyword calls. Keyword-arg and `project.Object(...)`
            detection work even when this is None.

    Returns:
        dict with:
          has_hvo_literal_risk: bool
          findings: [{"line": int, "detail": str}, ...]
    """
    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return {"has_hvo_literal_risk": False, "findings": []}

    accessor_to_ops = _accessor_to_ops_map(api_index)
    assigns, calls, bindings = _collect_assign_call_nodes(tree)
    # Issue #130: `fx = FLExProject.FromOpenProject(project)` is flexicon's
    # documented portable shape, so the hvo gate has to type `fx` the same way
    # it types the injected `project` or it stops seeing hvo literals the
    # moment a module adopts that shape. Cycle 2 / Finding B: `bindings`
    # widens this to the AnnAssign/NamedExpr/For/withitem sibling forms too.
    facade_names = _resolve_facade_names(assigns + bindings, api_index)
    operations_aliases, _casts = _resolve_alias_maps(
        assigns + bindings, facade_names, accessor_to_ops
    )

    findings: List[Dict[str, Any]] = []
    seen: Set[Tuple[int, str]] = set()

    def _record(line: int, detail: str) -> None:
        key = (line, detail)
        if key not in seen:
            seen.add(key)
            findings.append({"line": line, "detail": detail})

    def _resolve_ops_class(receiver: ast.AST) -> Optional[str]:
        # <facade>.<Accessor> -- `project` or any name bound to a FLExProject
        if (
            isinstance(receiver, ast.Attribute)
            and isinstance(receiver.value, ast.Name)
            and receiver.value.id in facade_names
        ):
            return accessor_to_ops.get(receiver.attr)
        # <OpsClass>(project) inline construction
        if isinstance(receiver, ast.Call) and isinstance(receiver.func, ast.Name):
            if receiver.func.id.endswith("Operations"):
                return receiver.func.id
        # local alias: x = <OpsClass>(project)
        if isinstance(receiver, ast.Name) and receiver.id in operations_aliases:
            return operations_aliases[receiver.id]
        return None

    for node in calls:
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        method_name = func.attr

        # <facade>.Object(<int literal>) -- the round-trip helper itself.
        if (
            isinstance(func.value, ast.Name)
            and func.value.id in facade_names
            and method_name == "Object"
            and node.args
            and _is_int_literal(node.args[0])
        ):
            _record(
                node.lineno,
                f"{func.value.id}.Object({node.args[0].value}) -- hvo literal passed "
                "directly to the round-trip helper; pass the GUID string "
                "instead (project.Object(guid_str)) -- hvos are not stable "
                "across run_module calls, only GUIDs are.",
            )
            continue

        # Keyword args named *_or_hvo bound to an integer literal.
        for kw in node.keywords:
            if kw.arg and kw.arg.endswith(_HVO_PARAM_SUFFIX) and _is_int_literal(kw.value):
                _record(
                    node.lineno,
                    f"{method_name}({kw.arg}={kw.value.value}) -- integer "
                    "literal passed to an *_or_hvo parameter; hvos are "
                    "session-scoped and unstable across run_module calls. "
                    "Carry the GUID and re-resolve with project.Object(guid_str).",
                )

        # Positional args -- only when the receiver's Operations class and
        # the method's parameter names are both resolvable.
        if node.args:
            ops_class = _resolve_ops_class(func.value)
            if ops_class:
                param_names = _method_param_names(api_index, ops_class, method_name)
                if param_names:
                    for i, arg in enumerate(node.args):
                        if i >= len(param_names):
                            break
                        if param_names[i].endswith(_HVO_PARAM_SUFFIX) and _is_int_literal(arg):
                            _record(
                                node.lineno,
                                f"{ops_class}.{method_name}(...) positional arg "
                                f"{i} ('{param_names[i]}') received integer "
                                f"literal {arg.value}; hvos are session-scoped "
                                "and unstable across run_module calls. Carry "
                                "the GUID and re-resolve with "
                                "project.Object(guid_str).",
                            )

    return {"has_hvo_literal_risk": bool(findings), "findings": findings}


def _is_zero_int_literal(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
        and node.value == 0
    )


def detect_raw_addcustomfield_risk(
    code: str, tree: Optional[ast.AST] = None
) -> dict:
    """Detect raw ``AddCustomField`` schema bypass (issue #70).

    Flexicon exposes custom-field creation via ``project.CustomFields.CreateField``,
    which enforces transaction safety. Raw ``IFwMetaDataCacheManaged.AddCustomField``
    bypasses that guard: fields can exist only in memory, corrupting the project
    on the next FLEx UI open (see shared-mode live-session evidence). The
    multilingual overload with ``fieldWs=0`` (WsSelector 0) followed by
    ``IUndoStackManager.Save()`` has hung ``run_module`` until the 150s timeout
    in production logs (issue #70).

    ``project.CustomFields`` uses ``CreateField``, not ``AddCustomField``, so
    supported wrapper usage is never flagged.

    Returns:
        dict with:
          has_raw_addcustomfield_risk: bool
          findings: [{"line": int, "detail": str, "field_ws_zero": bool}, ...]
          has_undo_stack_save: bool -- script also calls ``.Save()`` somewhere
    """
    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return {
                "has_raw_addcustomfield_risk": False,
                "findings": [],
                "has_undo_stack_save": False,
            }

    findings: List[Dict[str, Any]] = []
    has_undo_stack_save = False

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "Save":
                has_undo_stack_save = True
            if node.func.attr != "AddCustomField":
                continue

            field_ws_zero = False
            for kw in node.keywords:
                if kw.arg in ("fieldWs", "field_ws", "WsSelector") and _is_zero_int_literal(
                    kw.value
                ):
                    field_ws_zero = True
            if len(node.args) >= 6 and _is_zero_int_literal(node.args[5]):
                field_ws_zero = True

            receiver = ast.unparse(node.func.value) if hasattr(ast, "unparse") else "..."
            detail = (
                f"{receiver}.AddCustomField(...) -- raw LCM schema mutation bypasses "
                "flexicon's CustomFields.CreateField guard. Create fields in the "
                "FLEx UI (Tools > Configure > Custom Fields) or use "
                "project.CustomFields.CreateField when the runner allows schema work."
            )
            if field_ws_zero and has_undo_stack_save:
                detail += (
                    " This script also calls .Save() after a multilingual AddCustomField "
                    "with fieldWs/WsSelector=0 -- that pattern hung run_module for 150s+ "
                    "(issue #70)."
                )
            elif field_ws_zero:
                detail += (
                    " fieldWs/WsSelector=0 on AddCustomField is the multilingual overload "
                    "from issue #70; do not follow it with IUndoStackManager.Save()."
                )

            findings.append(
                {
                    "line": node.lineno,
                    "detail": detail,
                    "field_ws_zero": field_ws_zero,
                }
            )

    return {
        "has_raw_addcustomfield_risk": bool(findings),
        "findings": findings,
        "has_undo_stack_save": has_undo_stack_save,
    }


def _extract_interface_names(entries: List[str]) -> set:
    """Pull bare interface names out of `acceptable_interfaces` strings.

    Entries may be bare names ('ILexEntry') or descriptive strings
    ('ILexSense (raw LCM)'). Take the leading non-space, non-paren token
    of each. Necessary because LCM's I-prefixed naming convention has
    492 substring-collision pairs (e.g. 'ICmAgent' is a substring of
    'ICmAgentEvaluation'); a substring match would let a cast to the
    base interface incorrectly satisfy a property defined only on the
    derived interface.
    """
    out: set = set()
    for entry in entries or ():
        if not entry or not str(entry).strip():
            continue
        head = entry.split()[0].split("(")[0].strip()
        if head:
            out.add(head)
    return out


def _alias_satisfies(
    line_num: int,
    prop_name: str,
    acceptable_interfaces: List[str],
    alias_attr_accesses: Dict[int, List[Tuple[str, str]]],
) -> bool:
    """True if a cast-alias-rooted attribute access on `line_num` matches
    `prop_name` AND the alias's interface is among `acceptable_interfaces`.

    `prop_name` is matched as a prefix because KNOWN_CASTING_PATTERNS tags
    (e.g. 'LexemeForm') are family names for the real attribute name
    (e.g. 'LexemeFormOA'); this preserves the prefix semantics of the
    existing pattern `r"\\.LexemeForm"`.

    `acceptable_interfaces` may be bare names ('ILexEntry') or descriptive
    strings ('ILexSense (raw LCM)'). Both shapes are handled by
    `_extract_interface_names`; matching is then exact to avoid the
    substring-collision risk inherent in LCM's I-prefixed naming.
    """
    if not acceptable_interfaces:
        return False
    line_accesses = alias_attr_accesses.get(line_num)
    if not line_accesses:
        return False
    valid_interfaces = _extract_interface_names(acceptable_interfaces)
    if not valid_interfaces:
        return False
    for attr, interface in line_accesses:
        if not (attr == prop_name or attr.startswith(prop_name)):
            continue
        if interface in valid_interfaces:
            return True
    return False


_LOCAL_CONTAINER_FACTORY_NAMES = frozenset(
    {"list", "set", "dict", "tuple", "frozenset"}
)
_LOCAL_CONTAINER_DOT_FACTORY_NAMES = frozenset(
    {
        "HashSet",
        "List",
        "Dictionary",
        "SortedSet",
        "SortedDictionary",
        "Queue",
        "Stack",
    }
)
_COLLECTION_MUTATION_METHODS = frozenset(
    {"Add", "Remove", "Clear", "MoveTo", "Insert"}
)


def _is_local_container_constructor(value: ast.AST) -> bool:
    """True when ``value`` constructs a plain/local container, not an LCM collection."""
    if isinstance(value, (ast.List, ast.Set, ast.Dict, ast.Tuple)):
        return True
    if isinstance(value, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        return True
    if not isinstance(value, ast.Call):
        return False
    func = value.func
    if isinstance(func, ast.Name) and func.id in _LOCAL_CONTAINER_FACTORY_NAMES:
        return True
    if isinstance(func, ast.Attribute) and func.attr in _LOCAL_CONTAINER_DOT_FACTORY_NAMES:
        return True
    if isinstance(func, ast.Subscript):
        inner = func.value
        if isinstance(inner, ast.Name) and inner.id in _LOCAL_CONTAINER_DOT_FACTORY_NAMES:
            return True
        if isinstance(inner, ast.Attribute) and inner.attr in _LOCAL_CONTAINER_DOT_FACTORY_NAMES:
            return True
    return False


def _collect_local_container_names(tree: ast.AST) -> Set[str]:
    """Names bound ONLY to locally constructed containers (issues #126, #350).

    A name qualifies when every place it is stored -- anywhere in the tree --
    binds a local container constructor (or another qualifying name). Any
    other store disqualifies it, in particular:

      - a ``for`` / comprehension target: the loop variable is an ELEMENT of
        the iterable, not the iterable, so ``for coll in [e.SensesOS]:``
        binds ``coll`` to a real LCM collection even though the iterable is a
        list literal (issue #350);
      - a tuple-unpacking target, ``with ... as``, a non-container right-hand
        side, or a reassignment anywhere else in the script;
      - a binding that is not an ``ast.Name`` store at all: a function or
        lambda parameter (``def helper(senses, s): senses.Add(s)`` called
        with ``e.SensesOS``), an import alias, an ``except ... as`` name, a
        ``match`` capture, or a ``def`` / ``class`` name.

    This is flow-insensitive on purpose: one non-local binding anywhere keeps
    ``.Add`` on that name gated (the fail-closed direction), where "last
    binding wins" let ``x = e.SensesOS; x.Add(s); x = []`` certify read-only.
    """
    safe_values: Dict[int, ast.AST] = {}
    store_nodes: Dict[str, List[ast.Name]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            for target, rhs in _iter_assign_pairs(node):
                if isinstance(target, ast.Name):
                    safe_values[id(target)] = rhs
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            safe_values[id(node.target)] = node.value
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            store_nodes.setdefault(node.id, []).append(node)
    other_bindings = _non_name_store_bindings(tree)

    local: Set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, stores in store_nodes.items():
            if name in local or name in other_bindings:
                continue
            if all(
                id(store) in safe_values
                and _is_local_container_value(safe_values[id(store)], local)
                for store in stores
            ):
                local.add(name)
                changed = True
    return local


def _non_name_store_bindings(tree: ast.AST) -> Set[str]:
    """Names bound by anything other than an ``ast.Name`` store (issue #350).

    Parameters, import aliases, ``except ... as``, ``match`` captures and
    ``def`` / ``class`` names can each hold a real LCM collection, so any of
    them disqualifies a name from `_collect_local_container_names`.
    """
    names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.alias):
            names.add(node.asname or node.name.split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
    return names


def _is_local_container_value(rhs: ast.AST, local: Set[str]) -> bool:
    if _is_local_container_constructor(rhs):
        return True
    return isinstance(rhs, ast.Name) and rhs.id in local


def _local_collection_mutation_sites(code: str, tree: ast.AST) -> Set[Tuple[int, int]]:
    """``(line, column)`` of each collection-mutation call on a local container.

    Keyed by the call node rather than by line (issue #350): the column is the
    character offset just past the method name, which is where a matching
    ``.Add(`` pattern hit's ``start() + 1 + len(method)`` lands, so
    ``tmp.Add(x); entry.SensesOS.Add(s)`` suppresses only the first call.
    """
    local = _collect_local_container_names(tree)
    if not local:
        return set()
    lines = code.split("\n")
    sites: Set[Tuple[int, int]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if func.attr not in _COLLECTION_MUTATION_METHODS:
            continue
        recv = func.value
        if not (isinstance(recv, ast.Name) and recv.id in local):
            continue
        line_no = func.end_lineno or node.lineno
        end_col = func.end_col_offset
        if end_col is None or line_no - 1 >= len(lines):
            continue
        # ast columns are UTF-8 byte offsets; regex matches are str offsets.
        line_bytes = lines[line_no - 1].encode("utf-8")
        char_col = len(line_bytes[:end_col].decode("utf-8", errors="ignore"))
        sites.add((line_no, char_col))
    return sites


def find_liblcm_mutations(
    code: str, facade_names: Optional[Set[str]] = None
) -> List[Dict[str, Any]]:
    """Find raw LibLCM calls that mutate state.

    Detects patterns like:
    - _cache.CreateObject(...)
    - _cache.DeleteObject(...)
    - _cache.BeginNonUndoableTask()
    - obj.Add(...), obj.Remove(...), obj.Clear(...)
    - obj.MoveTo(...), obj.Insert(...)
    - project.<X>.Create/Delete/Set*(...) -- and, per `facade_names`, the same
      shapes on any variable bound to a FLExProject (issue #130)

    Args:
        code: Python source to scan.
        facade_names: names holding a FLExProject facade, from
            `_resolve_facade_names`. `project` is always covered; passing the
            rest is what keeps `fx.LexEntry.SetLexemeForm(...)` gated when the
            API index is unavailable and the index lookup sees nothing.

    Returns list of mutations with their line numbers for protection context checking.
    """
    mutations = []

    skip_collection_sites: Set[Tuple[int, int]] = set()
    try:
        skip_collection_sites = _local_collection_mutation_sites(code, ast.parse(code))
    except SyntaxError:
        pass

    patterns = list(_LIBLCM_MUTABLE_PATTERNS)
    for name in sorted(facade_names or ()):
        if name not in _FACADE_INJECTED_NAMES:
            patterns.extend(_facade_accessor_mutable_patterns(name))

    masked_code = _code_for_pattern_scan(code)
    original_lines = code.split("\n")
    for line_num, line in enumerate(masked_code.split("\n"), 1):
        line_content = line

        for pattern, method_name, category in patterns:
            if method_name in _COLLECTION_MUTATION_METHODS and skip_collection_sites:
                # Node-keyed (issue #350): report the line when ANY hit on it
                # is not a local-container call.
                hit = any(
                    (line_num, m.start() + 1 + len(method_name)) not in skip_collection_sites
                    for m in re.finditer(pattern, line_content)
                )
            else:
                hit = re.search(pattern, line_content) is not None
            if hit:
                raw_context = (
                    original_lines[line_num - 1]
                    if line_num - 1 < len(original_lines)
                    else line_content
                )
                mutations.append({
                    'method': method_name,
                    'line': line_num,
                    'category': category,
                    'context': raw_context.strip()[:60]  # First 60 chars for display
                })

    return mutations


def _is_project_receiver(node: ast.AST) -> bool:
    """True if `node` is the `project` object itself: bare `project` or
    `self.project`.

    Issue #121 sibling bug: the write-gate detectors below (`_is_modify_enabled`,
    `_is_write_enabled_check`) used to accept ANY receiver with an attribute
    named `modifyEnabled`/`writeEnabled` (e.g. `cfg.writeEnabled`), which let an
    unrelated local object's attribute certify a real mutation as protected.
    Both now route their receiver check through this helper so only the actual
    project object's flag counts as a guard.
    """
    if isinstance(node, ast.Name) and node.id == "project":
        return True
    if (
        isinstance(node, ast.Attribute)
        and node.attr == "project"
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    ):
        return True
    return False


def _is_write_flag(node: ast.AST) -> bool:
    """Bare ``modifyAllowed`` or the project's own ``writeEnabled`` flag."""
    if isinstance(node, ast.Name):
        return node.id == 'modifyAllowed'
    if isinstance(node, ast.Attribute):
        return node.attr == 'writeEnabled' and _is_project_receiver(node.value)
    return False


def _write_flag_compare_polarity(node: ast.Compare) -> Optional[bool]:
    """Polarity of a ``<flag> ==/is/!=/is not <True|False>`` comparison.

    Returns True when the comparison holding means writes are enabled
    (``modifyAllowed == True``, ``modifyAllowed != False``), False when it
    means they are disabled (``modifyAllowed is False``), and None for
    anything else -- chained comparisons, ordering operators, or a non-literal
    other side (``modifyAllowed == other``), none of which is a guard.
    """
    if len(node.ops) != 1 or len(node.comparators) != 1:
        return None
    left, right = node.left, node.comparators[0]
    if _is_write_flag(left) and isinstance(right, ast.Constant):
        const = right.value
    elif _is_write_flag(right) and isinstance(left, ast.Constant):
        const = left.value
    else:
        return None
    if not isinstance(const, (bool, int)) or const not in (0, 1):
        return None
    op = node.ops[0]
    if isinstance(op, (ast.Eq, ast.Is)):
        return bool(const)
    if isinstance(op, (ast.NotEq, ast.IsNot)):
        return not const
    return None


def find_protected_ranges(code: str, tree: ast.AST | None = None) -> List[tuple]:
    """Find line ranges protected by modifyAllowed or modifyEnabled/writeEnabled guards.

    Detects:
    - if modifyAllowed: blocks (FLExTools standard parameter)
    - Early-return guard: ``if not modifyAllowed: ...; return`` then code below
      in the same block (issue #139)
    - with project.modifyEnabled: blocks
    - with self.project.modifyEnabled: blocks
    - if project.writeEnabled: blocks
    - if self.project.writeEnabled: blocks
    - if project.writeEnabled == True: blocks

    Args:
        code: Python source code string
        tree: Optional pre-parsed AST (if provided, code is not re-parsed)

    Returns list of (start_line, end_line) tuples for protected ranges.
    """
    protected = []

    try:
        # Use pre-parsed tree if provided, otherwise parse
        if tree is None:
            tree = ast.parse(code)
    except SyntaxError:
        return protected  # Can't parse, assume no protection

    class ProtectionFinder(ast.NodeVisitor):
        def visit_Module(self, node):
            self._register_early_return_guard_tails(node.body)
            self.generic_visit(node)

        def visit_FunctionDef(self, node):
            self._register_early_return_guard_tails(node.body)
            self.generic_visit(node)

        def visit_With(self, node):
            """Find 'with project.modifyEnabled:' blocks."""
            for item in node.items:
                ctx_expr = item.context_expr
                # Match: project.modifyEnabled or self.project.modifyEnabled
                if self._is_modify_enabled(ctx_expr):
                    start_line = node.lineno
                    end_line = node.end_lineno or start_line + 1000
                    protected.append((start_line, end_line))
                    break

            self.generic_visit(node)

        def _register_early_return_guard_tails(self, body: list) -> None:
            """Mark statements after an early-return modify guard as protected."""
            for idx, stmt in enumerate(body):
                if not isinstance(stmt, ast.If):
                    continue
                if not self._is_early_return_modify_guard(stmt):
                    continue
                tail = body[idx + 1:]
                if not tail:
                    continue
                start_line = tail[0].lineno
                end_line = tail[-1].end_lineno or start_line
                protected.append((start_line, end_line))

        def _is_early_return_modify_guard(self, if_node: ast.If) -> bool:
            if not self._is_write_disabled_check(if_node.test):
                return False
            return any(isinstance(s, ast.Return) for s in if_node.body)

        def visit_If(self, node):
            """Find 'if modifyAllowed:' or 'if project.writeEnabled:' blocks."""
            if self._is_write_enabled_check(node.test):
                start_line = node.lineno
                if any(isinstance(n, ast.Call) for n in ast.walk(node.test)):
                    # Issue #352: a compound test can itself call a mutator
                    # before (or regardless of) the guard operand
                    # (`if x.Add(s) and modifyAllowed:`,
                    # `if not (x.Add(s) or not modifyAllowed):`), so the
                    # range starts after the test's last line. Ranges are
                    # line-keyed, so a body on that same line
                    # (`if x.Add(s) and modifyAllowed: y.Add(t)`) is left
                    # unprotected -- the fail-closed direction.
                    start_line = (node.test.end_lineno or node.lineno) + 1
                # end_lineno includes the if line, body starts after
                if node.body:
                    end_line = node.body[-1].end_lineno or start_line + 1000
                else:
                    end_line = node.end_lineno or start_line + 1

                protected.append((start_line, end_line))

            self.generic_visit(node)

        def _is_modify_enabled(self, node):
            """Check if expression is 'project.modifyEnabled' or 'self.project.modifyEnabled'.

            Issue #121 sibling: the receiver must actually be the project --
            an unrelated object with a same-named attribute (e.g.
            `cfg.modifyEnabled`) must NOT count as a guard. See
            `_is_project_receiver`.
            """
            if isinstance(node, ast.Attribute):
                if node.attr == 'modifyEnabled' and _is_project_receiver(node.value):
                    return True
            return False

        def _is_write_enabled_check(self, node):
            """True when ``node`` being truthy implies writes are enabled.

            Issue #121 sibling: `project.writeEnabled` / `self.project.writeEnabled`
            require the attribute's receiver to actually be the project (see
            `_is_project_receiver`) -- an unrelated object's `.writeEnabled`
            attribute (e.g. `cfg.writeEnabled`) must not be accepted as a guard.
            The bare-name `modifyAllowed` form (FLExTools' standard parameter)
            is unaffected -- it has no receiver to check.

            Issue #352: `modifyAllowed and <cond>` implies the flag, so an
            `and` guards when ANY operand does; an `or` only when EVERY
            operand does. Comparisons count only against a literal True/False
            in the enabling direction -- `modifyAllowed == False` used to be
            accepted here because ANY Compare mentioning the flag passed.
            """
            if _is_write_flag(node):
                return True
            if isinstance(node, ast.BoolOp):
                if isinstance(node.op, ast.And):
                    return any(self._is_write_enabled_check(v) for v in node.values)
                return all(self._is_write_enabled_check(v) for v in node.values)
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                return self._is_write_disabled_check(node.operand)
            if isinstance(node, ast.Compare):
                return _write_flag_compare_polarity(node) is True
            return False

        def _is_write_disabled_check(self, node):
            """True when ``node`` being truthy implies writes are DISABLED.

            The early-return idiom (#139): ``if not modifyAllowed: return``,
            ``== False`` forms, and (#352) ``not modifyAllowed or <cond>`` --
            an `or` is disabling when ANY operand is, an `and` only when
            EVERY operand is.
            """
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                return self._is_write_enabled_check(node.operand)
            if isinstance(node, ast.BoolOp):
                if isinstance(node.op, ast.Or):
                    return any(self._is_write_disabled_check(v) for v in node.values)
                return all(self._is_write_disabled_check(v) for v in node.values)
            if isinstance(node, ast.Compare):
                return _write_flag_compare_polarity(node) is False
            return False

    finder = ProtectionFinder()
    finder.visit(tree)
    return protected


def extend_protected_ranges_for_guarded_helper_calls(
    tree: ast.AST | None,
    protected_ranges: List[tuple],
) -> List[tuple]:
    """Extend guard protection into helpers only called from guarded sites (#97).

    FLExTools scripts often factor mutations into a module-level helper invoked
    from ``if modifyAllowed:`` inside ``Main``. ``find_protected_ranges`` only
    marks the guard block itself, so mutations on lines inside the helper were
    misclassified as unprotected even though every call site was guarded.

    Conservative rules:
    - The helper must have at least one call site (uncalled helpers stay unprotected).
    - Every call site must fall inside the current protected ranges.
    - Fixed-point iteration covers helper chains (``a`` -> ``b`` -> mutation).
    """
    if tree is None:
        return protected_ranges

    func_defs: Dict[str, ast.FunctionDef] = {}
    call_sites: Dict[str, List[int]] = {}

    class _HelperCallVisitor(ast.NodeVisitor):
        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            func_defs[node.name] = node
            self.generic_visit(node)

        def visit_Call(self, node: ast.Call) -> None:
            if isinstance(node.func, ast.Name):
                call_sites.setdefault(node.func.id, []).append(node.lineno)
            self.generic_visit(node)

    _HelperCallVisitor().visit(tree)

    ranges = list(protected_ranges)
    changed = True
    while changed:
        changed = False
        for name, fdef in func_defs.items():
            sites = call_sites.get(name)
            if not sites:
                continue
            if not all(_is_line_protected(ln, ranges) for ln in sites):
                continue
            start_line = fdef.lineno
            end_line = fdef.end_lineno or start_line
            if _is_line_protected(start_line, ranges) and _is_line_protected(end_line, ranges):
                continue
            ranges.append((start_line, end_line))
            changed = True
    return ranges


def certify_script_readonly(code: str, api_index, tree: ast.AST | None = None) -> dict:
    """Certify whether a script makes any Flexicon mutating calls using API index.

    Uses the is_mutating flag from the API index to identify write operations with
    high confidence. Falls back to regex-based detection for code not in the index
    (raw LCM, custom logic, etc.).

    Also detects raw LibLCM mutations and checks if they're protected by
    modifyEnabled or writeEnabled guards.

    Args:
        code: Python code to analyze
        api_index: Loaded API index with is_mutating field per method
        tree: Optional pre-parsed AST (if provided, code is not re-parsed)

    Returns:
        {
          "is_certified_readonly": bool,           # True = no unprotected mutations
          "unprotected_mutations": [               # Authoritative gate list (#493)
              {"label": str, "line": int, "method": str, "sources": [str]}
          ],
          "confidence": str,                       # "high" | "medium" | "low"
          "mutating_calls": [                      # Detected Flexicon mutations (UNPROTECTED)
              {"class": str, "method": str, "is_mutating": bool, "source": str}
          ],
          "protected_calls": [                     # Detected Flexicon mutations (GUARDED)
              {"class": str, "method": str, "is_mutating": bool, "source": str}
          ],
          "unprotected_liblcm_calls": [            # Raw LCM calls without guard
              {"method": str, "line": int, "context": str}
          ],
          "protected_liblcm_calls": [              # Raw LCM calls with guard
              {"method": str, "line": int, "context": str}
          ],
          "unknown_calls": [...],                  # Calls not found in index
          "raw_lcm_patterns": [...],               # Regex-detected raw LCM writes
        }
    """
    # Normalize code by removing leading indentation (important for test strings)
    code = textwrap.dedent(code)

    mutating_calls = []
    protected_calls = []
    unknown_calls = []
    raw_lcm_patterns = []
    unprotected_liblcm_calls = []
    protected_liblcm_calls = []
    confidence_sources = {"index": 0, "regex": 0, "unknown": 0}

    # Ensure tree is available for AST-based detection (#8 alias/cast tracking).
    # If parsing fails we silently skip AST-based detection -- the regex pass
    # below still runs.
    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            tree = None

    # Get protected ranges once for both Flexicon and LibLCM checks
    protected_ranges = find_protected_ranges(code, tree)
    protected_ranges = extend_protected_ranges_for_guarded_helper_calls(
        tree, protected_ranges
    )

    # Step 1: Extract Flexicon Operations method calls with line numbers
    # Use pre-compiled pattern: ClassName(project).MethodName( or ClassName.MethodName( (static)
    operations_calls_with_lines = []
    code_for_scan = _code_for_pattern_scan(code)

    for match in _PATTERN_OPERATIONS_CALL.finditer(code_for_scan):
        class_name, method_name = match.groups()
        # Calculate line number from character position
        line_num = code_for_scan[:match.start()].count('\n') + 1
        operations_calls_with_lines.append((class_name, method_name, line_num))

    # Step 1b: AST-based receiver resolution (#8, #130). Catches:
    #     posOps = POSOperations(project)
    #     posOps.Create(...)              # <- invisible to the regex above
    #     fx = FLExProject.FromOpenProject(project)
    #     fx.LexEntry.SetLexemeForm(...)  # <- invisible to Step 1c's regex,
    #                                     #    which only matches `project.`
    # Generic to any *Operations class so flexicon churn doesn't break it, and
    # generic over the receiver NAME so flexicon's documented attached-facade
    # idiom is typed as well as the injected `project` (issue #130).
    # One ast.walk pass feeds the alias maps, the facade-name set, and the
    # property-writes helper at Step 4b, instead of separate walks.
    accessor_to_ops = _accessor_to_ops_map(api_index)
    operations_aliases: Dict[str, str] = {}
    cast_aliases: Dict[str, str] = {}
    facade_names: Set[str] = set(_FACADE_INJECTED_NAMES)
    ast_assigns: List[ast.Assign] = []
    ast_calls: List[ast.Call] = []
    ast_bindings: List[_BindingNode] = []
    if tree is not None:
        ast_assigns, ast_calls, ast_bindings = _collect_assign_call_nodes(tree)
        # Cycle 2 / Finding B: `ast_assigns + ast_bindings` widens facade/alias
        # resolution to AnnAssign/NamedExpr/For/withitem binding forms. Step 4b's
        # raw-property-write scan reuses the alias map built from the same union,
        # but walks the whole tree itself because inline-cast writes are not
        # represented by an assignment alias at all.
        facade_names = _resolve_facade_names(ast_assigns + ast_bindings, api_index)
        operations_aliases, cast_aliases = _resolve_alias_maps(
            ast_assigns + ast_bindings, facade_names, accessor_to_ops
        )
        existing = {(c, m, ln) for c, m, ln in operations_calls_with_lines}
        for triple in _find_receiver_resolved_operations_calls(
            ast_calls, accessor_to_ops, operations_aliases, facade_names
        ):
            if triple not in existing:
                operations_calls_with_lines.append(triple)
                existing.add(triple)

    # Step 1c: Generic project.<Accessor>.<Method>(...) calls (issue #93
    # findings (a)/(d), sharpened by the CreateField escalation). Step 1's
    # regex above only matches a literal `*Operations` classname receiver
    # (`SenseOperations(project).Method(` / `SenseOperations.Method(`); it
    # never matches the documented, RECOMMENDED FLExProject facade idiom
    # (`project.Senses.SetGloss(...)`, `project.CustomFields.CreateField
    # (...)`), so those calls were previously invisible to the index lookup
    # entirely -- classification depended solely on the much narrower,
    # guard-blind line patterns in detect_cud_operations()/
    # _LIBLCM_MUTABLE_PATTERNS, which only recognise a fixed, hand-maintained
    # verb list and miss e.g. arbitrary Create*-suffixed schema methods.
    # Resolve <Accessor> to its Operations class via the index's access_path
    # metadata (issue #100 facade scan) so these calls get the SAME
    # authoritative is_mutating lookup as literal Operations calls.
    if api_index and api_index.flexicon:
        entities = api_index.flexicon.get("entities", {})
        accessor_to_class: Dict[str, str] = {}
        for _cls_name, _ent in entities.items():
            _access_path = _ent.get("access_path")
            if _access_path and _access_path.startswith("project."):
                accessor_to_class.setdefault(_access_path[len("project."):], _cls_name)
        if accessor_to_class:
            existing = {(c, m, ln) for c, m, ln in operations_calls_with_lines}
            for match in _PATTERN_PROJECT_ACCESSOR_CALL.finditer(code_for_scan):
                accessor_name, method_name = match.groups()
                resolved_class = accessor_to_class.get(accessor_name)
                if not resolved_class:
                    continue
                line_num = code_for_scan[:match.start()].count('\n') + 1
                triple = (resolved_class, method_name, line_num)
                if triple not in existing:
                    operations_calls_with_lines.append(triple)
                    existing.add(triple)
    else:
        entities = {}

    # Step 2: Look up each call in the API index and check if protected
    # Issue #306: calls the unknown_method gate reports (and so rejects
    # before they can run) are the only "method not in index" calls Step 2
    # stops counting as mutations.
    _unknown_method_gate_calls: Set[Tuple[str, str, int]] = set()
    if tree is not None and api_index and api_index.flexicon:
        _unknown_method_gate_calls = {
            (i["class"], i["method"], i["lineno"])
            for i in detect_unknown_operations_methods(tree, api_index)["issues"]
        }
    if api_index and api_index.flexicon:
        for class_name, method_name, line_num in operations_calls_with_lines:
            # Check if this call is protected by a guard
            is_protected = _is_line_protected(line_num, protected_ranges)

            if class_name in entities:
                class_entity = entities[class_name]
                # Issue #306: include inherited methods (MoveUp, Sort, ... live
                # on BaseOperations), so an inherited call is classified by
                # its real is_mutating flag instead of "method not in index".
                _members = _ops_class_member_records(api_index, class_name)
                if _members is not None:
                    methods = list(_members[0].values())
                else:
                    methods = class_entity.get("methods", [])

                # Search for method in class
                method_found = False
                for method in methods:
                    if method.get("name") == method_name:
                        method_found = True
                        is_mutating = method.get("is_mutating", False)

                        # Only add as unprotected mutation if it's actually mutating and not protected
                        if is_mutating and not is_protected:
                            mutating_calls.append({
                                "class": class_name,
                                "method": method_name,
                                "is_mutating": True,
                                "source": "index",
                                "line": line_num,
                                "protected": False
                            })
                            confidence_sources["index"] += 1
                        elif is_mutating and is_protected:
                            # Protected mutation (guarded by modifyAllowed/
                            # writeEnabled). Not an unprotected_writes gate
                            # violation, but it IS a real mutation that runs
                            # whenever the guard is True -- track it
                            # separately (not mixed into mutating_calls, so
                            # is_certified_readonly / unprotected-writes
                            # semantics are unchanged) so build_writeability_
                            # payload() can still enumerate it. Issue #93
                            # findings (a)/(d): a guarded write was correctly
                            # flagged as mutating by is_mutating_script but
                            # invisible to mutations_detected, producing a
                            # self-contradictory "would mutate the database
                            # (0 mutation(s) detected)" refusal.
                            protected_calls.append({
                                "class": class_name,
                                "method": method_name,
                                "is_mutating": True,
                                "source": "index",
                                "line": line_num,
                                "protected": True
                            })
                        else:
                            # Read-only call - still track it
                            mutating_calls.append({
                                "class": class_name,
                                "method": method_name,
                                "is_mutating": False,
                                "source": "index",
                                "line": line_num,
                                "protected": True
                            })
                        break

                if not method_found:
                    # Class found but method not in index.
                    # Issue #32: Get*/Find*/Is*/Has*/Count*/Contains* prefixes are
                    # unambiguously read-only -- don't false-positive them as mutating.
                    if method_name.startswith(_UNINDEXED_READONLY_PREFIXES):
                        mutating_calls.append({
                            "class": class_name,
                            "method": method_name,
                            "is_mutating": False,
                            "source": "prefix_heuristic",
                            "line": line_num,
                            "protected": True
                        })
                    elif not is_protected:
                        # Issue #306: a method the indexed class does not have
                        # is a wrong NAME, not a write. Classifying it mutating
                        # (the pre-#306 fail-closed branch, which only #32's
                        # read-prefix list escaped) answered
                        # a TryWord call on `project.Parser` with unprotected_writes,
                        # and the model kept guarding a call that cannot work.
                        # run_module rejects it as `unknown_method`
                        # (detect_unknown_operations_methods) before it can
                        # run, so this stays fail-closed; here it is only
                        # recorded as unknown. Any call that gate does NOT
                        # report (undecidable ancestry, an alias bound to
                        # more than one thing, ...) keeps the old fail-closed
                        # mutating classification -- keyed on the gate's own
                        # findings so the two can never disagree.
                        unknown_calls.append({
                            "class": class_name,
                            "method": method_name,
                            "reason": "method not in index",
                            "line": line_num
                        })
                        if (class_name, method_name, line_num) not in _unknown_method_gate_calls:
                            mutating_calls.append({
                                "class": class_name,
                                "method": method_name,
                                "is_mutating": True,
                                "source": "unknown",
                                "line": line_num,
                                "protected": False
                            })
                        confidence_sources["unknown"] += 1
            else:
                # Class not in index - fall through to regex
                pass

    # Step 2b: fail closed on an UNRESOLVABLE receiver that reaches a method
    # name the index declares mutating (issue #130 suggestion 3). Steps 1-2
    # can only classify a call whose receiver they could type; anything else
    # used to fall through to "no mutation found" -- silently read-only. That
    # is what let `fx.LexEntry.SetLexemeForm(...)` pass all 11 write gates
    # before Step 1b learned the facade shape, and the same hole would reopen
    # on the next receiver shape nobody anticipated. Reporting these as
    # suspected mutations keeps an incomplete index a REPORTING problem rather
    # than a safety one; they are protection-checked like any other mutation,
    # so a properly guarded script still passes the unprotected_writes gate.
    #
    # Cycle 2 / Finding A: this used to suppress on a LINE-KEYED set
    # (`(method, lineno)` pairs drawn from Steps 1/1c's regex matches, which
    # scan un-stripped `code` text and so can be seeded by a comment or string
    # literal), and it self-added its own key -- so two distinct unresolved
    # calls of the same method on one line collapsed into a single finding,
    # and ANY same-name/same-line regex hit (real or decoy) silently
    # suppressed a real unresolved-receiver mutation. Inverted: decide per
    # `ast.Call` NODE via the same resolver Step 1b already uses, so a call
    # is only ever skipped here because IT ITSELF was authoritatively
    # classified -- never because of what shares its line.
    if ast_calls and api_index and api_index.flexicon:
        _indexed_mutating = _indexed_mutating_method_names(api_index)
        _known_ops_classes = _indexed_operations_class_names(api_index)
        for _node in ast_calls:
            if not isinstance(_node.func, ast.Attribute):
                continue
            _method_name = _node.func.attr
            if _method_name not in _indexed_mutating:
                continue
            _recv = _node.func.value
            _cls = _resolve_receiver_ops_class(
                _recv, accessor_to_ops, operations_aliases, facade_names
            )
            if (
                _cls is None
                and isinstance(_recv, ast.Name)
                and _recv.id in _known_ops_classes
            ):
                # Step 1's static `LexSenseOperations.Method(...)` form:
                # `_resolve_receiver_ops_class` does not cover a bare
                # class-name receiver, only facade accessors / inline
                # construction / aliases. Tightened per the QC addendum: the
                # class name must be a KNOWN INDEXED Operations class, not
                # merely name-shaped -- see `_indexed_operations_class_names`.
                _cls = _recv.id
            if _cls is not None:
                continue  # Step 2 already classified this node authoritatively
            _receiver_src = _describe_receiver(_recv)
            if _is_line_protected(_node.lineno, protected_ranges):
                protected_calls.append({
                    "class": _receiver_src,
                    "method": _method_name,
                    "is_mutating": True,
                    "source": "unresolved_receiver",
                    "line": _node.lineno,
                    "col": _node.col_offset,
                    "protected": True,
                })
            else:
                unknown_calls.append({
                    "class": _receiver_src,
                    "method": _method_name,
                    "reason": (
                        "receiver could not be typed; method name is mutating "
                        "elsewhere in the index"
                    ),
                    "line": _node.lineno,
                    "col": _node.col_offset,
                })
                mutating_calls.append({
                    "class": _receiver_src,
                    "method": _method_name,
                    "is_mutating": True,
                    "source": "unresolved_receiver",
                    "line": _node.lineno,
                    "col": _node.col_offset,
                    "protected": False,
                })
                confidence_sources["unknown"] += 1

    # Step 3: Regex-based detection for patterns not in index.
    # detect_cud_operations() is line-blind, so we keep its output only as a
    # diagnostic signal (surfaced in the return dict for inspection) but do
    # NOT use it to gate execution -- otherwise a guarded `project.X.Create(...)`
    # would still be blocked because `.Create(` matches globally. The line-aware
    # patterns in _LIBLCM_MUTABLE_PATTERNS handle the gating with protection
    # awareness; this regex pass only contributes to the confidence rating.
    cud_info = detect_cud_operations(code)
    if cud_info["is_cud"]:
        raw_lcm_patterns.extend(cud_info["operations"])
        confidence_sources["regex"] += 1

    # Step 4: Detect raw LibLCM mutations and check if they're protected
    liblcm_mutations = find_liblcm_mutations(code, facade_names)

    # Step 4b: AST-based typed raw-property writes (#8, #104). Catches:
    #     s_typed = ILexSense(sense)
    #     s_typed.MorphoSyntaxAnalysisRA.PartOfSpeechRA = pos    # <- invisible to regex
    #     IFsClosedValue(t).FeatureRA = None                     # <- inline cast
    # Reuses cast_aliases built once at Step 1b; the helper walks the whole tree
    # so inline-cast / subscript-rooted writes are seen too.
    if tree is not None:
        liblcm_mutations.extend(
            _find_cast_alias_property_writes(tree, cast_aliases)
        )

    # protected_ranges already calculated above in Step 2

    for mutation in liblcm_mutations:
        line_num = mutation['line']
        is_protected = _is_line_protected(line_num, protected_ranges)

        if is_protected:
            protected_liblcm_calls.append({
                'method': mutation['method'],
                'line': line_num,
                'category': mutation['category'],
                'context': mutation['context']
            })
        else:
            unprotected_liblcm_calls.append({
                'method': mutation['method'],
                'line': line_num,
                'category': mutation['category'],
                'context': mutation['context'],
                'is_mutating': True
            })

    # Step 6: Determine confidence level
    total_calls = len(mutating_calls) + len(unknown_calls) + len(unprotected_liblcm_calls)
    if total_calls == 0 and not raw_lcm_patterns:
        confidence = "high"
    elif confidence_sources["unknown"] == 0 and confidence_sources["regex"] == 0 and not unprotected_liblcm_calls:
        confidence = "high"
    elif confidence_sources["unknown"] == 0 and not unprotected_liblcm_calls:
        confidence = "medium"
    else:
        confidence = "low"

    # Step 7: Build certification result.
    # Script is read-only certified if:
    # 1. No Flexicon mutating calls (index lookup, line-aware, protection-checked)
    # 2. No unprotected raw LCM / project-accessor mutations (line-aware, protection-checked)
    # raw_lcm_patterns is intentionally NOT a gate -- it is line-blind and would
    # block guarded code like `if modifyAllowed: project.LexEntry.Create(...)`,
    # producing the contradictory "Found 0 unprotected mutation(s)" + hard-block
    # output users were hitting. The line-aware patterns above cover the same
    # cases with correct protection awareness.
    unprotected_mutations = merge_unprotected_mutations(
        mutating_calls,
        unprotected_liblcm_calls,
    )
    is_certified_readonly = len(unprotected_mutations) == 0

    return {
        "is_certified_readonly": is_certified_readonly,
        "unprotected_mutations": unprotected_mutations,
        "confidence": confidence,
        "mutating_calls": [m for m in mutating_calls if m.get("is_mutating")],
        "readonly_calls": [m for m in mutating_calls if not m.get("is_mutating")],
        # Guarded (modifyAllowed/writeEnabled-protected) Flexicon Operations
        # mutating calls -- excluded from is_certified_readonly/mutating_calls
        # (they don't violate the unprotected_writes gate) but still real
        # mutations that build_writeability_payload() enumerates. See #93
        # findings (a)/(d).
        "protected_calls": protected_calls,
        "unprotected_liblcm_calls": unprotected_liblcm_calls,
        "protected_liblcm_calls": protected_liblcm_calls,
        "unknown_calls": unknown_calls,
        "raw_lcm_patterns": raw_lcm_patterns,
    }


def get_unprotected_write_guidance(
    cert: dict,
    code: Optional[str] = None,
    code_tree: Optional[ast.AST] = None,
) -> dict:
    """Generate detailed guidance for fixing unprotected mutations.

    Issue #303: the guidance states that ``modifyAllowed`` is predefined in
    bare snippets and shows a bare-snippet fix (``bare_snippet_fix``), so a
    model does not wrap the code in ``def Main`` just to get the name. When
    ``code`` defines Main without the FlexTools scaffold,
    ``main_wrapper_note`` says it runs as a snippet anyway, so the model does
    not bounce between adding and removing Main.

    Args:
        cert: Result from certify_script_readonly() with unprotected mutations
        code: Optional source, used only for the Main-wrapper note.
        code_tree: Optional pre-parsed AST for ``code``.

    Returns:
        Guidance dict with examples and step-by-step instructions
    """
    if cert.get("is_certified_readonly"):
        return {
            "error_code": "unprotected_writes",
            "mutations_found": [],
            "message": "",
        }

    mutations_found = unprotected_mutation_labels(cert)
    if not mutations_found:
            _logger.warning(
                "Read-only certification not certified but unprotected_mutations "
                "is empty; emitting validator_internal_inconsistency"
            )
            return {
                "error": "validator_internal_inconsistency",
                "error_code": "validator_internal_inconsistency",
                "message": (
                    "The write validator refused this script as a precaution but "
                    "could not list a specific unprotected mutation. This is an "
                    "internal validator bug — please report it on "
                    "MattGyverLee/FlexToolsMCP with your script and this message. "
                    "Do not use skip_module_check to work around it."
                ),
                "mutations_found": [],
                "diagnostics": {
                    "mutating_calls": cert.get("mutating_calls"),
                    "unprotected_liblcm_calls": cert.get("unprotected_liblcm_calls"),
                    "raw_lcm_patterns": cert.get("raw_lcm_patterns"),
                },
            }

    next_steps = [
        "1. Wrap every mutation in `if modifyAllowed:` where it is -- "
        "modifyAllowed is predefined in bare snippets, so no def Main is "
        "needed (see bare_snippet_fix)",
        "2. Move read-only logic before the if block",
        "3. Add an else block to preview what would be changed",
        "4. Re-run with the updated code",
        "Optional: fetch a template above to see the pattern inside a full module file",
    ]
    guidance = {
        "error": "unprotected_mutations_detected",
        "error_code": "unprotected_writes",
        "message": f"Found {len(mutations_found)} unprotected mutation(s). Code cannot run until protected.",
        "mutations_found": mutations_found,
        "why": (
            "All write operations must be guarded with 'if modifyAllowed:' to "
            "prevent accidental data loss. modifyAllowed is predefined in bare "
            "snippets (it mirrors write_enabled): you do NOT need a "
            "def Main(...) wrapper to use it."
        ),
        "fix_pattern": {
            "before": "project.LexEntry.SetLexemeForm(entry, 'new_form')",
            "after": "if modifyAllowed:\n    project.LexEntry.SetLexemeForm(entry, 'new_form')\n    report.Info('Updated entry')\nelse:\n    report.Info('(Would update entry to: new_form)')"
        },
        "bare_snippet_fix": (
            "# Bare snippet -- no def Main needed, modifyAllowed is predefined:\n"
            "for entry in project.LexEntry.GetAll():\n"
            "    if modifyAllowed:\n"
            "        project.LexEntry.SetLexemeForm(entry, 'new_form')\n"
            "        report.Info('Updated entry')\n"
            "    else:\n"
            "        report.Info('(Would update entry to: new_form)')"
        ),
        "templates_to_review": [
            "flextools_get_module_template(flavor='flexicon') (recommended - best documented)",
            "flextools_get_module_template(flavor='flexlibs_stable') (for FieldWorks < 9.0)",
            "flextools_get_module_template(flavor='liblcm') (for advanced use cases)"
        ],
        "next_steps": next_steps,
    }
    if code is not None:
        structure = detect_partial_module_structure(code, code_tree)
        if structure.get("is_main_wrapped_snippet"):
            note = (
                "Your code defines Main(...) without the docs/FlexToolsModule "
                "scaffold. That is fine: it runs as a snippet and Main "
                "receives modifyAllowed. Keep the def Main wrapper (or drop "
                "it) -- only the `if modifyAllowed:` guard is missing."
            )
            guidance["main_wrapper_note"] = note
            next_steps.insert(0, "Note: " + note)
    return guidance


def build_partial_module_rejection(
    partial_check: dict,
    cert: Optional[dict] = None,
    code: Optional[str] = None,
    code_tree: Optional[ast.AST] = None,
) -> dict:
    """Build the partial_module_structure rejection (issue #303).

    Shared by handle_run_module's live gate and validate_only's Gate 3 so the
    two cannot drift. ``partial_check`` is a half-module result from
    detect_partial_module_structure (``is_partial_module`` True). ``cert`` is
    certify_script_readonly()'s result for the same code: when it reports
    unprotected mutations the rejection names BOTH requirements (scaffold
    AND ``if modifyAllowed:``) so a model fixing one does not bounce off the
    other.

    ``skip_module_check=True`` is the FIRST next step: it is the one-move way
    out when the code only needs to run here -- unless (issue #334) ``code``
    is given and ``build_bare_snippet_fix`` can rewrite it mechanically and
    it has no unguarded writes. Then step 1 is "resubmit ``auto_fixed_code``"
    (zero edits), naming the exact ``def Main`` line removed. Models looped
    on this rejection resubmitting unchanged code; a ready-to-run version is
    the cheapest way out.

    Returns:
        dict with message, next_steps, also_unprotected_writes (bool),
        mutations_found (list; empty when writes are guarded or absent), and
        auto_fix (build_bare_snippet_fix's result, or None without ``code``).
    """
    mutations_found: List[str] = []
    also_unprotected = bool(cert) and not cert.get("is_certified_readonly", True)
    if also_unprotected:
        mutations_found = get_unprotected_write_guidance(cert).get("mutations_found", [])

    message = partial_check.get("suggestion", "")
    auto_fix = build_bare_snippet_fix(code, code_tree) if code is not None else None
    lead: List[str] = []
    if auto_fix and auto_fix["available"] and not also_unprotected:
        removed = "; ".join(
            f"{'lines' if '-' in r['lines'] else 'line'} {r['lines']} `{r['text']}`"
            for r in auto_fix["removed_scaffold"]
        )
        lead.append(
            "Cheapest: resubmit auto_fixed_code exactly as given -- it is your "
            f"code as a bare snippet: line {auto_fix['main_line']} "
            f"`{auto_fix['main_line_text']}` deleted and the body dedented"
            + (f", plus {removed} deleted" if removed else "")
            + " (project/report/modifyAllowed are predefined)"
        )
        message += (
            " Cheapest fix: resubmit auto_fixed_code (the same code as a bare "
            f"snippet, `{auto_fix['main_line_text']}` removed and the body "
            "dedented)."
        )
    steps = lead + [
        "To just run it here: pass skip_module_check=True (runs the code as-is)",
        "To keep it as a module file: paste suggested_scaffold into your code "
        "(flextools_get_module_template(flavor='flexicon') has the full canonical form)",
    ]
    next_steps = [f"{i}. {step}" for i, step in enumerate(steps, 1)]
    if also_unprotected:
        message += (
            f" ALSO: {len(mutations_found)} unprotected mutation(s) must be "
            "wrapped in `if modifyAllowed:` -- that is required either way, "
            "with or without the scaffold or skip_module_check."
        )
        next_steps.append(
            f"{len(next_steps) + 1}. Wrap every mutation in `if modifyAllowed:` (required in both "
            "cases; mutations_found lists them)"
        )
        next_steps.append(f"{len(next_steps) + 1}. Re-run flextools_run_module() with both fixes")
    else:
        next_steps.append(f"{len(next_steps) + 1}. Re-run flextools_run_module()")
    next_steps.append(
        "Alternative: remove the partial scaffold piece; `def Main` with no "
        "scaffold at all runs as a snippet"
    )
    return {
        "message": message,
        "next_steps": next_steps,
        "also_unprotected_writes": also_unprotected,
        "mutations_found": mutations_found,
        "auto_fix": auto_fix,
    }


def compute_is_mutating_script(
    cert: dict,
    cud_info: dict,
    exclusive_matches: Optional[Sequence[Any]] = None,
) -> bool:
    """Single source of truth for "does this script mutate the database".

    True whenever ANY of the following is non-empty/true:
      - cert['mutating_calls']            unprotected Flexicon wrapper calls
      - cert['protected_calls']           GUARDED Flexicon wrapper calls
      - cert['unprotected_liblcm_calls']  unprotected raw LibLCM / project.<X> calls
      - cert['protected_liblcm_calls']    GUARDED raw LibLCM / project.<X> calls
      - cud_info['is_cud']                line-blind regex fallback signal
      - exclusive_matches                 writing-system / custom-field schema
                                          writes found by exclusive_access (issue
                                          #507: certifier misses many raw shapes)

    Both build_writeability_payload() (the #49/#55 preview builder) and
    handle_run_module()'s Rung-3 `needs_lock` gate MUST call this same
    function -- never re-derive the boolean locally -- so the two can never
    drift apart again.

    This closes the issue #93 CreateField escalation: a *guarded* call
    (`if modifyAllowed: project.CustomFields.CreateField(...)`) is
    `is_mutating: true` per the API index, but is correctly excluded from
    `is_certified_readonly`'s unprotected-only check (it's not an
    unprotected_writes gate violation) and was ALSO invisible to
    `cud_info['is_cud']`, whose line-blind regexes only recognise a fixed,
    hand-maintained verb list. The previous formula --
    `(not cert['is_certified_readonly']) or cud_info['is_cud']` -- was blind
    to protected mutations entirely, so a write_enabled run of that exact
    script needed NO lock and NO confirmation: a live schema mutation could
    execute with confirmed=False. Gating on protected_calls/
    protected_liblcm_calls too (i.e. on ANY known mutation, protected or
    not) means a write_enabled run of a genuinely mutating script -- guarded
    or not -- always needs the lock and confirmation; only the SEPARATE
    unprotected_writes gate (gate 4) cares whether it was guarded.
    """
    return bool(
        cert.get("mutating_calls")
        or cert.get("protected_calls")
        or cert.get("unprotected_liblcm_calls")
        or cert.get("protected_liblcm_calls")
        or cud_info.get("is_cud")
        or exclusive_matches
    )


def build_mutations_detected_list(cert: dict) -> List[Dict[str, Any]]:
    """Enumerate mutating calls from certification, including guarded ones.

    Shared by ``build_writeability_payload`` (``mutations_detected`` on
    validate_only / confirmation paths) and ``build_write_certification_payload``
    (``mutating_calls_detected`` on successful runs). Issue #105: the two
    surfaces must stay aligned so a run that actually mutates never reports
    an empty itemisation while ``performs_writes`` / ``is_mutating_script``
    is true.
    """
    mutations_detected: List[Dict[str, Any]] = []

    for m in cert.get("mutating_calls", []) or []:
        if not m.get("is_mutating"):
            continue
        call_name = ".".join(part for part in (m.get("class"), m.get("method")) if part)
        mutations_detected.append({
            "line": m.get("line"),
            "call": call_name or m.get("method"),
            "kind": "wrapper",
            "protected": False,
        })

    for m in cert.get("protected_calls", []) or []:
        call_name = ".".join(part for part in (m.get("class"), m.get("method")) if part)
        mutations_detected.append({
            "line": m.get("line"),
            "call": call_name or m.get("method"),
            "kind": "wrapper",
            "protected": True,
        })

    for c in cert.get("unprotected_liblcm_calls", []) or []:
        mutations_detected.append({
            "line": c.get("line"),
            "call": c.get("method"),
            "kind": "raw_lcm",
            "protected": False,
        })

    for c in cert.get("protected_liblcm_calls", []) or []:
        mutations_detected.append({
            "line": c.get("line"),
            "call": c.get("method"),
            "kind": "raw_lcm",
            "protected": True,
        })

    # De-dup: Step 1c (index-based project.<Accessor>.<Method> resolution)
    # and the line-blind project.*.Create/Delete/Set/Update patterns in
    # _LIBLCM_MUTABLE_PATTERNS can both fire for the SAME call (e.g.
    # `project.CustomFields.CreateField(...)` is now caught both as a
    # "wrapper" hit via the index and as a "raw_lcm" hit via the generic
    # project.*.Create regex). Prefer the index-confirmed "wrapper" entry --
    # it names the exact class/method -- and drop the redundant same-line
    # "raw_lcm" duplicate rather than showing the user two rows for one
    # mutation.
    _wrapper_lines = {
        m["line"] for m in mutations_detected
        if m["kind"] == "wrapper" and m.get("line") is not None
    }
    mutations_detected = [
        m for m in mutations_detected
        if not (m["kind"] == "raw_lcm" and m.get("line") in _wrapper_lines)
    ]

    mutations_detected.sort(key=lambda m: (m.get("line") is None, m.get("line") or 0))
    return mutations_detected


def _append_exclusive_mutations_detected(
    mutations_detected: List[Dict[str, Any]],
    exclusive_matches: Sequence[Any],
    code: str,
    tree: ast.AST | None,
) -> None:
    """Add exclusive-access hits missing from the certifier (issue #507)."""
    if not exclusive_matches:
        return
    wrapper_lines = {
        m["line"]
        for m in mutations_detected
        if m.get("kind") == "wrapper" and m.get("line") is not None
    }
    protected_ranges = find_protected_ranges(code, tree) if tree is not None else []
    for match in exclusive_matches:
        line = getattr(match, "line", None)
        call = getattr(match, "call", "")
        source = getattr(match, "source", "raw")
        if source == "wrapper" and line in wrapper_lines:
            continue
        if any(m.get("line") == line and m.get("call") == call for m in mutations_detected):
            continue
        protected = bool(line is not None and _is_line_protected(line, protected_ranges))
        mutations_detected.append({
            "line": line,
            "call": call,
            "kind": "wrapper" if source == "wrapper" else "raw_lcm",
            "protected": protected,
        })
    mutations_detected.sort(key=lambda m: (m.get("line") is None, m.get("line") or 0))


def build_writeability_payload(
    code: str,
    api_index,
    tree: ast.AST | None = None,
    *,
    cud_info: Optional[dict] = None,
    cert: Optional[dict] = None,
) -> dict:
    """Build the shared `writeability` payload (issues #49 and #55, Rung 3).

    Merges detect_cud_operations() and certify_script_readonly() findings into
    a single ``mutations_detected`` list with a ``kind`` discriminator
    ("wrapper" for Flexicon Operations-class calls, "raw_lcm" for unprotected
    raw LibLCM writes). This closes #44's self-contradictory count (a raw
    write surfacing in unprotected_liblcm_calls but NOT the flexicon-index
    "mutating" total) by making both counters visible in one structure.

    Each entry also carries a ``protected`` bool. GUARDED mutations (inside
    `if modifyAllowed:` / `writeEnabled` checks -- cert's `protected_calls` /
    `protected_liblcm_calls`) are included here too, marked `protected: True`.
    They correctly do NOT fail the separate unprotected_writes gate, but they
    are still real mutations that execute whenever the guard evaluates True
    (i.e. in the normal write_enabled=True run), so the Rung-3 confirmation
    preview must show them. Omitting them was issue #93 findings (a)/(d): a
    live run of a properly-guarded `if modifyAllowed: project.Senses.SetGloss
    (...)` was flagged mutating via `cud_info["is_cud"]` (line-blind, guard-
    unaware) while `mutations_detected` stayed empty (guarded hits were only
    ever recorded in the protected_* lists, which this builder used to
    ignore) -- producing the self-contradictory "This run would mutate the
    database (0 mutation(s) detected)" refusal text.

    This is the SHARED builder: both the #49 validate_only response and the
    #55 Rung 3 confirmation_required rejection call this same function so the
    two payloads can never drift apart.

    Args:
        code: Python source being analyzed.
        api_index: Loaded APIIndex (or None).
        tree: Optional pre-parsed AST (avoids re-parsing when caller has one).
        cud_info: Optional pre-computed detect_cud_operations() result (reuse
            to avoid re-running the regex pass when the caller already has it).
        cert: Optional pre-computed certify_script_readonly() result (reuse
            for the same reason).

    Returns:
        {
          "is_mutating_script": bool,
          "mutations_detected": [
              {"line": int|None, "call": str, "kind": "wrapper"|"raw_lcm",
               "protected": bool},
              ...
          ],
          "would_require": {"write_enabled": bool, "project_lock": bool},
        }
    """
    if cud_info is None:
        cud_info = detect_cud_operations(code)
    if cert is None:
        cert = certify_script_readonly(code, api_index, tree)

    try:
        from . import exclusive_access as _exclusive_access
    except (ImportError, ValueError) as _exclusive_first_exc:
        try:
            import exclusive_access as _exclusive_access  # type: ignore
        except (ImportError, ValueError) as _exclusive_second_exc:
            raise _exclusive_second_exc from _exclusive_first_exc

    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            tree = None
    exclusive_matches: Sequence[Any] = ()
    if tree is not None:
        exclusive_matches = _exclusive_access.detect_exclusive_only_operations(
            code, tree, cert,
        )

    mutations_detected = build_mutations_detected_list(cert)
    _append_exclusive_mutations_detected(mutations_detected, exclusive_matches, code, tree)

    is_mutating_script = compute_is_mutating_script(cert, cud_info, exclusive_matches)

    return {
        "is_mutating_script": is_mutating_script,
        "mutations_detected": mutations_detected,
        "would_require": {
            "write_enabled": True,
            "project_lock": True,
        } if is_mutating_script else {
            "write_enabled": False,
            "project_lock": False,
        },
    }


def build_write_certification_payload(
    cert: dict,
    cud_info: dict,
    exclusive_matches: Optional[Sequence[Any]] = None,
    *,
    code: str = "",
    tree: ast.AST | None = None,
) -> dict:
    """Build the ``write_certification`` block on successful run_module responses.

    ``is_certified_readonly`` answers the unprotected-writes gate only (guarded
    mutations are excluded). ``mutating_calls_detected`` lists every mutation
    the certifier found (``protected: true`` when guarded), matching
    ``build_writeability_payload()``'s ``mutations_detected`` shape (issue
    #105 residual; ``protected_*`` lists retained for issue #131).
    """
    mutating_calls_detected = build_mutations_detected_list(cert)
    if exclusive_matches:
        _append_exclusive_mutations_detected(
            mutating_calls_detected, exclusive_matches, code, tree,
        )
    return {
        "is_certified_readonly": cert["is_certified_readonly"],
        "confidence": cert["confidence"],
        "mutating_calls_detected": mutating_calls_detected,
        "protected_calls": list(cert.get("protected_calls") or []),
        "protected_liblcm_calls": list(cert.get("protected_liblcm_calls") or []),
        "performs_writes": compute_is_mutating_script(cert, cud_info, exclusive_matches),
    }


# Issue #21 follow-up: receiver-name -> preferred interface tie-break.
# When `defined_on` lists more than one candidate interface, an alphabetical
# pick (the old behavior) produces confidently-wrong rewrites for the most
# ambiguous properties (Form -> ILexEtymology instead of IMoForm, Gloss ->
# ILexEtymology instead of ILexSense, Name -> ICmAgent instead of
# ICmPossibility). The Dennis cascade-failure pattern (memory/
# dennis_cascade_failure.md) shows that a confidently-wrong rewrite is
# worse than no rewrite -- the LLM follows it to a dead end and abandons
# the wrapper layer entirely.
#
# Linguist-convention variable names are a reliable signal: scripts almost
# always call a sense `sense`, an entry `entry`, a POS object `pos`, etc.
# Keep this map small and obvious -- ambiguous variable names (e.g. `obj`,
# `x`) deliberately fall through to None (manual resolve_property).
_RECEIVER_NAME_TO_INTERFACE = {
    "sense": "ILexSense",
    "entry": "ILexEntry",
    "pos": "ICmPossibility",
    "pos_obj": "ICmPossibility",
    "domain": "ICmPossibility",
    "bundle": "IWfiMorphBundle",
    "morph": "IMoForm",
    "seg": "ISegment",
    # Issue #30: common _obj suffix variants used in user scripts
    "sense_obj": "ILexSense",
    "entry_obj": "ILexEntry",
    "seg_obj": "ISegment",
    "para_obj": "IStTxtPara",
    "text_obj": "IStText",
    "wf_obj": "IWfiWordform",
    "wa_obj": "IWfiAnalysis",
    "morph_obj": "IMoForm",
    "bundle_obj": "IWfiMorphBundle",
    # Issue #101: morphology list receivers are NOT ICmPossibility.
    "slot": "IMoInflAffixSlot",
    "affix_slot": "IMoInflAffixSlot",
    "infl_slot": "IMoInflAffixSlot",
    "slot_obj": "IMoInflAffixSlot",
    "template": "IMoInflAffixTemplate",
    "tmpl": "IMoInflAffixTemplate",
    "templ": "IMoInflAffixTemplate",
    "affix_template": "IMoInflAffixTemplate",
    "template_obj": "IMoInflAffixTemplate",
    "infl_class": "IMoInflClass",
    "inflection_class": "IMoInflClass",
    "infl_cls": "IMoInflClass",
    "inflClass": "IMoInflClass",
    "infl_class_obj": "IMoInflClass",
}

# Suffixes that signal a typed receiver -- strip and retry the base name.
_TYPED_RECEIVER_SUFFIXES = ("_obj", "_typed", "_cast")

# Issue #40: members that live on ICmObject itself -- accessing them never
# requires a cast to a concrete interface, so the polymorphic-casting heuristic
# must never flag them. These were a recurring false-positive source in user
# session logs (e.g. `obj.Hvo`, `obj.Guid`) that forced needless rewrites.
_CASTING_ALWAYS_SAFE_MEMBERS = frozenset({"Guid", "Hvo", "ClassID", "ClassName"})

# Issue #40 (domain ruling): IMultiString/IMultiUnicode VALUE accessors.
# The Best*Alternative family (BestAnalysisAlternative, BestVernacularAlternative,
# BestAnalysisVernacularAlternative, BestVernacularAnalysisAlternative, and any
# future sibling LibLCM adds) are all returned by multistring value properties --
# the receiver is already a typed IMultiString/IMultiUnicode value, not an
# ICmObject, so no cast is possible or needed. Likewise, chaining .Text off
# these is a plain string accessor. The heuristic must never flag these; they
# were driving constant false-positive rewrites in multilingual-field access
# patterns. Enumerated names are kept (not just the pattern check below) for
# fast membership tests and clear intent at the call sites.
_CASTING_MULTISTRING_VALUE_MEMBERS = frozenset({
    "BestAnalysisAlternative",
    "BestVernacularAlternative",
    "BestAnalysisVernacularAlternative",
    "BestVernacularAnalysisAlternative",
    "Text",  # chained off the above; also safe on its own (str attribute)
})


def _is_multistring_value_member(name: str) -> bool:
    """True for any member of the Best*Alternative multistring-value family.

    Pattern-based fallback alongside the enumerated ``_CASTING_MULTISTRING_
    VALUE_MEMBERS`` set so a LibLCM sibling we haven't enumerated by name
    (any ``Best<...>Alternative`` accessor) still gets the same safe
    treatment, rather than re-introducing the #40 false-positive class one
    name at a time.
    """
    if name in _CASTING_MULTISTRING_VALUE_MEMBERS:
        return True
    return name.startswith("Best") and name.endswith("Alternative")

# Issue #40 (domain ruling): conditional members -- safe ONLY when the
# receiver's static declared type (cast_alias) proves it, otherwise keep
# the flag. Maps member name -> set of interface names that declare it safely.
# If the receiver has no cast_alias, the member is still flagged (no inference).
_CASTING_CONDITIONAL_SAFE = {
    "LexemeFormOA": {"ILexEntry"},
    "AnalysesRS": {"ISegment"},
    "Wordform": {"IWfiAnalysis", "IWfiGloss", "IAnalysisOccurrence"},
    "Form": {"IMoForm", "IMoStemAllomorph", "IMoAffixAllomorph",
             "IMoAffixProcess", "IMoStemName"},
    "FreeTranslation": {"ISegment"},
}

# Issue #40: when a variable is assigned from a typed parent property whose
# LCM return type is unambiguous, treat the target as that interface for
# cast-alias purposes (same effect as an explicit ILexDb(...) cast).
# Deliberately curated -- not a general return-type inference engine.
_CAST_ALIAS_FROM_TYPED_PROPERTY: Dict[Tuple[str, str], str] = {
    ("ILangProject", "LexDbOA"): "ILexDb",
}


def _clean_interface_head(entry: str) -> Optional[str]:
    """Normalize one `defined_on`/`available_on` entry to its bare LCM
    interface name, or None if the entry isn't an I-prefixed interface.

    Splits on whitespace and "(" to drop descriptive suffixes like
    "ILexSense (raw LCM)", then keeps the head only if it follows the
    LibLCM "I..." naming convention. Shared by `_pick_cast_interface` and
    `_casting_candidates_for_fix` (Swahili audit CP-D P2, cycle 9): they
    used to hand-roll identical head-split logic independently, which a
    stale comment claimed was "reuse" -- it wasn't. Both call this now so
    there is exactly one normalizer to keep correct."""
    if not entry or not entry.strip():
        return None
    head = entry.split()[0].split("(")[0].strip()
    return head if head.startswith("I") else None


# Issue #316: a cast hint is only valid when the picked owner interface is
# related to the receiver's known interface -- otherwise following the hint
# raises at runtime (a pythonnet interface cast is a real CLR QueryInterface;
# e.g. IMoMorphData(stem).ProdRestrictOA for an IMoStemMsa receiver, a
# regression of #97's "wrong cast interface suggested"). The casting index's
# `interface_ancestors` map (built by build_casting_index.py from the LibLCM
# interface graph) supplies the transitive ancestry. The relation is
# deliberately permissive: the cast is kept when the owner IS the receiver,
# is a base of it (the downcast case), is a subtype of it (an upcast always
# succeeds), or is a sibling (shares a non-trivial ancestor, e.g.
# IMoDerivStepMsa / IMoStemMsa under IMoMorphSynAnalysis). The universal LCM
# roots ICmObject / ICmObjectOrId do NOT count as meaningful siblinghood:
# nearly every model interface shares them, so counting them would make
# everything "related" and the check vacuous. Unknown receivers (not in the
# map) fail OPEN -- a hint is never suppressed on absence of information.
_CAST_UNRELATED_UNIVERSAL_ROOTS = frozenset({"ICmObject", "ICmObjectOrId"})


def _interface_ancestors(
    casting_index: Optional[Dict], interface_name: str
) -> Set[str]:
    """Transitive ancestors of `interface_name` per the casting index."""
    if not casting_index or not interface_name:
        return set()
    ancestors_map = casting_index.get("interface_ancestors") or {}
    return set(ancestors_map.get(interface_name) or ())


def _cast_owner_related_to_receiver(
    owner_iface: str,
    receiver_ifaces: Optional[Iterable[str]],
    casting_index: Optional[Dict] = None,
) -> bool:
    """True when casting a receiver to `owner_iface` is plausibly valid (#316).

    `receiver_ifaces` are the receiver's known interfaces -- the runtime
    error's type name, or the preflight dataflow's proven interface set.
    Suppression requires a KNOWN, unrelated receiver: an empty set, or names
    absent from the index, returns True so hints keep flowing where we have
    no evidence they are wrong. With several known receivers (a dataflow
    candidate-union), the cast is kept when it is related to ANY of them;
    it is suppressed only when it is wrong for every plausible receiver type.
    """
    if not owner_iface:
        return True
    ancestors_map = (casting_index or {}).get("interface_ancestors") or {}
    known = [
        r
        for r in (receiver_ifaces or ())
        if isinstance(r, str) and r in ancestors_map
    ]
    if not known:
        return True
    owner_anc = _interface_ancestors(casting_index, owner_iface)
    for receiver in known:
        if receiver == owner_iface:
            return True
        recv_anc = _interface_ancestors(casting_index, receiver)
        if receiver in owner_anc or owner_iface in recv_anc:
            return True
        if (recv_anc & owner_anc) - _CAST_UNRELATED_UNIVERSAL_ROOTS:
            return True
    return False


def _pick_cast_interface(
    property_name: str,
    available_on: List[str],
    casting_index: Optional[Dict] = None,
    receiver_name: Optional[str] = None,
    polymorphic_receiver: bool = False,
    receiver_interfaces: Optional[Iterable[str]] = None,
) -> Optional[str]:
    """Pick the most-specific interface to cast to for `property_name`.

    Strategy:
      1. Prefer entries in `available_on` that start with 'I' (LCM convention).
      2. If exactly one survives, use it.
      3. Otherwise consult casting_index's `defined_on`; if exactly one
         I-prefixed entry, use it.
      4. If multiple candidates remain AND we have a `receiver_name` matching
         a known linguist-convention variable, prefer the matching interface
         when it's in the candidate set -- UNLESS `polymorphic_receiver` is
         True (issue #121 remediation, defect 4): once the loop-target
         dataflow in `detect_casting_needs` has CONFIRMED (not guessed) that
         the receiver is heterogeneous, a variable-SPELLING-based guess must
         not override that proof. Renaming a proven-polymorphic loop var
         from `sense` to `comp` must never change the answer -- if it does,
         the "answer" was never real. So this tie-break is skipped entirely
         when `polymorphic_receiver` is True.
      5. Otherwise return None. The Dennis cascade-failure pattern shows a
         confidently-wrong rewrite (alphabetical tie-break) is worse than
         no rewrite -- downstream this routes to the existing fallback hint
         ("call flextools_resolve_property to resolve manually").
      6. Drop entries with parenthetical qualifiers like "ILexSense (raw LCM)"
         -- those are descriptive, not importable.
      7. Issue #316: when `receiver_interfaces` names the receiver's KNOWN
         interface(s) (runtime error type name, or preflight-proven dataflow
         set), suppress the pick when the owner interface is unrelated to
         every one of them -- not a base/sibling of the receiver, so the
         cast would throw at runtime (e.g. IMoMorphData for an IMoStemMsa
         receiver asking for ProdRestrictOA). Returns None, routing to the
         same fallback hint as the ambiguous case. Unknown receivers never
         trigger suppression.

    Issue #121 remediation (defect 3): an earlier version of this function
    had a step 7 here that preferred LCM's "IXOrY"-named interfaces
    (ISenseOrEntry, ...) for a confirmed-polymorphic receiver, reasoning
    that such interfaces are implemented by every branch of the
    heterogeneous collection. That premise was FALSE and falsifiable
    against the LibLCM index itself: across all entities, exactly ONE lists
    `ISenseOrEntry` in `interfaces` -- the dedicated wrapper struct
    `SenseOrEntry` -- and neither `LexEntry` nor `LexSense` (nor
    `ILexEntry`/`ILexSense`) implement or extend it. A pythonnet interface
    cast is a real CLR QueryInterface; `ISenseOrEntry(c)` would throw for
    EVERY element of a real GetComplexFormComponents() result, which is
    worse than returning None. The tier was a type conclusion drawn from
    interface SPELLING (the "IXOrY" naming convention) -- exactly the bug
    class issue #121 exists to fix -- and has been removed rather than
    "fixed to validate", because validating it against the interfaces LCM
    actually implements would structurally never pass for this family (they
    are implemented ONLY by dedicated wrapper structs, never by the
    concrete domain classes a polymorphic collection actually yields).
    `detect_casting_needs`'s Rule A now teaches a ClassName-branch remedy
    (the one pattern the domain review confirmed is actually correct, and
    matches flexicon's own docstring for this method) instead of ever
    proposing a single cast for a confirmed-polymorphic receiver.
    """
    cleaned: List[str] = []
    seen_cleaned: Set[str] = set()
    for entry in available_on or ():
        head = _clean_interface_head(entry)
        if head and head not in seen_cleaned:
            seen_cleaned.add(head)
            cleaned.append(head)
    picked: Optional[str] = None
    if len(cleaned) == 1:
        picked = cleaned[0]

    # Consult the casting_index's defined_on for the canonical interface list.
    defined_on_heads: List[str] = []
    if casting_index and picked is None:
        props = (casting_index or {}).get("properties") or {}
        info = props.get(property_name) or {}
        seen_defined: Set[str] = set()
        for entry in info.get("defined_on", []) or ():
            head = _clean_interface_head(entry) if isinstance(entry, str) else None
            if head and head not in seen_defined:
                seen_defined.add(head)
                defined_on_heads.append(head)
        if len(defined_on_heads) == 1:
            picked = defined_on_heads[0]

    # Multiple candidates. Try the receiver-name tie-break before giving up
    # -- but NEVER when the receiver is confirmed polymorphic (issue #121
    # defect 4): a spelling-based guess must not override PROVEN dataflow.
    if picked is None:
        candidates = defined_on_heads if defined_on_heads else cleaned
        if receiver_name and candidates and not polymorphic_receiver:
            preferred = _RECEIVER_NAME_TO_INTERFACE.get(receiver_name)
            if preferred is None:
                # Issue #30: normalize _obj/_typed/_cast suffix and retry
                for suffix in _TYPED_RECEIVER_SUFFIXES:
                    if receiver_name.endswith(suffix):
                        base = receiver_name[: -len(suffix)]
                        preferred = _RECEIVER_NAME_TO_INTERFACE.get(base)
                        if preferred is not None:
                            break
            if preferred and preferred in candidates:
                picked = preferred

        # Ambiguous and we have no signal to disambiguate. Return None rather
        # than picking alphabetically (Issue #21 follow-up: drop confident-wrong
        # tie-break). The handler's fallback path emits the
        # "call flextools_resolve_property" hint.
        if picked is None:
            if len(cleaned) > 1 or len(defined_on_heads) > 1:
                return None
            if cleaned:
                picked = cleaned[0]
            elif len(defined_on_heads) == 1:
                picked = defined_on_heads[0]

    # Issue #316: suppress a confidently-wrong rewrite -- the picked owner
    # is unrelated to the receiver's known interface, so the cast would
    # throw at runtime. None routes to the existing fallback hint.
    if picked and not _cast_owner_related_to_receiver(
        picked, receiver_interfaces, casting_index
    ):
        return None
    return picked


# Issue #97 Bug 1: candidate list for the ambiguous-fix message. Calls the
# shared `_clean_interface_head()` -- the SAME normalizer `_pick_cast_interface`
# uses on `defined_on` (head-split on whitespace and "(", keep I-prefixed) --
# rather than hand-rolling a second one. (Swahili audit CP-D P2, cycle 9: an
# earlier version of this function duplicated that logic inline despite this
# comment already claiming reuse; the duplication is now real, not aspirational.)
# This is display-only, it never influences which interface (if any) gets
# picked as `cast_interface`.
def _casting_candidates_for_fix(defined_on: List[str]) -> List[str]:
    """Deduped, order-preserving list of I-prefixed interface names from
    `defined_on`, for use when `_pick_cast_interface` returns None and the
    fix message needs to name the (ambiguous) candidate set without
    claiming any single one is definite."""
    seen: set = set()
    out: List[str] = []
    for entry in defined_on or ():
        head = _clean_interface_head(entry)
        if head and head not in seen:
            seen.add(head)
            out.append(head)
    return out


# Issue #21 follow-up: some LCM interfaces live OUTSIDE SIL.LCModel.
# IMultiAccessorBase (and its kin) live in SIL.LCModel.Core.KernelInterfaces.
# Emitting `from SIL.LCModel import IMultiAccessorBase` produces an
# ImportError at runtime, which is worse than no rewrite at all.
# Issue #12 correction: the IMulti* family (IMultiAccessorBase,
# IMultiStringAccessor, IMultiUnicode, IMultiString) actually lives in
# SIL.LCModel -- both LibLCM reflection (the liblcm index) and the #12 user
# session confirm it. The earlier #21 override routed them to
# SIL.LCModel.Core.KernelInterfaces, which produces an ImportError (the exact
# bug class #12 was filed for). Only the ITs* text-string kernel types
# genuinely live in KernelInterfaces and aren't in the LCM domain index, so
# they remain here; everything else falls through to the SIL.LCModel default.
_INTERFACE_NAMESPACE_OVERRIDES = {
    "ITsString": "SIL.LCModel.Core.KernelInterfaces",
    "ITsMultiString": "SIL.LCModel.Core.KernelInterfaces",
    "ITsTextProps": "SIL.LCModel.Core.KernelInterfaces",
    "ITsStrBldr": "SIL.LCModel.Core.KernelInterfaces",
    "ITsIncStrBldr": "SIL.LCModel.Core.KernelInterfaces",
}


def _imports_for_interface(cast_interface: Optional[str]) -> List[str]:
    """Build the imports_needed list for an emitted cast.

    Defaults to `from SIL.LCModel import X`, but routes a small set of
    known-elsewhere interfaces (IMultiAccessorBase et al.) to their real
    namespace. Returns [] when cast_interface is falsy.
    """
    if not cast_interface:
        return []
    ns = _INTERFACE_NAMESPACE_OVERRIDES.get(cast_interface, "SIL.LCModel")
    return [f"from {ns} import {cast_interface}"]


def _find_receiver_name(
    tree: Optional[ast.AST], line_num: int, property_name: str
) -> Optional[str]:
    """Find the receiver variable name for `obj.property_name` on `line_num`.

    Used by `_pick_cast_interface` to disambiguate properties defined on
    multiple interfaces (Issue #21 follow-up), and by `detect_casting_needs`
    pass 1's issue #121 dataflow lookup. Only returns the name when the
    receiver is a bare ast.Name -- chained or call-rooted receivers don't
    get a tie-break (they also wouldn't get a rewrite emitted).

    `property_name` is matched as a PREFIX (`node.attr == property_name or
    node.attr.startswith(property_name)`), not exact equality: callers pass
    KNOWN_CASTING_PATTERNS keys, which are family names for the real
    attribute (e.g. "LexemeForm" for the real "LexemeFormOA") -- the exact
    same prefix semantics `_alias_satisfies` already documents and relies
    on. Without this, `entry.LexemeFormOA` would never resolve a receiver
    at all (the AST attr is "LexemeFormOA", not "LexemeForm"), silently
    losing both the receiver-name tie-break AND the issue #121 dataflow
    lookup for every pattern whose key is a prefix, not the full name.
    """
    if tree is None:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        if getattr(node, "lineno", None) != line_num:
            continue
        if not (node.attr == property_name or node.attr.startswith(property_name)):
            continue
        receiver = node.value
        if isinstance(receiver, ast.Name):
            return receiver.id
    return None


def _build_cast_rewrite(
    tree: Optional[ast.AST],
    line_num: int,
    property_name: str,
    cast_interface: str,
) -> Optional[str]:
    """Build a single-site cast rewrite for an `obj.PropertyName` access on `line_num`.

    Walks the AST once and finds the *first* attribute access matching
    `property_name` on the target line. Wraps its receiver in
    `cast_interface(receiver)` and returns the unparsed expression.

    Returns None if:
      - tree is None / unparsable,
      - the property is accessed via a complex receiver we don't want to
        single-site rewrite (e.g. chained calls); we deliberately do NOT
        rewrite chained accesses per Issue #21's "single-site only" rule.
    """
    if tree is None or not cast_interface:
        return None
    if not hasattr(ast, "unparse"):
        return None  # Python <3.9; not supported.
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        if getattr(node, "lineno", None) != line_num:
            continue
        if node.attr != property_name:
            continue
        receiver = node.value
        # Single-site only: skip if receiver is itself a chained Attribute or
        # a Call (e.g. project.X.Y.Z, foo().bar). Acceptable receivers:
        # ast.Name (entry, sense) and ast.Subscript (entries[0]).
        if isinstance(receiver, (ast.Name, ast.Subscript)):
            wrapped_call = ast.Call(
                func=ast.Name(id=cast_interface, ctx=ast.Load()),
                args=[receiver],
                keywords=[],
            )
            new_attr = ast.Attribute(value=wrapped_call, attr=property_name, ctx=ast.Load())
            try:
                return ast.unparse(new_attr)
            except Exception:
                return None
    return None


# ============================================================
# Issue #48: inline casting metadata into discovery-time docs.
#
# get_object_api (the discovery gate's required step) is reliably called;
# resolve_property (#22) is not. Joining per-property casting requirements
# into the discovery response teaches cast-correct code on the first draft.
#
# The guidance MUST be byte-identical to what a preflight rejection would
# emit, so both paths route through the SAME generator: _pick_cast_interface
# picks the interface and _build_cast_rewrite formats the single-site cast.
# ============================================================

_POLY_ITERATION_NOTE = (
    "Items are heterogeneous; cast each item: "
    "concrete = cast_to_concrete(item)  # from flexicon import cast_to_concrete"
)


def build_property_cast_example(
    property_name: str,
    casting_index: Optional[Dict] = None,
    receiver_name: str = "obj",
) -> Optional[str]:
    """Canonical single-site cast rewrite for ``receiver_name.property_name``.

    Shared by the #21 preflight rejection path and the #48 discovery-time
    annotation so the `cast_example` shown at discovery is byte-identical to
    the `rewrite` a rejection would produce for the same access pattern.

    Returns None when the interface can't be unambiguously resolved -- the
    same "no confidently-wrong rewrite" rule enforced by _pick_cast_interface
    (see the Dennis cascade-failure note).
    """
    if not casting_index or not property_name:
        return None
    info = (casting_index.get("properties") or {}).get(property_name) or {}
    defined_on = info.get("defined_on", [])
    cast_iface = _pick_cast_interface(
        property_name, defined_on, casting_index, receiver_name=receiver_name
    )
    if not cast_iface:
        return None
    try:
        tree = ast.parse(f"{receiver_name}.{property_name}")
    except SyntaxError:
        return None
    return _build_cast_rewrite(tree, 1, property_name, cast_iface)


def annotate_properties_with_casting(
    properties: List[Dict[str, Any]],
    casting_index: Optional[Dict] = None,
    summary_only: bool = False,
) -> Tuple[List[Dict[str, Any]], int]:
    """Join #48 casting metadata onto a property list.

    Returns ``(properties_out, annotated_count)``. Properties absent from the
    casting index are left untouched (the original dict object is reused), so a
    property list where nothing matches comes back byte-for-byte identical --
    the golden-test guarantee in the issue.

    In ``summary_only`` mode (#11) per-item fields are suppressed: the caller
    still learns how many properties need casting (for the top-level
    ``casting_notes`` counter) but the compact summary shape stays lean.
    """
    if not casting_index or not properties:
        return properties, 0

    props_idx = casting_index.get("properties") or {}
    poly_idx = casting_index.get("polymorphic_collections") or {}

    annotated_count = 0
    out: List[Dict[str, Any]] = []
    for prop in properties:
        name = prop.get("name")
        if not isinstance(name, str):
            out.append(prop)  # no name to match -> byte-identical
            continue
        info = props_idx.get(name)
        poly = poly_idx.get(name)
        if not info and not poly:
            out.append(prop)  # untouched -> byte-identical
            continue

        # Mirror the rejection path's flow-independent skips (issue #40) so the
        # two casting-guidance code paths never diverge: members that live on
        # ICmObject itself (Guid/Hvo/ClassID/ClassName) and multistring value
        # accessors never need a cast. Flagging them here would re-introduce the
        # needless-rewrite false positives #40 removed. The receiver/flow-
        # dependent skips (project.*, cast-alias conditionals, chain segments)
        # have no analogue at discovery time and are intentionally not mirrored.
        cast_safe = (
            name in _CASTING_ALWAYS_SAFE_MEMBERS
            or _is_multistring_value_member(name)
        )
        info_annotates = bool(info) and not cast_safe
        if not info_annotates and not poly:
            out.append(prop)  # nothing left to say -> byte-identical
            continue

        annotated_count += 1
        if summary_only:
            out.append(prop)  # count only; no per-item bloat in summary mode
            continue

        new_prop = dict(prop)
        if info_annotates:
            new_prop["requires_cast"] = True
            new_prop["cast_to"] = [
                d for d in (info or {}).get("defined_on", []) if isinstance(d, str)
            ]
            example = build_property_cast_example(name, casting_index)
            if example:
                new_prop["cast_example"] = example
        if poly:
            new_prop["polymorphic"] = True
            new_prop["iteration_note"] = _POLY_ITERATION_NOTE
        out.append(new_prop)

    return out, annotated_count


def build_casting_notes(annotated_count: int) -> Optional[str]:
    """Top-level ``casting_notes`` counter string, or None when nothing needs it."""
    if annotated_count <= 0:
        return None
    plural = "property requires" if annotated_count == 1 else "properties require"
    return (
        f"{annotated_count} {plural} casting before access. See requires_cast / "
        "polymorphic markers. Preflight will reject uncast access."
    )


def detect_casting_needs(
    code: str,
    casting_index: Optional[Dict] = None,
    tree: ast.AST | None = None,
    api_index: Optional[Any] = None,
) -> dict:
    """Detect property access patterns that likely need casting for all 3 API flavors.

    Uses the casting_index (if available) to identify properties that:
    - Don't exist on base interface types (like ICmObject)
    - Require casting to concrete types (like ILexEntry)
    - Are part of polymorphic collections

    Issue #15 fix: when `tree` is provided (or can be parsed), explicit cast
    aliases (`s_typed = ILexSense(x)`) are honored — subsequent property access
    rooted at the alias is NOT flagged if the cast's interface is listed in the
    property's `defined_on`. This brings the preflight validator in line with
    `certify_script_readonly`, which already honored these aliases.

    Issue #121: when `api_index` is provided, for-loop (and simple
    comprehension) targets that iterate a flexicon Operations method's
    return value are bound to that method's `element_type`/`polymorphic`
    metadata (both OPTIONAL on a method record; omitted entirely when
    unknown, so this degrades to today's behavior against an
    un-annotated index). This enables two additional checks: Rule A, a
    polymorphically-bound receiver accessing a property NOT defined on its
    element type; and Rule B, a polymorphically-bound value passed as an
    ARGUMENT to an operation that expects one specific concrete interface
    (the shape Rule A can't catch, since the value is never the receiver of
    an attribute access there). `api_index=None` (the default) leaves this
    entire code path inert -- behavior is byte-for-byte identical to before
    issue #121.

    Args:
        code: Python code to analyze
        casting_index: Optional pre-built casting index with property metadata
        tree: Optional pre-parsed AST. If None, we attempt ast.parse(code) and
            fall through to regex-only behavior on SyntaxError. This matches the
            tree-or-reparse pattern used in `certify_script_readonly`.
        api_index: Optional APIIndex (or API-index-shaped object exposing a
            `.flexicon` dict) used ONLY for the issue #121 loop-target
            dataflow described above. Every other code path in this
            function is unaffected by this parameter.

    Returns:
        {
            "has_casting_issues": bool,
            "casting_issues": [...],
            "helpers_needed": set,  # Which specific helpers are needed (for injection)
            "injection_tier": "none" | "minimal" | "full",  # For three-tier injection strategy
            "known_polymorphic_patterns": [...],
            "severity": "error" | "warning"
        }
    """
    issues = []
    helpers_needed = set()  # Track which helpers are actually used

    # Issue #15: build cast_aliases (e_typed = ILexEntry(x)) so the property-
    # access regex below can skip flags when the LHS is already cast to an
    # interface that defines the property. Without this, idiomatic chains like
    #     e = ILexEntry(entry)
    #     lf = e.LexemeFormOA
    # get flagged on the second line even though the cast on the first line
    # already satisfies the requirement.
    cast_aliases: Dict[str, str] = {}
    # alias_attr_accesses: line_num -> list of (attr_name, interface)
    # Lets the regex loops below skip a flag when the underlying AST access is
    # rooted at a cast alias. Built once from the AST so each regex hit only
    # pays a dict lookup + a short list scan.
    alias_attr_accesses: Dict[int, List[Tuple[str, str]]] = {}
    # typed_chain_segments: line_num -> {attr_names that the regex would parse
    # as obj_var but are actually mid-chain property names whose chain root is
    # a typed receiver (cast alias OR inline `I*(...)` call)}. The static cast
    # at the root already constrains the chain's type, so the next attribute
    # in the chain doesn't need a separate cast. Without this, the advanced
    # casting-index loop's regex `(\w+)\.([A-Z]\w+)` flags pairs like
    # `Form.BestVernacularAlternative` in `wf.Form.BestVernacularAlternative`
    # -- treating the property name `Form` as if it were a variable.
    typed_chain_segments: Dict[int, set] = {}
    # Issue #40: operations-class aliases (segOps = SegmentOperations(project))
    # so a method call captured by the property regex (segOps.IsLabel(seg)) is
    # recognized as a wrapper call, not a polymorphic property access.
    operations_aliases: Dict[str, str] = {}
    # Issue #130: names bound to a flexicon FLExProject facade (`project` plus
    # anything assigned from FLExProject.FromOpenProject(...) and friends).
    # Bound unconditionally so the resolver call sites below don't depend on
    # the `tree is not None` branch having run.
    facade_names: Set[str] = set(_FACADE_INJECTED_NAMES)
    # Issue #97 Bug 2 / #40 item 3: (line_num, var_name) -> branch-aware cast
    # interface(s), feeding the regex-based advanced casting_index loop
    # below. A flat cast_aliases lookup there would suffer the exact same
    # branch-conflation bug as detect_interface_attribute_typos (mutually
    # exclusive if/elif arms casting the same variable name to different
    # interfaces). Value is a SET, not a single str: when positional
    # resolution can't confidently pick one interface (P1-1/P2-1 shapes --
    # both if arms used after, cast in for used after the loop, cast in try
    # used in except), this holds the candidate-union fallback instead, and
    # every consumer below checks set membership/intersection rather than
    # picking one arbitrarily.
    line_var_cast_types: Dict[Tuple[int, str], Set[str]] = {}
    # Issue #121 (e.2): line_num -> {mid-chain property names whose very
    # next hop is a multistring VALUE accessor (Text, Best*Alternative)} --
    # see the full rationale at the walk that populates this, below.
    multistring_headed_segments: Dict[int, set] = {}
    # Issue #121 (b/f): (line_num, var_name) -> (element_type_interface,
    # is_polymorphic) for for-loop/comprehension targets bound to a
    # flexicon Operations method's or LCM property's polymorphic return
    # value -- see the full rationale at the walk that populates this, below.
    loop_element_types: Dict[Tuple[int, str], Tuple[str, bool]] = {}
    if tree is None:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            tree = None
    if tree is not None:
        issues.extend(_redundant_project_cache_casting_issues(tree))
        ast_assigns, _ast_calls, ast_bindings = _collect_assign_call_nodes(tree)
        # Issue #130: type every FLExProject-valued variable, not just the
        # injected `project`, so a module written in flexicon's documented
        # `fx = FLExProject.FromOpenProject(project)` shape still resolves its
        # accessors here (both `_resolve_receiver_ops_class` call sites below
        # take the resulting set). Cycle 2 / Finding B: `ast_bindings` widens
        # this further to AnnAssign/NamedExpr/For/withitem binding forms.
        facade_names = _resolve_facade_names(ast_assigns + ast_bindings, api_index)
        operations_aliases, cast_aliases = _resolve_alias_maps(
            ast_assigns + ast_bindings, facade_names, _accessor_to_ops_map(api_index)
        )
        # Issue #49 B-6: hoisted out of `if cast_aliases:` so the binding is
        # structural, not a correlation between this guard and the SECOND
        # walk loop's `root.id in cast_aliases` guard ~30 lines below. Safe
        # to leave empty when cast_aliases is empty -- that guard makes the
        # second loop's _parents read unreachable -- but a reader (and
        # Pyright) should not have to reconstruct that across two guards.
        _parents: Dict[ast.AST, ast.AST] = {}
        if cast_aliases:
            # Built once and reused for every branch-aware resolution below --
            # cheap short-circuit for the common no-casts-anywhere case.
            _parents = _build_parent_map(tree)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Attribute):
                    continue
                if not isinstance(node.value, ast.Name):
                    continue
                root = node.value.id
                if root not in cast_aliases:
                    continue
                resolved_iface = _resolve_cast_type_at(node.value, _parents, root)
                if resolved_iface is not None:
                    ifaces = {resolved_iface}
                else:
                    # P1-1/P2-1 candidate-union fallback: positional
                    # resolution couldn't confidently pick a branch, but
                    # the name IS cast SOMEWHERE VISIBLE TO THIS USAGE'S
                    # LEXICAL SCOPE CHAIN (cycle 6: scoped, not whole-tree --
                    # see `_build_cast_candidate_set`). Union every interface
                    # it's ever cast to in that chain instead of dropping the
                    # access entirely -- dropping it left the alias untyped,
                    # which is what produced QC's false-positive rejects
                    # (both if-arms used after; cast in for used after the
                    # loop).
                    ifaces = _build_cast_candidate_set(node.value, _parents, tree).get(
                        root, set()
                    )
                if not ifaces:
                    continue
                for iface in ifaces:
                    alias_attr_accesses.setdefault(node.lineno, []).append(
                        (node.attr, iface)
                    )
                line_var_cast_types[(node.lineno, root)] = ifaces
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            if not isinstance(node.value, ast.Attribute):
                continue
            inner = node.value
            root = inner.value
            while isinstance(root, ast.Attribute):
                root = root.value
            typed_root = False
            if isinstance(root, ast.Name) and root.id in cast_aliases:
                # Branch-aware: only count the chain root as "typed" if a
                # cast is actually in effect for THIS branch, not merely
                # somewhere in the whole function -- OR the fallback
                # candidate set, scoped to THIS usage's lexical scope chain,
                # is non-empty (positional resolution failed but the name is
                # cast somewhere visible; this check only needs "typed at
                # all", not which interface).
                typed_root = (
                    _resolve_cast_type_at(root, _parents, root.id) is not None
                    or bool(_build_cast_candidate_set(root, _parents, tree).get(root.id))
                )
            elif isinstance(root, ast.Call) and isinstance(root.func, ast.Name):
                fid = root.func.id
                if len(fid) >= 2 and fid[0] == "I" and fid[1].isupper():
                    typed_root = True
            elif isinstance(root, ast.Name) and root.id == "project":
                # Issue #121 (e.1): project.Cache.* chains. `project.Cache`
                # returns the raw LCM cache object -- a deliberate escape
                # hatch out of the flexicon wrapper layer -- and everything
                # chained after it is real C# property navigation on a
                # statically-known root, NOT a loose variable the regex
                # below should ever treat as `obj_var`. Without this, the
                # regex's non-overlapping matching consumes "project.Cache."
                # first (obj_var="project", already skipped elsewhere), then
                # restarts on the NEXT word pair and mistakes a mid-chain
                # PROPERTY name (e.g. "LangProject" in
                # "...LangProject.LexDbOA...") for a variable needing a cast
                # it can never need. Structural fix (unwind the actual
                # attribute chain) instead of another regex exemption.
                chain_attrs: List[str] = []
                cursor: ast.AST = inner
                while isinstance(cursor, ast.Attribute):
                    chain_attrs.append(cursor.attr)
                    cursor = cursor.value
                chain_attrs.reverse()
                if chain_attrs and chain_attrs[0] == "Cache":
                    typed_root = True
            if typed_root:
                typed_chain_segments.setdefault(inner.lineno, set()).add(inner.attr)

        # Issue #121 (e.2): a chain whose TAIL is a multistring VALUE
        # accessor (Text, Best*Alternative) proves its own mid-chain HEAD
        # property returns an IMultiString/IMultiUnicode container --
        # regardless of whether the chain's ROOT is statically typed. E.g.
        # `poss.Name.BestAnalysisAlternative.Text`: `Name` is flagged today
        # even though the very next hop, `.BestAnalysisAlternative`, is only
        # ever a member of an IMultiString-family value, which proves `Name`
        # already returned one. Deliberately does NOT apply to properties in
        # `_CASTING_CONDITIONAL_SAFE` (e.g. "Form") -- those are known to be
        # ambiguously-typed across their declaring interfaces (sometimes
        # NOT multistring), which is exactly why
        # `test_untyped_root_chain_still_flags_first_segment` requires
        # `obj.Form.BestVernacularAlternative` to still flag `Form` for an
        # untyped root: chain-tail evidence alone isn't trustworthy for a
        # property already known to be conditionally typed. This is a
        # narrower, chain-tail-driven sibling of the root-typed
        # `typed_chain_segments` bypass above -- kept as its own dict so a
        # future edit can't accidentally conflate "root is typed" with
        # "tail proves container type".
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            if not _is_multistring_value_member(node.attr):
                continue
            inner = node.value
            if not isinstance(inner, ast.Attribute):
                continue
            if inner.attr in _CASTING_CONDITIONAL_SAFE:
                continue
            multistring_headed_segments.setdefault(inner.lineno, set()).add(inner.attr)

        loop_element_types = _build_loop_element_types(
            tree,
            api_index,
            operations_aliases,
            facade_names,
            casting_index=casting_index,
        )
        _ic_poss_parents = _parents if _parents else _build_parent_map(tree)
        issues.extend(
            _invalid_icmpossibility_cast_issues(
                tree,
                code,
                cast_aliases=cast_aliases,
                loop_element_types=loop_element_types,
                line_var_cast_types=line_var_cast_types,
                parents=_ic_poss_parents,
            )
        )

    _class_name_mapping = (casting_index or {}).get("class_name_mapping") or {}
    _guard_parents: Dict[ast.AST, ast.AST] = {}
    if tree is not None:
        _guard_parents = _parents if _parents else _build_parent_map(tree)

    def _receiver_ifaces_for(ln: int, var: str) -> Set[str]:
        """Interfaces PROVEN safe for `var` at line `ln`: the existing
        branch-aware cast_alias set, UNIONED with a non-polymorphic
        loop-target binding (issue #121 negative control) when one exists,
        UNIONED with a ClassName guard on the same arm (issue #278).
        A NON-polymorphic `element_type` (e.g. `for e in project.LexEntry.
        GetAll(): ...` where GetAll's element_type is exactly "ILexEntry",
        not a base/weak type) is exactly as good a safety proof as an
        explicit `e = ILexEntry(x)` cast -- so it feeds the SAME
        suppression checks `line_var_cast_types` already drives. A
        polymorphic binding is deliberately NEVER unioned in here -- that's
        the opposite sense (unsafe-until-proven), handled separately by
        Rule A / Rule B above.

        Issue #121 remediation round 2 (defect: pass-1 false positive):
        hoisted out of the pass-2-only `if casting_index:` block so
        KNOWN_CASTING_PATTERNS (pass 1, below) can consult it too -- pass 1
        stamps `severity: "error"`, which hard-blocks even read-only runs,
        so a dataflow-provable receiver being invisible to it was a bigger
        false-positive cost than the identical gap in pass 2. Defined
        unconditionally (not gated on `casting_index`): both dicts it reads
        are always initialized to `{}` even when there's no casting_index
        or no tree, so this is a safe no-op call in that case.
        """
        ifaces = set(line_var_cast_types.get((ln, var)) or set())
        _lb = loop_element_types.get((ln, var))
        if _lb and not _lb[1]:
            ifaces.add(_lb[0])
        if tree is not None and _guard_parents and _class_name_mapping:
            ifaces |= _interfaces_from_classname_guard_at_line(
                tree, _guard_parents, ln, var, _class_name_mapping
            )
        return ifaces

    # Known polymorphic patterns that ALWAYS need casting across all flavors
    # These are based on C# data model structure, not wrapper-specific
    # Maps pattern → (helper_name, helper_function_to_use)
    #
    # Issue #121 remediation round 2 (pattern-sweep finding #7): every
    # trailing property-name literal below now ends with the negative
    # lookahead `(?![A-Za-z0-9_])` so it only matches a WHOLE identifier,
    # never a prefix of a longer one -- unanchored `\.LexemeForm` matched
    # inside the perfectly valid `.LexemeFormOA`, tripping a rule that was
    # written about a DIFFERENT member. A trailing `\b` is not a reliable
    # substitute here: `\b` only fires at a \w/\W transition, and depending
    # on the exact characters involved that transition may or may not sit
    # where intended -- the negative lookahead is unambiguous regardless of
    # what precedes/follows. Every receiver-literal pattern (`entry`,
    # `sense`) also gets a LEADING `\b` guard, since those are matching a
    # bare variable-name literal, not a dotted attribute chain --
    # unanchored `entry\s*\.\s*HeadWord` matched inside `myentry.HeadWord`
    # (a variable that merely ENDS in "entry"), misattributing a completely
    # different variable's access to the "entry" convention.
    KNOWN_CASTING_PATTERNS = {
        "HeadWord": {
            "helper": "get_headword",  # ← Which helper to inject if needed
            "missing_on": ["ICmObject"],
            "available_on": ["ILexEntry"],
            "pattern_sources": [
                r"\.Owner\s*\.\s*HeadWord(?![A-Za-z0-9_])",
                r"\bentry\s*\.\s*HeadWord(?![A-Za-z0-9_])",
            ],
            "fix": "from SIL.LCModel import ILexEntry\nentry = ILexEntry(obj)\nheadword = entry.HeadWord.Text",
            "flexicon_helper": "Use cast_to_concrete(obj) -- from flexicon import cast_to_concrete"
        },
        "LexemeForm": {
            "helper": "get_lexeme_form",  # ← Which helper to inject if needed
            "missing_on": ["ICmObject"],
            "available_on": ["ILexEntry"],
            "pattern_sources": [
                r"\.LexemeForm(?![A-Za-z0-9_])",
                r"\bentry\s*\.\s*LexemeForm(?![A-Za-z0-9_])",
            ],
            "fix": "from SIL.LCModel import ILexEntry\nentry = ILexEntry(obj)\nform = entry.LexemeForm",
            "flexicon_helper": "Use cast_to_concrete(obj) to get ILexEntry"
        },
        "ReversalEntriesRC": {
            "helper": "safe_get_property",  # ← Use safe access helper for this
            "missing_on": ["ILexSense (flexicon wrapped)"],
            "available_on": ["ILexSense (raw LCM)"],
            "pattern_sources": [
                r"\bsense\s*\.\s*ReversalEntriesRC(?![A-Za-z0-9_])",
                r"\.ReversalEntriesRC(?![A-Za-z0-9_])",
            ],
            "fix": "# Access collection on raw sense object, not flexicon-wrapped\nreversals = list(sense.ReversalEntriesRC)",
            "flexicon_helper": "Unwrap flexicon object first, or use ReversalOperations"
        },
    }

    masked_code = _code_for_pattern_scan(code)
    # Scan code line by line for property access patterns
    for line_num, line in enumerate(masked_code.split('\n'), 1):
        line_content = line.strip()
        if not line_content:
            continue

        # Check each known casting pattern
        for property_name, pattern_info in KNOWN_CASTING_PATTERNS.items():
            for pattern in pattern_info["pattern_sources"]:
                if re.search(pattern, line_content):
                    # Issue #40 (domain ruling): project.X is a Python wrapper
                    # call; the casting gate must never fire when the receiver
                    # is `project`. Check via the AST so we don't lose the
                    # line-level pattern that already matched.
                    _receiver_pre = _find_receiver_name(tree, line_num, property_name)
                    if _receiver_pre == "project":
                        break
                    # Issue #40 (domain ruling): Best* accessors and .Text are
                    # IMultiString/IMultiUnicode value members -- no cast needed.
                    if _is_multistring_value_member(property_name):
                        break
                    # Issue #15: if the access on this line is rooted at a cast
                    # alias whose interface is listed in available_on, the cast
                    # already satisfies the requirement -- don't flag.
                    if _alias_satisfies(
                        line_num,
                        property_name,
                        pattern_info["available_on"],
                        alias_attr_accesses,
                    ):
                        break
                    # Issue #121 remediation round 2: consult the SAME
                    # loop-target dataflow the pass-2 loop already uses via
                    # `_receiver_ifaces_for` (a CONFIRMED, non-polymorphic
                    # element_type binding, e.g. `for entry in project.
                    # LexEntry.GetAll(): entry.LexemeFormOA...`). This
                    # matters MORE here than in pass 2: this pattern-hit
                    # branch stamps severity="error", which hard-blocks
                    # read-only runs too, whereas pass 2's is only a
                    # "warning". Skip ONLY when the receiver's PROVEN
                    # interface set intersects this pattern's available_on
                    # -- never on the mere absence of information (an
                    # unresolved/unknown receiver still flags, same as
                    # before).
                    if _receiver_pre and (
                        _receiver_ifaces_for(line_num, _receiver_pre)
                        & _extract_interface_names(pattern_info["available_on"])
                    ):
                        break
                    # Issue #21: inline the structured rewrite so the LLM can
                    # apply the cast without a second resolve_property call.
                    # Issue #21 follow-up: receiver-name signal disambiguates
                    # confidently-wrong tie-breaks (Form / Gloss / Name).
                    receiver_name = _receiver_pre
                    cast_iface = _pick_cast_interface(
                        property_name,
                        pattern_info["available_on"],
                        casting_index,
                        receiver_name=receiver_name,
                        # Issue #316: pass the dataflow-proven receiver
                        # interfaces so an unrelated owner is suppressed
                        # instead of emitted as a throwing rewrite.
                        receiver_interfaces=(
                            _receiver_ifaces_for(line_num, _receiver_pre)
                            if _receiver_pre
                            else None
                        ),
                    )
                    rewrite = _build_cast_rewrite(
                        tree, line_num, property_name, cast_iface or ""
                    ) if cast_iface else None
                    imports_needed = _imports_for_interface(cast_iface)

                    # Found a potential casting issue
                    issues.append({
                        "property": property_name,
                        "line": line_num,
                        "pattern": line_content[:80],
                        "found_at": line_content[:120],
                        "missing_on": pattern_info["missing_on"],
                        "available_on": pattern_info["available_on"],
                        "fix": pattern_info["fix"],
                        "flexicon_helper": pattern_info["flexicon_helper"],
                        "severity": "error",
                        "rewrite": rewrite,
                        "imports_needed": imports_needed,
                        "cast_interface": cast_iface,
                    })
                    # Track which helper would be needed if this code runs
                    helpers_needed.add(pattern_info.get("helper", "safe_get_property"))
                    break  # Only report once per property per line

    # If casting_index is provided, do advanced lookup for other properties
    if casting_index and isinstance(casting_index, dict):
        casting_props = casting_index.get("properties", {})
        # Issue #121 (f): `polymorphic_collections` used to be read here and
        # discarded (`casting_index.get("polymorphic_collections", {})` with
        # the result unused). It's now consumed above, in the loop-target
        # dataflow section, to bind `for x in obj.SomePolyCollection:`
        # targets to their `base_type` -- the read here was genuinely dead
        # and has been removed rather than kept as a no-op.

        # Look for property access that might need casting
        # Pattern: obj.PropertyName or obj.PropertyName()
        property_access_pattern = r'(\w+)\s*\.\s*([A-Z]\w+)\s*(?:\(|$|\.|\[)'
        for line_num, line in enumerate(masked_code.split('\n'), 1):
            line_content = line
            for match in re.finditer(property_access_pattern, line_content):
                obj_var, prop_name = match.groups()

                # Issue #40: universally-safe members (Guid/Hvo/ClassID/ClassName)
                # live on ICmObject itself -- they never need a cast. Skip them
                # so safe read-only access stops getting false-rejected.
                if prop_name in _CASTING_ALWAYS_SAFE_MEMBERS:
                    continue

                # Issue #40 (domain ruling): project.X is a Python wrapper
                # method, not C# interface navigation. The casting heuristic
                # must NEVER fire when the receiver is `project`.
                if obj_var == "project":
                    continue

                # Issue #501: the runner's reporter is never an LCM object, but
                # its Result() shares a name with IScrCheckRun.Result.
                if obj_var in _NON_LCM_RECEIVER_NAMES:
                    continue

                # Issue #40 (domain ruling): IMultiString/IMultiUnicode value
                # accessors (BestAnalysisAlternative, BestVernacularAlternative,
                # Text). The receiver of these is already a typed value object,
                # not an ICmObject -- no cast is possible or needed.
                if _is_multistring_value_member(prop_name):
                    continue

                # Issue #40: a call on an Operations-class instance
                # (segOps.IsLabel(seg)) is a flexicon wrapper method, not a
                # polymorphic property access. The regex captures it because the
                # method name is CamelCase; skip when obj_var is a known
                # Operations alias.
                if obj_var in operations_aliases:
                    continue

                # Option-1 false-positive fix: obj_var is a mid-chain property
                # name (e.g. `Form` in `wf.Form.BestVernacularAlternative`) and
                # the chain root is statically typed. The cast at the root
                # already constrains what `obj_var` returns, so flagging the
                # next attribute would require return-type info we don't have.
                # KNOWN_CASTING_PATTERNS still catches `.Owner.HeadWord`-shaped
                # cases (its regex sources are explicit), so this only relaxes
                # the heuristic where it was guessing.
                if obj_var in typed_chain_segments.get(line_num, ()):
                    continue

                # Issue #121 (e.2): prop_name (NOT obj_var -- this is the
                # property actually being flagged, e.g. "Name" in
                # `poss.Name.BestAnalysisAlternative.Text`) is proven to
                # return an IMultiString/IMultiUnicode container because the
                # VERY NEXT hop in the same chain is a multistring VALUE
                # accessor, regardless of whether the chain's root is
                # statically typed. See the walk that builds
                # `multistring_headed_segments` for the full rationale,
                # including why this does NOT apply to
                # `_CASTING_CONDITIONAL_SAFE` members like "Form".
                if prop_name in multistring_headed_segments.get(line_num, ()):
                    continue

                # Issue #40 (domain ruling): conditional members -- safe ONLY
                # when an explicit cast_alias proves the receiver's type. The
                # detector has no flow-based type inference; receiver type is
                # known solely from cast_aliases. If the alias proves a safe
                # interface, skip; otherwise keep the flag.
                if prop_name in _CASTING_CONDITIONAL_SAFE:
                    safe_ifaces = _CASTING_CONDITIONAL_SAFE[prop_name]
                    # Issue #97 Bug 2: branch-aware -- a flat cast_aliases
                    # lookup here would misattribute this line's receiver to
                    # whatever branch happened to assign obj_var LAST in the
                    # whole function, not the branch this line is actually in.
                    # P1-1/P2-1: value may be a candidate-union fallback set
                    # rather than a single confidently-resolved interface --
                    # suppress if ANY candidate satisfies (intersection),
                    # matching the lead's "flag only if none of the
                    # candidates satisfy" ruling.
                    receiver_ifaces = _receiver_ifaces_for(line_num, obj_var)
                    if receiver_ifaces & safe_ifaces:
                        continue

                # Check if this property is in the casting index and requires cast
                if prop_name in casting_props:
                    casting_info = casting_props[prop_name]
                    requires_cast = casting_info.get("requires_cast_from", [])
                    defined_on = casting_info.get("defined_on", [])
                    # Issue #15: skip if obj_var is a cast alias whose interface
                    # is in defined_on -- the cast already satisfies the property.
                    # Issue #40: normalize defined_on via _extract_interface_names
                    # so descriptive entries ("IWfiAnalysis (raw LCM)") still match
                    # -- the raw `in defined_on` check missed those, re-flagging
                    # properties like CategoryRA even after `wa = IWfiAnalysis(ana)`.
                    # Issue #97 Bug 2: resolved branch-aware via
                    # line_var_cast_types (see comment above), not the flat
                    # whole-function cast_aliases dict. P1-1/P2-1: value may
                    # be a candidate-union fallback set -- suppress if it
                    # intersects defined_on at all.
                    _receiver_ifaces_here = _receiver_ifaces_for(line_num, obj_var)
                    if _receiver_ifaces_here & _extract_interface_names(defined_on):
                        continue
                    if requires_cast and prop_name not in [i["property"] for i in issues]:
                        # Issue #21: pick a concrete interface from the
                        # casting index and emit a structured rewrite.
                        # Issue #21 follow-up: use obj_var as the receiver
                        # tie-break signal (regex already captured it).
                        # Issue #121 Rule A: if obj_var is a loop target
                        # bound (via dataflow above) to a CONFIRMED
                        # polymorphic element_type, tell _pick_cast_interface
                        # so it skips its spelling-based receiver-name
                        # tie-break for this lookup (defect 4 remediation --
                        # proven dataflow must beat variable spelling). No
                        # single cast is ever proposed for a confirmed-
                        # polymorphic receiver; see the fix_msg branch below.
                        _loop_binding = loop_element_types.get((line_num, obj_var))
                        _is_poly_receiver = bool(_loop_binding and _loop_binding[1])
                        cast_iface = _pick_cast_interface(
                            prop_name,
                            casting_info.get("defined_on", []),
                            casting_index,
                            receiver_name=obj_var,
                            polymorphic_receiver=_is_poly_receiver,
                            # Issue #316: pass the dataflow-proven receiver
                            # interfaces so an unrelated owner is suppressed
                            # instead of emitted as a throwing rewrite.
                            receiver_interfaces=_receiver_ifaces_here,
                        )
                        rewrite = _build_cast_rewrite(
                            tree, line_num, prop_name, cast_iface or ""
                        ) if cast_iface else None
                        imports_needed = _imports_for_interface(cast_iface)

                        # Issue #97 Bug 1: the fix string used to pick
                        # `defined_on[0]` regardless of whether cast_iface
                        # resolved -- an arbitrary alphabetical-ish pick that
                        # confidently named the WRONG interface whenever
                        # _pick_cast_interface (above) had already determined
                        # the case was ambiguous and returned None. Reuse
                        # cast_iface here instead of re-deriving it, and when
                        # it's None, name the real (ambiguous) candidate set
                        # rather than asserting a single definite target.
                        if cast_iface:
                            fix_msg = f"Cast {obj_var} to {cast_iface}"
                        elif _is_poly_receiver:
                            # Issue #121 (defect 3 remediation): a confirmed-
                            # polymorphic receiver never gets a single-cast
                            # suggestion -- the domain review confirmed the
                            # only correct remedy is the SAME ClassName-
                            # branch dispatch Rule B teaches (and which
                            # matches flexicon's own docstring for
                            # GetComplexFormComponents). A single cast
                            # (whether to a concrete interface or to an
                            # "IXOrY" union interface -- see the removed
                            # tier's writeup on _pick_cast_interface) throws
                            # for at least one real branch of the collection.
                            fix_msg = (
                                f"{obj_var} came from a polymorphic "
                                f"collection -- its concrete type varies per "
                                f"element, so no single cast is safe here "
                                f"(a blind cast would InvalidCastException "
                                f"on at least one branch). Dispatch on "
                                f"{obj_var}.ClassName instead, per "
                                f"flexicon's own GetComplexFormComponents "
                                f"docstring convention, e.g.: "
                                f"if {obj_var}.ClassName == \"LexEntry\": "
                                f"... elif {obj_var}.ClassName == "
                                f"\"LexSense\": ..."
                            )
                        else:
                            # Swahili audit CP-D P1-2/P1-3 (cycle 9): the old
                            # message truncated to a 4-item alphabetical head
                            # ("+N more") -- for high-candidate-count props
                            # (e.g. Name, 36 candidates) that reintroduced the
                            # exact wrong-first-pick bias #97 Bug 1 was fixed
                            # for, by leading with an alphabetically-early but
                            # unrelated interface (ICmAgent). Two-tier
                            # replacement: above the display cap, name NO
                            # candidates at all (a short list is misleading
                            # when the true count is 30+); at or below it,
                            # name them all but explicitly call out that the
                            # order is alphabetical, not a ranking, so a
                            # reader/model does not default to "pick the
                            # first". Neither tier references
                            # flextools_resolve_property(context_entity=...):
                            # per P1-3 that escape hatch is circular here (it
                            # needs the answer as its own input), and a bare
                            # `context_entity=...` is literal `Ellipsis` --
                            # copy-paste-broken Python -- so it must never be
                            # emitted un-filled.
                            _fix_candidates = _casting_candidates_for_fix(
                                casting_info.get("defined_on", [])
                            )
                            if _fix_candidates:
                                _MAX_SHOWN = 6
                                if len(_fix_candidates) > _MAX_SHOWN:
                                    fix_msg = (
                                        f"Cast {obj_var} to the concrete "
                                        f"interface it actually is. "
                                        f"{len(_fix_candidates)} interfaces "
                                        f"declare '{prop_name}' -- too many "
                                        f"to guess. Determine it from where "
                                        f"{obj_var} came from (the wrapper "
                                        f"method's return type that produced "
                                        f"it), or dispatch at runtime on "
                                        f"{obj_var}.ClassName."
                                    )
                                else:
                                    fix_msg = (
                                        f"Cast {obj_var} to one of: "
                                        f"{', '.join(_fix_candidates)} -- "
                                        f"this list is ALPHABETICAL, NOT "
                                        f"ranked by likelihood; do not just "
                                        f"pick the first. Determine the "
                                        f"correct one from where {obj_var} "
                                        f"came from (the wrapper method's "
                                        f"return type that produced it), or "
                                        f"dispatch at runtime on "
                                        f"{obj_var}.ClassName."
                                    )
                            else:
                                # No usable I-prefixed candidate at all --
                                # degrade to the old placeholder rather than
                                # ever IndexError / crash.
                                fix_msg = f"Cast {obj_var} to concrete type"

                        # New issue not caught by known patterns
                        issues.append({
                            "property": prop_name,
                            "line": line_num,
                            "pattern": line_content[:80],
                            "found_at": line_content.strip()[:120],
                            "missing_on": requires_cast,
                            "available_on": casting_info.get("defined_on", []),
                            "fix": fix_msg,
                            "flexicon_helper": "Use resolve_property() tool to find exact casting requirements",
                            "severity": "warning",
                            "rewrite": rewrite,
                            "imports_needed": imports_needed,
                            "cast_interface": cast_iface,
                        })

    # Issue #121 Rule B (the headline case): a polymorphically-bound loop
    # variable passed as an ARGUMENT to project.<Accessor>.<Method>(...) (or
    # an Operations-alias/inline-construction receiver of the same shape),
    # where <Accessor>'s Operations class implies ONE specific concrete
    # interface. Rule A (mid-chain attribute access, handled via
    # `loop_element_types` + `_pick_cast_interface` above) can't catch this
    # shape: `c` is never the RECEIVER of an attribute access in
    #     for c in project.LexEntry.GetComplexFormComponents(entry):
    #         project.LexEntry.GetHeadword(c)
    # -- it's an ARGUMENT -- so this needs its own pass over Call nodes.
    # Requires api_index (to resolve accessor -> Operations class) and at
    # least one polymorphic loop binding; both gates make this a no-op
    # against code/indexes that don't exercise the issue #121 dataflow.
    if tree is not None and loop_element_types and api_index is not None:
        _rule_b_accessor_to_ops = _accessor_to_ops_map(api_index)
        _class_name_map = (casting_index or {}).get("class_name_mapping") or {}
        _rule_b_code_lines = code.split('\n')
        _rule_b_seen: Set[Tuple[int, str, str]] = set()
        for _node in ast.walk(tree):
            if not isinstance(_node, ast.Call) or not isinstance(_node.func, ast.Attribute):
                continue
            _ops_class = _resolve_receiver_ops_class(
                _node.func.value,
                _rule_b_accessor_to_ops,
                operations_aliases,
                facade_names,
            )
            if not _ops_class or not _ops_class.endswith("Operations"):
                continue
            _base_name = _ops_class[: -len("Operations")]
            # Issue #121 instruction: validate the derived interface
            # actually EXISTS before acting on it -- if we can't validate
            # it, skip the rule rather than guessing. `class_name_mapping`
            # (bare LCM class name -> interface) is the casting index's own
            # authoritative source for this, so a miss here means "we don't
            # know", not "assume ILexEntry".
            _expected_iface = _class_name_map.get(_base_name)
            if not _expected_iface:
                continue
            _method_name = _node.func.attr
            _default_iface = _expected_iface
            _call_args = [(_i, None, _a) for _i, _a in enumerate(_node.args)] + [
                (None, kw.arg, kw.value) for kw in _node.keywords
            ]
            for _pos, _kw, _arg in _call_args:
                if not isinstance(_arg, ast.Name):
                    continue  # inline cast (ILexEntry(c)) satisfies this
                # Not every method takes its own class's object: e.g.
                # SegmentOperations.GetAll(paragraph_or_hvo) takes the owning
                # IStTxtPara. Prefer the interface(s) the index documents for
                # this parameter over the class-name default.
                _accepted = _param_accepted_ifaces(
                    api_index, _ops_class, _method_name, _pos, _kw,
                    set(_class_name_map.values()),
                )
                _expected_iface = _accepted[0] if _accepted else _default_iface
                _binding = loop_element_types.get((_node.lineno, _arg.id))
                if not _binding:
                    continue
                _element_type, _poly = _binding
                if not _poly:
                    continue  # negative control: known-concrete element_type, safe
                # Issue #121 remediation (defect 1): only flag when
                # element_type is genuinely WIDER than what the call
                # expects. An element_type that's already EXACTLY the
                # expected interface carries zero cast risk. This is a
                # defence-in-depth guard independent of whatever the index
                # itself says about `polymorphic` -- a stale/overbroad
                # index annotation (the contributing cause on the index
                # side) must not turn textbook-correct code
                # (`for s in project.LexEntry.GetSenses(entry):
                #     project.Senses.GetGloss(s)` where GetSenses.
                # element_type == "ILexSense" == class_name_mapping
                # ["LexSense"]) into a hard rejection.
                if _element_type == _expected_iface or _element_type in _accepted:
                    continue
                # Issue #121 remediation (defect 2): consult the SAME
                # branch-aware cast machinery Rule A uses (via
                # _resolve_cast_type_at / _build_cast_candidate_set, the
                # primitives behind line_var_cast_types /
                # _receiver_ifaces_for) before flagging. An intervening
                # `c = ILexEntry(c)` proves the ACTUAL type of `c` AT THIS
                # CALL SITE, which must override the coarser, line-RANGE-
                # bound loop dataflow below -- otherwise the exact remedy
                # this rule's own fix message teaches gets flagged by the
                # rule itself.
                if cast_aliases and _arg.id in cast_aliases:
                    _resolved_cast = _resolve_cast_type_at(_arg, _parents, _arg.id)
                    if _resolved_cast is not None:
                        continue
                    if _build_cast_candidate_set(_arg, _parents, tree).get(_arg.id):
                        continue
                if _class_name_mapping:
                    # Issue #308: node-precise, so a guard on one arm of a
                    # one-line conditional can't clear the other arm.
                    _guard_ifaces = _interfaces_from_classname_guard_for_node(
                        _arg,
                        _guard_parents or _parents,
                        _arg.id,
                        _class_name_mapping,
                    )
                    if any(i in _guard_ifaces for i in (_accepted or [_expected_iface])):
                        continue
                _dedupe_key = (_node.lineno, _arg.id, _method_name)
                if _dedupe_key in _rule_b_seen:
                    continue
                _rule_b_seen.add(_dedupe_key)
                _src_line = (
                    _rule_b_code_lines[_node.lineno - 1]
                    if 0 <= _node.lineno - 1 < len(_rule_b_code_lines)
                    else ""
                )
                _fix_msg = (
                    f"'{_arg.id}' came from a polymorphic collection (element "
                    f"type is only known as {_element_type}, not necessarily "
                    f"{_expected_iface}) -- passing it directly to "
                    f"{_ops_class}.{_method_name}(...) risks an "
                    f"InvalidCastException at runtime for any element that "
                    f"ISN'T {_expected_iface}. A blind cast "
                    f"({_expected_iface}({_arg.id})) is also wrong for a "
                    f"genuinely mixed collection. Branch on {_arg.id}.ClassName "
                    f"instead, per flexicon's own GetComplexFormComponents "
                    f"docstring convention, e.g.: "
                    f"if {_arg.id}.ClassName == \"LexEntry\": "
                    f"project.LexEntry.GetHeadword({_arg.id}) "
                    f"elif {_arg.id}.ClassName == \"LexSense\": "
                    f"project.Senses.GetGloss({_arg.id})"
                )
                # Issue #308: always hand back a paste-ready rewrite. There is
                # no single cast to offer, so the rewrite is the call itself
                # behind the ClassName guard this rule honors -- an
                # expression, so it drops into a comprehension or f-string
                # as-is. cast_interface stays None, which keeps auto-fix off:
                # the `else None` arm is a behavior choice the caller makes.
                _call_src = ast.get_source_segment(code, _node) or ast.unparse(_node)
                _guard_classes = sorted(
                    {
                        _cls
                        for _cls, _iface in _class_name_map.items()
                        if _iface in (_accepted or [_expected_iface])
                    }
                ) or [_base_name]
                if len(_guard_classes) == 1:
                    _guard_test = f'{_arg.id}.ClassName == "{_guard_classes[0]}"'
                else:
                    _guard_test = f"{_arg.id}.ClassName in ({', '.join(repr(c) for c in _guard_classes)})"
                _rewrite = f"({_call_src} if {_guard_test} else None)"
                issues.append({
                    "property": _method_name,
                    "line": _node.lineno,
                    # Issue #308: the flagged call, not the first 80 chars of
                    # its line (which cut the call off mid-comprehension).
                    "pattern": _call_src,
                    "found_at": _src_line.strip()[:120],
                    "missing_on": [_element_type],
                    "available_on": [_expected_iface],
                    "fix": _fix_msg,
                    "flexicon_helper": (
                        f"Dispatch on {_arg.id}.ClassName before calling "
                        f"{_ops_class}.{_method_name}(...) -- do not cast blindly."
                    ),
                    # Issue #121 (d): this is a real, currently-silent
                    # runtime crash (InvalidCastException), not a low-
                    # confidence guess -- the polymorphism is CONFIRMED by
                    # index dataflow, not inferred. Treated the same as the
                    # other known-pattern hits above ("error"), which also
                    # hard-blocks read-only runs; see the design-decision
                    # writeup for the tradeoff against a "warning" choice.
                    "severity": "error",
                    "rewrite": _rewrite,
                    "imports_needed": [],
                    "cast_interface": None,
                })

    # Determine injection tier based on what was found
    # Tier 1 (none): No casting issues detected → Don't inject helpers
    # Tier 2 (minimal): Issues found → Inject only helpers that are needed
    # Tier 3 (full): Unusual situation → Inject full suite for safety
    if len(issues) == 0:
        injection_tier = "none"
    else:
        injection_tier = "minimal"  # Can switch to "full" for defensive mode

    return {
        "has_casting_issues": len(issues) > 0,
        "casting_issues": issues,
        "helpers_needed": helpers_needed,  # Which specific helpers to inject
        "injection_tier": injection_tier,  # Strategy: none | minimal | full
        "known_polymorphic_patterns": list(KNOWN_CASTING_PATTERNS.keys()),
        "severity": "error" if issues else "none"
    }
