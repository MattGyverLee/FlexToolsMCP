#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Regenerate golden fixtures for test_response_contract.py.

Usage:
    python tests/make_golden.py [--regen]

Without --regen the script prints a diff of what would change and exits 1
if any fixture is stale (useful in CI).  With --regen it writes the files.

Golden fixtures live at:  tests/golden/responses/<error_code>.json
"""

import argparse
import json
import sys
from pathlib import Path

# Allow running from repo root or from tests/
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from flextoolsmcp.response_utils import error_response, CONTRACT_VERSION

GOLDEN_DIR = Path(__file__).parent / "golden" / "responses"

# ---------------------------------------------------------------------------
# Issue #46: Auto-fix golden fixtures (success-shape, not error_response shape)
# ---------------------------------------------------------------------------

AUTO_FIX_GOLDEN_FIXTURES: dict[str, dict] = {
    # (a) successful casting auto-fix applied (one concrete target)
    "auto_fix_casting_applied": {
        "status": "ok",
        "_contract": CONTRACT_VERSION,
        "success": True,
        "messages": [],
        "auto_fixes_applied": [
            {
                "kind": "casting",
                "line": 3,
                "original": "owner.HeadWord",
                "replacement": "ILexEntry(owner).HeadWord",
                "cast_interface": "ILexEntry",
            }
        ],
        "auto_fix_note": (
            "[AUTO-FIX] 1 safe rewrite(s) were applied to the in-memory copy of your code "
            "before execution:\n\n"
            "  Line 3 [CASTING]: 'owner.HeadWord' -> 'ILexEntry(owner).HeadWord' (cast to ILexEntry)\n\n"
            "[ACTION REQUIRED] The fixes were applied only to the executed copy.\n"
            "  Source: <submitted code>\n"
            "  Update your source file at the line numbers listed above or you will\n"
            "  see this auto-fix note every time you run this code.\n"
            "  Auto-fix applies to read-only runs only: a write_enabled=True run is rejected\n"
            "  until the source is edited."
        ),
    },
    # (b) successful typo auto-fix applied (ratio>=0.9, single candidate)
    "auto_fix_typo_applied": {
        "status": "ok",
        "_contract": CONTRACT_VERSION,
        "success": True,
        "messages": [],
        "auto_fixes_applied": [
            {
                "kind": "typo",
                "line": 2,
                "col": 12,
                "original": "LexEntries",
                "replacement": "LexEntry",
                "match_ratio": 0.92,
            }
        ],
        "auto_fix_note": (
            "[AUTO-FIX] 1 safe rewrite(s) were applied to the in-memory copy of your code "
            "before execution:\n\n"
            "  Line 2 [TYPO]: 'LexEntries' -> 'LexEntry' (92% match)\n\n"
            "[ACTION REQUIRED] The fixes were applied only to the executed copy.\n"
            "  Source: <submitted code>\n"
            "  Update your source file at the line numbers listed above or you will\n"
            "  see this auto-fix note every time you run this code.\n"
            "  Auto-fix applies to read-only runs only: a write_enabled=True run is rejected\n"
            "  until the source is edited."
        ),
    },
    # (c) ambiguous casting correctly NOT auto-fixed (stays rejected, original payload)
    "auto_fix_ambiguous_not_applied": {
        "status": "error",
        "_contract": CONTRACT_VERSION,
        "error_code": "casting_issues_detected",
        "message": "Found 1 polymorphic property access issue(s) that require casting.",
        "casting_issues": [
            {
                "line": 5,
                "property": "SenseRA",
                "cast_interface": None,  # ambiguous -> not auto-fixed
                "rewrite": None,
                "severity": "error",
            }
        ],
        # NO auto_fixes_applied or auto_fix_note key -- ambiguous stays rejected
    },
}

# Canonical minimal payload for each of the 17 known error codes.
# Keys must NOT overlap with canonical envelope keys (status, error_code,
# message, _contract, error) -- those are injected by error_response().
GOLDEN_FIXTURES: dict[str, dict] = {
    "syntax_error": {
        "message": "Invalid Python syntax at line 1: invalid syntax",
    },
    "server_state_error": {
        "message": "Server is not in a valid state",
        "server_state": {"is_healthy": False, "issues": []},
    },
    "partial_module_structure": {
        "message": "Module is missing required structural elements",
        "missing_elements": ["docs"],
    },
    "unprotected_writes": {
        "message": "Code contains unprotected write operations",
        "mutating_calls": [],
    },
    "casting_issues_detected": {
        "message": "LibLCM casting issues detected in code",
        "casting_issues": [],
    },
    "api_discovery_required": {
        "message": "API discovery required before running",
        "detected_candidates": [],
    },
    "undiscovered_entity": {
        "message": "Undiscovered entity referenced in code",
        "undiscovered": [],
    },
    "undefined_variables": {
        "message": "Undefined variables detected",
        "undefined_vars": [],
    },
    "missing_imports": {
        "message": "Required imports are missing",
        "missing_imports": [],
        "api_mode": "flexicon",
    },
    "wrong_library_imports": {
        "message": "Imports are from the wrong library",
        "wrong_imports": [],
        "api_mode": "flexicon",
    },
    "invalid_api_chain": {
        "message": "Invalid API method chain detected",
        "issues": [],
    },
    "unknown_method": {
        "message": "'TryWord' is not a method on ParserOperations",
        "issues": [],
        "did_you_mean": [],
    },
    "unknown_import": {
        # Issue #305.
        "message": "1 flexicon import(s) would fail with ImportError: from flexicon import WfiWordformOperations",
        "issues": [],
        "did_you_mean": ["WordformOperations"],
        "next_steps": [],
    },
    "reflection_bypass_detected": {
        "message": "Refused: this code reaches LCM through reflection",
        "findings": [],
        "reflection_bypass_count": 0,
        "next_steps": [],
    },
    "nested_unit_of_work": {
        # Issue #144: message is mode-conditional at runtime (legacy vs.
        # flexicon's "per-operation-uow" capability); this fixture uses the
        # capable-mode wording since that is what a flexicon 4.8.0+
        # install (the wheel this repo pins) produces.
        "message": "Code opens its own raw liblcm UnitOfWork. flexicon already wraps each mutation in its own named unit of work; a raw helper call executing while one of those is open nests inside it and will discard that operation's writes before the error is raised.",
        "constructs": [],
    },
    # Issue #310: runtime diagnosis, per_operation (supported-install) wording.
    "no_unit_of_work": {
        "message": "A raw LCM mutation ran outside any undo task (liblcm: 'Not in the right state to register a change'). The runner opens no session-long unit of work on this flexicon build: each Flexicon operation opens its own, so a raw LCM write outside one has nothing to register in.",
        "uow_mode": "per_operation",
        "write_enabled": True,
        "undoable": True,
        "lcm_message": "Execution error: Not in the right state to register a change",
        "guidance": "Prefer the Flexicon operations wrappers (project.POS.*, project.LexEntry.*, project.Senses.*); they open their own unit of work. For a raw LCM write, the supported path is `with project.UndoableOperation(\"<label>\"):` around it (under `if modifyAllowed:`) -- it opens a unit of work, or joins the enclosing one.",
        "next_steps": [
            "1. Prefer a Flexicon operations wrapper (project.POS.*, project.LexEntry.*, project.Senses.*) over the raw LCM call.",
            "2. Otherwise wrap the raw LCM writes in `with project.UndoableOperation(\"<label>\"):` inside the `if modifyAllowed:` guard.",
            "3. Re-run flextools_run_module() with write_enabled=true.",
        ],
    },
    "project_locked": {
        "message": "Project 'Demo' is held for exclusive access (verdict: open_exclusive) and this script requests write access.",
        "guidance": "FieldWorks has this project open and project sharing is OFF...",
        "lock_file_path": "C:\\ProgramData\\SIL\\FieldWorks\\Projects\\Demo\\Demo.fwdata.lock",
        "verdict": "open_exclusive",
        "sharing_enabled": False,
        "holder_pid": 68436,
        "holder_process": "FieldWorks",
        "remedy": "FieldWorks has this project open and project sharing is OFF...",
    },
    "requires_exclusive_access": {
        "message": "This script changes writing systems or custom fields, which is not safe while FieldWorks has 'Demo' open. Close FieldWorks, re-submit this same call, then reopen FieldWorks. Operations: WritingSystemOperations.Create (line 2). Writing-system changes made while FieldWorks has the project open crash that FieldWorks session.",
        "guidance": "1. Close FieldWorks (all windows for this project). 2. Re-submit this exact run_module call unchanged. 3. Reopen FieldWorks after it finishes.",
        "verdict": "open_shared",
        "holder_pid": 68436,
        "holder_process": "FieldWorks",
        "operations": [
            {
                "key": "ws.wrapper",
                "category": "writing_system",
                "failure_class": "crashes_holder",
                "call": "WritingSystemOperations.Create",
                "line": 2,
                "source": "wrapper",
                "conditional": False,
            },
        ],
        "remedy": "Close FieldWorks, re-submit unchanged, reopen FieldWorks.",
        "stage": "preflight",
    },
    # project-access-queue D5 (#499). Never carries writes_committed.
    "project_busy": {
        "message": "Project 'Demo' is being used by another request (a parse run). Waited 60 s. Nothing was run and nothing was changed. Try again in a minute.",
        "reason": "project_turn",
        "holder": {
            "server_pid": 4321,
            "runner_pid": 8765,
            "kind": "parse",
            "op_id": "0123456789abcdef0123456789abcdef",
            "started_epoch": 1765800000.0,
            "token": "0011223344556677",
        },
        "waited_seconds": 60.012,
        "ahead": 1,
        "max_wait_seconds": 60.0,
        "mutex": None,
        "mutex_state": None,
        "blockers": [],
        "warnings": [],
        "retryable": True,
        "guidance": "1. Another request (a parse run) is using this project. Nothing was run and nothing was changed. Try again in a minute.",
        "next_steps": [
            "1. Another request (a parse run) is using this project. Nothing was run and nothing was changed. Try again in a minute.",
            "2. If a parse run is using the project, flextools_parse_status shows it and flextools_parse_cancel stops it.",
            "3. To wait longer, raise queue_timeout_seconds (at most 3600).",
        ],
    },
    "project_drive_unavailable": {
        "message": "Project drive is not available",
    },
    "project_path_mismatch": {
        "message": "Project path does not match expected location",
    },
    "project_not_found": {
        "message": "FieldWorks project not found",
    },
    "runtime_error": {
        "message": "Code raised an exception at runtime",
    },
    "deprecated_member": {
        "message": "Refused: this code uses a deprecated API member -- `entry.DoNotUseForParsing` (line 2).",
        "findings": [{
            "member": "DoNotUseForParsing",
            "deprecation_id": "lexentry-donotuseforparsing",
            "access": "write",
            "expr": "entry.DoNotUseForParsing",
            "line": 2,
            "col_offset": 4,
        }],
        "deprecations": [{"id": "lexentry-donotuseforparsing"}],
        "replacement_example": "entry.LexemeFormOA.IsAbstract = True",
        "next_steps": ["Set IsAbstract on the entry's forms (LexemeFormOA, AlternateFormsOS)"],
    },
    # Issue #313
    "atomic_property_iteration": {
        "message": "Refused: this code iterates a single-object LCM property -- `entry.LexemeFormOA` (line 2).",
        "findings": [{
            "line": 2,
            "col": 14,
            "property": "LexemeFormOA",
            "expr": "entry.LexemeFormOA",
            "kind": "owning_atomic",
            "suggestion": "LexemeFormOA is Owning-Atomic (OA): it holds ONE object (or None), not a collection -- do not iterate it.",
            "list_sibling": "AlternateFormsOS",
        }],
        "next_steps": ["1. Replace `for x in obj.<Name>OA:` with `x = obj.<Name>OA` then `if x is not None:` (same for *RA)"],
    },
    # Unified-recipes FR-024: detail fields in contracts/tools.md s.3 order
    # (recipe_id, closest_matches, hint).
    "recipe_not_found": {
        "message": "Unknown recipe_id 'alpha-reed'.",
        "recipe_id": "alpha-reed",
        "closest_matches": ["alpha-read"],
        "hint": "No recipe 'alpha-reed'. Try flextools_list_recipes(query=...) to find one.",
    },
    # Parser-check CP4 (FR-035): detail fields in contracts/tools.md s.2 order.
    "parser_filing_in_progress": {
        "message": "A filing job is already running on project 'Demo'.",
        "run_id": "0123456789abcdef0123456789abcdef",
        "started_at": "2026-09-24T12:00:00+00:00",
        "words_completed": 412,
        "hint": (
            "Watch the running job with "
            "flextools_parse_status(run_id='0123456789abcdef0123456789abcdef') "
            "rather than starting another."
        ),
    },
    "grammar_load_unclean": {
        "message": (
            "Filing refused: this grammar load logged 2 error(s) that the baseline "
            "for this scope did not. To accept them as pre-existing, run a read-only "
            "flextools_parse_text of the same scope, which re-baselines."
        ),
        "signal": "new_load_errors",
        "new_error_count": 2,
        "baseline_error_count": 3,
        "baseline_source": "prior_run:fedcba9876543210fedcba9876543210",
        "log_path": "C:\\Users\\demo\\AppData\\Local\\Temp\\DemoHCLoadErrors.xml",
        "new_errors": [
            {"type": "InvalidShape", "Form": "-ber", "Reason": "shape could not be segmented"},
            {"type": "InvalidShape", "Form": "-kan", "Reason": "shape could not be segmented"},
        ],
        "dropped_entries": [],
        "baseline_eligible_count": 118,
        "eligible_count": 118,
    },
    # Parser-check CP5 (FR-009, M-2): detail fields in contracts/tools.md s.4 order.
    "parser_config_failed": {
        "message": (
            "GenerateHCConfig.exe did not write a HermitCrab configuration for "
            "project 'Demo' (no 'Writing completed.' line in its output)."
        ),
        "exit_code": 1,
        "stderr_tail": (
            "Loading project 'Demo'...\n"
            "The FieldWorks project is currently open in another application.\n"
            "Close the project in FieldWorks and try again."
        ),
        "log_path": (
            "C:\\Users\\demo\\.flextoolsmcp\\parse-runs\\"
            "0123456789abcdef0123456789abcdef\\sandbox\\generate-config.log"
        ),
        "run_id": "0123456789abcdef0123456789abcdef",
    },
    "parse_sandbox_refused": {
        "message": (
            "Sandbox refused: not enough free disk space to copy project 'Demo' "
            "for this run."
        ),
        "reason": "insufficient_disk_space",
        "name": None,
        "path": "C:\\Users\\demo\\.flextoolsmcp\\parse\\work",
        "hint": (
            "Free at least 1.2 GB on the drive holding the sandbox root, or point "
            "FLEXTOOLSMCP_PARSE_SANDBOX_DIR at a drive with more space."
        ),
        "needed_bytes": 1288490188,
        "free_bytes": 524288000,
    },
}


def _job_failed(message: str, failure: str) -> dict:
    """A parser_job_failed fixture, fields in contracts/tools.md s.4 order."""
    return {
        "message": message,
        "state_at_failure": "parsing",
        "failure": failure,
        **_JOB_FAILED_TAIL,
    }


_JOB_FAILED_TAIL = {
    "words_completed": 0,
    "words_total": 12,
    "run_id": "0123456789abcdef0123456789abcdef",
    "log_path": (
        "C:\\Users\\demo\\.flextoolsmcp\\parse-runs\\"
        "0123456789abcdef0123456789abcdef\\sandbox\\worker-stderr.txt"
    ),
}


# Fixtures for one code under a variant file name: name -> (code, extras).
# Used when a code's detail carries an enum whose members each deserve their
# own pinned shape (the file is tests/golden/responses/<name>.json).
VARIANT_GOLDEN_FIXTURES = {
    # Parser-check CP5 (FR-016, D7): the sandbox worker's config did not load
    # into a usable Morpher on its first parse.
    "parser_job_failed_engine_unavailable": ("parser_job_failed", _job_failed(
        (
            "The sandbox worker could not load the HermitCrab configuration for "
            "project 'Demo': XmlException: Unexpected end of file."
        ),
        "engine_unavailable",
    )),
    # Parser-check CP5 (FR-050): the config source's lcm-ids.json failed validation.
    "parser_job_failed_id_map_invalid": ("parser_job_failed", _job_failed(
        (
            "The sandbox's id map (lcm-ids.json) is invalid for project 'Demo': "
            "ids 4918, 6609 did not resolve to the expected LCM class."
        ),
        "id_map_invalid",
    )),
}


def _build_fixture(code: str, extras: dict) -> dict:
    """Generate a fixture dict by calling error_response() and parsing the result."""
    message = extras.pop("message")
    resp_list = error_response(code, message, **extras)
    item = resp_list[0]
    if isinstance(item, dict):
        return json.loads(item["text"])
    return json.loads(item.text)


def _build_auto_fix_fixture(data: dict) -> dict:
    """Auto-fix fixtures are pre-built dicts (not through error_response)."""
    return dict(data)


def _load_existing(path: Path) -> dict | None:
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--regen",
        action="store_true",
        help="Write fixture files (default: dry-run, exits 1 if stale)",
    )
    args = parser.parse_args(argv)

    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)

    stale: list[str] = []
    for code, raw_extras in GOLDEN_FIXTURES.items():
        # Work on a copy so we can pop 'message' without mutating the original.
        extras = dict(raw_extras)
        fixture = _build_fixture(code, extras)
        path = GOLDEN_DIR / f"{code}.json"
        existing = _load_existing(path)

        if existing != fixture:
            stale.append(code)
            if args.regen:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(fixture, f, indent=2, ensure_ascii=False)
                    f.write("\n")
                print(f"[REGEN] {path.name}")
            else:
                print(f"[STALE] {path.name}")
        else:
            print(f"[OK]    {path.name}")

    for fixture_name, (code, raw_extras) in VARIANT_GOLDEN_FIXTURES.items():
        fixture = _build_fixture(code, dict(raw_extras))
        path = GOLDEN_DIR / f"{fixture_name}.json"
        existing = _load_existing(path)

        if existing != fixture:
            stale.append(fixture_name)
            if args.regen:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(fixture, f, indent=2, ensure_ascii=False)
                    f.write("\n")
                print(f"[REGEN] {path.name}")
            else:
                print(f"[STALE] {path.name}")
        else:
            print(f"[OK]    {path.name}")

    # Issue #46: auto-fix scenario fixtures
    for fixture_name, fixture_data in AUTO_FIX_GOLDEN_FIXTURES.items():
        fixture = _build_auto_fix_fixture(fixture_data)
        path = GOLDEN_DIR / f"{fixture_name}.json"
        existing = _load_existing(path)

        if existing != fixture:
            stale.append(fixture_name)
            if args.regen:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(fixture, f, indent=2, ensure_ascii=False)
                    f.write("\n")
                print(f"[REGEN] {path.name}")
            else:
                print(f"[STALE] {path.name}")
        else:
            print(f"[OK]    {path.name}")

    if stale and not args.regen:
        print(
            f"\n{len(stale)} fixture(s) are stale. "
            "Run: python tests/make_golden.py --regen"
        )
        sys.exit(1)
    elif stale and args.regen:
        print(f"\n[DONE] Regenerated {len(stale)} fixture(s).")
    else:
        print("\n[OK] All golden fixtures are up to date.")


if __name__ == "__main__":
    main()
