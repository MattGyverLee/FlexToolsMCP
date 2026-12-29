#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Session state management for FlexToolsMCP.

Tracks session-wide settings, API discovery/validation, and operation history
(Feature 3).
"""

import re
import logging
import uuid
from collections import deque
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Optional, Dict, List, Any, Deque, Tuple

from ._dual_path import alias_dual_path_modules as _alias_dual_path_modules


# Setup logging
logger = logging.getLogger(__name__)

# Process-global state whose contract is per-session (not a keyed cache,
# not once-per-process by design) must reset on session boundaries, or a
# long-lived MCP server leaks it across sessions (issue #960: the FR-047
# drill-down budget). Entries are (module, resetter) pairs, imported
# lazily to avoid import cycles. tests/test_ratchet_session_boundary_resets.py
# fences this registry: every reset_* whose docstring declares session
# scope must be registered here.
_SESSION_SCOPED_RESETTES = (
    ("flextoolsmcp.server.handlers.parse.run_log", "reset_drill_down"),
)


def _reset_session_scoped_state() -> None:
    """Reset every registered per-session process-global (see registry)."""
    import importlib

    for module_name, attr in _SESSION_SCOPED_RESETTES:
        getattr(importlib.import_module(module_name), attr)()


# Pre-compiled regex patterns for operation detail extraction (5-10x faster than re-compiling)
_STATUS_PATTERN = re.compile(r"\[(OK|WARN|ERROR|INFO)\]\s+(.+)", re.MULTILINE)
_NAME_PATTERN = re.compile(r"'([^']+)'")
_HVO_PATTERN = re.compile(r"hvo=(\d+)")


# Issue #28: tailored next-step hints per error class. Keep the strings short --
# they ride on every rejection response once the detector trips, and the LLM has
# to actually read them. The default fallback covers any error_code not in the map.
_ASSISTANCE_HINTS_BY_ERROR_CODE = {
    "casting_issues_detected": (
        # Issue #28 follow-up: #21 inlines the cast rewrite directly into
        # the rejection payload at casting_issues[*].rewrite (and
        # imports_needed). After 5 retry loops, the LLM needs to read what
        # the rejection already provided, not chase another tool call.
        "the inlined rewrite in casting_issues[*].rewrite is the right "
        "fix. If that field is null (chained or call-rooted receiver), "
        "call flextools_resolve_property with the property name and "
        "context entity -- but otherwise apply what's already in the "
        "rejection."
    ),
    "undiscovered_entity": (
        "the Operations class hasn't been discovered for this session. "
        "Call flextools_get_object_api on the entity (e.g. LexEntry, "
        "POS) before referencing it again."
    ),
    "raw_addcustomfield_write_risk": (
        "do not bypass flexicon with raw AddCustomField. Create the field "
        "in FLEx UI or use project.CustomFields.CreateField; see next_steps "
        "in the rejection (issue #70 hang + ghost-field corruption)."
    ),
    "hvo_literal_write_risk": (
        "do not pass a bare integer literal to an *_or_hvo parameter on "
        "write runs -- hvos are session-scoped and liblcm renumbers them on "
        "every cache load, so a literal from a prior call or the FLEx UI can "
        "silently target the wrong object. Replace it with the object's GUID "
        "(from GetGuid() or report output), re-resolve this run via "
        "project.Object(guid_str), then pass that object or its current .Hvo; "
        "see next_steps in the rejection (issue #103)."
    ),
    "api_discovery_required": (
        "read-only auto-discovery does not satisfy the write gate. "
        "Call flextools_get_object_api for each Operations entity before "
        "submitting WRITE code — see auto_discovered_pending_validation "
        "when present."
    ),
    "project_not_open": (
        # Issue #53: the rejection payload now inlines available_projects
        # (from the same safe enumeration flextools_list_projects uses) --
        # pick directly from that list instead of making a separate call.
        # Issue #170: point at flextools_start as the durable fix (it now
        # adopts the resolved project unconditionally per issue #168), while
        # still naming the direct-to-this-call path as a working shortcut.
        "pick one of available_projects in this payload and call "
        "flextools_start with it as project_name -- that's the durable fix. "
        "Passing project_name directly to the failing call works too, but "
        "start with flextools_start."
    ),
    "project_name_required": (
        # Issue #53: same self-healing payload -- available_projects is
        # already attached to this rejection.
        "pick one of available_projects in this payload and pass it as "
        "project_name -- either to flextools_start now, or directly to "
        "this call."
    ),
    "syntax_error": (
        "the Python is malformed. Read the line number in the error and "
        "fix the syntax -- don't resubmit substantially-similar code."
    ),
    "server_state_error": (
        "the server didn't initialize cleanly. Call flextools_health "
        "(verbose=True for project-lock/pythonnet detail) for a diagnostic "
        "snapshot instead of reading server logs -- retrying won't help."
    ),
    "internal_error": (
        # Issue #89: unhandled handler exception -- not a script/preflight
        # rejection the model can fix by editing code.
        "the tool handler crashed (see error_type and traceback in this "
        "payload). Do not resubmit the same call hoping it clears -- call "
        "flextools_health (verbose=True) once for context, then change "
        "approach or ask the operator to inspect server logs."
    ),
    "session_not_initialized": (
        "call flextools_start first to initialize the session and set "
        "api_mode/write_enabled before using project-scoped tools."
    ),
    "unknown_tool": (
        "the tool name isn't registered -- check the flextools_ prefix and "
        "the MCP tools list; old unprefixed names no longer work."
    ),
    "invalid_input": (
        "the tool arguments didn't match the schema -- read the validation "
        "message and fix the offending field before retrying."
    ),
    "partial_module_structure": (
        # Issue #303: only HALF-modules (one of docs / FlexToolsModule
        # present) reject now; def Main with no scaffold runs as a snippet.
        # Issue #334: lead with the zero-edit fix when the rejection has one.
        "the code has only half of the module scaffold. Resubmit the "
        "rejection's auto_fixed_code when it has one (your code as a bare "
        "snippet), or pass skip_module_check=True to run it as-is, or paste the rejection's "
        "suggested_scaffold in. Any unguarded write still needs "
        "`if modifyAllowed:` either way (modifyAllowed is predefined in "
        "bare snippets too)."
    ),
    "unprotected_writes": (
        # Issue #303: stop the add-Main / drop-Main ping-pong.
        "wrap each mutation in `if modifyAllowed:` where it is. "
        "modifyAllowed is predefined in bare snippets -- do not add or "
        "remove a def Main wrapper to fix this (Main with no scaffold also "
        "runs as a snippet)."
    ),
    "validator_internal_inconsistency": (
        "the write validator hit an internal inconsistency: report the bug on "
        "MattGyverLee/FlexToolsMCP with your script. Do not use "
        "skip_module_check to bypass this."
    ),
    "unknown_method": (
        # Issue #306: the method does not exist; guarding it changes nothing.
        "the called method does not exist on that Operations class -- pick "
        "one from the rejection's did_you_mean (or flextools_get_object_api). "
        "Do not add an `if modifyAllowed:` guard or rename the receiver "
        "variable: neither makes the method exist."
    ),
    "unknown_import": (
        # Issue #305: the imported name does not exist in flexicon.
        "the import names something flexicon does not export -- use the "
        "rejection's did_you_mean (or the project.<Accessor> in access_path, "
        "which needs no import). Every Operations class imports from the top "
        "level: `from flexicon import <Name>Operations`."
    ),
    "top_level_main_invocation": (
        "remove the module-level Main(...) call -- flextools_run_module "
        "invokes Main itself after loading the module; a top-level call "
        "runs the body twice."
    ),
    "deprecated_member": (
        "the code uses a curated-deprecated member (e.g. "
        "DoNotUseForParsing, which no FLEx parser reads). Remove it -- do "
        "not rename it: to hide an entry from the parser set IsAbstract on "
        "its FORMS (entry.LexemeFormOA, if not None, and each item of "
        "entry.AlternateFormsOS), not on the entry. Copy the "
        "replacement_example from the rejection."
    ),
    "atomic_property_iteration": (
        # Issue #313: `for hf in entry.LexemeFormOA:` -> "not iterable".
        "a property ending in OA/RA holds ONE object (or None), not a list "
        "-- do not loop over it. Use `x = obj.<Name>OA` then "
        "`if x is not None:`. Lists end in OS/OC/RS/RC (e.g. the entry's "
        "other forms are entry.AlternateFormsOS)."
    ),
    "reflection_bypass_detected": (
        "remove reflection shortcuts (operator.methodcaller, importlib "
        "SIL.LCModel imports, getattr/setattr on LCM members) and use normal "
        "dotted access with explicit interface casts or flexicon Operations "
        "methods so preflight can verify casting and write safety."
    ),
    "nested_unit_of_work": (
        # Re-scoped for issue #144, corrected for #310: on per-operation-uow
        # builds (every supported install) the runner opens NO session task,
        # so "just write raw LCM directly" raises no_unit_of_work.
        "replace the UndoableUnitOfWorkHelper/NonUndoableUnitOfWorkHelper "
        "wrapper (or the raw BeginUndoTask/BeginNonUndoableTask call) with "
        "`with project.UndoableOperation(\"<label>\"):` -- the supported "
        "raw-LCM path; it opens a unit of work or joins the enclosing one, so "
        "it never nests. Better still, use the Flexicon operations wrappers "
        "(project.POS.*, project.LexEntry.*), which open their own. Keep "
        "writes under `if modifyAllowed:`."
    ),
    "no_unit_of_work": (
        # Issue #310: raw LCM mutation with no unit of work open.
        "a raw LCM write ran outside any undo task. Use the Flexicon "
        "operations wrappers (project.POS.*, project.LexEntry.*), or wrap the "
        "raw writes in `with project.UndoableOperation(\"<label>\"):` under "
        "`if modifyAllowed:` and run write-enabled. Do not reach for "
        "UndoableUnitOfWorkHelper/BeginUndoTask (refused by the "
        "nested_unit_of_work gate) or project.Transaction() (opens no unit "
        "of work)."
    ),
    "confirmation_required": (
        "preflight flagged mutating writes but confirmed=False -- read "
        "mutations_detected and the rejection message, then resubmit the "
        "SAME call with confirmed=True to execute (backup_before_write only "
        "applies on that confirmed run). Do not rewrite the script to dodge "
        "the confirmation gate."
    ),
    "project_locked": (
        # Issue #315: numbered next_steps are on the rejection payload.
        "exclusive access is blocking this write -- follow the numbered "
        "next_steps on this rejection (holder PID/process, Sharing tab, "
        "flextools_parse_release when it applies). Do not rewrite the script; "
        "fix FieldWorks access or wait, then retry the same call."
    ),
    "requires_exclusive_access": (
        # specs/_archive/exclusive-access-gate FR-010: the script is correct; only
        # FieldWorks being open blocks it.
        "ask the user to close FieldWorks, wait until they confirm, then "
        "re-submit the identical call. Do not rewrite the script to avoid the "
        "gate, and do not ask them to close FieldWorks for ordinary edits. "
        "Tell them they can reopen FieldWorks once the run finishes."
    ),
    "invalid_api_chain": (
        "a project.<accessor> chain or method name does not match the indexed "
        "Operations API -- read issues in the rejection (suggested_name / "
        "did_you_mean when present). Use project.<Accessor> from access_path "
        "or import Operations from flexicon; do not invent "
        "project.<ClassName>Operations accessors."
    ),
    "project_not_found": (
        "the project name is not on this machine -- pick from "
        "available_projects in this payload (exact spelling) and call "
        "flextools_start with it, or pass that name as project_name on "
        "the next call. Do not guess variants of the same wrong name."
    ),
    "project_drive_unavailable": (
        "FieldWorks tried a path on a drive or share that is offline -- read "
        "attempted_path in the rejection, reconnect the network drive or VPN, "
        "then retry the same call. This is an environment fix, not a script "
        "rewrite."
    ),
    "project_path_mismatch": (
        "the project exists but FieldWorks opened it from a stale path -- read "
        "discovered_at vs attempted_path in the rejection and open the project "
        "from the canonical location (or call flextools_start with the correct "
        "project_name after the user fixes the path in FLEx)."
    ),
    "runtime_error": (
        # Issue #28 / #302: runtime failures already carry error, stderr, and
        # messages -- retry loops must read those fields, not hunt new APIs.
        "the script failed at runtime, not preflight. Read error, stderr, and "
        "messages in this payload and fix the specific exception -- do not "
        "resubmit the same body hoping the gate changes. If the failure stays "
        "opaque after one targeted fix, call flextools_prepare_report or "
        "flextools_health (verbose=True) instead of looping."
    ),
    "parser_engine_mismatch": (
        "this project's active parser is not HermitCrab -- switch in FLEx "
        "(Words > Parser > Choose Parser) to HermitCrab, then retry the same "
        "tool call. Do not keep resubmitting parse code; the engine must "
        "change in the project settings first."
    ),
    "parser_core_missing": (
        "the HermitCrab core is missing or failed to load on this machine. "
        "Run flextools_health for install_path/signal detail, repair or "
        "reinstall FieldWorks 9, then retry -- resubmitting parse requests "
        "without fixing the install will not help."
    ),
    "parser_agent_missing": (
        "filing needs HermitCrab to have run in FLEx at least once on this "
        "project. Open the project in FLEx, run Parse Words in Text or Try A "
        "Word once, then retry filing -- read-only try/parse tools are "
        "unaffected and are not a substitute."
    ),
    "parser_tool_missing": (
        "the sandbox is missing a FieldWorks-bundled engine or grammar-export "
        "component. Repair or reinstall FieldWorks 9 (flextools_health names "
        "which piece), then retry -- do not loop on sandbox creation alone."
    ),
    "parse_scope_empty": (
        "the text, genre, or word list in scope matched nothing -- read "
        "matched_texts in the rejection for near-misses, fix the scope name, "
        "then retry flextools_parse_text with the corrected scope."
    ),
    "parse_scope_ambiguous": (
        "the scope name matches more than one text/genre -- read candidates "
        "in the rejection, pick the intended one, and resubmit with a more "
        "specific name (full text title, not an abbreviation)."
    ),
    "parse_scope_mismatch": (
        "flextools_parse_diff needs two runs with the same scope fingerprint "
        "-- read differing_fields, re-parse with matching scope, or force "
        "compare knowing only shared words will align."
    ),
    "parser_filing_in_progress": (
        "another filing run is already active on this project -- wait for "
        "it to finish and check flextools_parse_status with the run_id in "
        "the rejection; do not start a second filing run in parallel."
    ),
    "grammar_load_unclean": (
        "filing refused because the grammar load was unclean (see signal and "
        "counts in the rejection). Fix the grammar issue, run a read-only "
        "flextools_parse_text on the same scope to re-baseline, then retry "
        "apply=true -- there is no skip/override for this gate."
    ),
    "parser_timeout": (
        "the sandbox run hit its time limit -- partial results before the "
        "timeout are still valid. Narrow the word list or raise the timeout "
        "on the next run instead of resubmitting the same large scope."
    ),
    "parser_job_failed": (
        "the sandbox worker failed (OOM, crash, bad grammar export, etc.) -- "
        "read reason and log_path in the rejection; for export/load failures "
        "recreate the sandbox, do not retry the identical job unchanged."
    ),
    "parser_config_failed": (
        "grammar export into the sandbox failed -- read log_tail/log_path in "
        "the rejection for the exporter error, fix the underlying grammar "
        "issue in FLEx, then retry sandbox creation."
    ),
    "parse_sandbox_refused": (
        "the sandbox/corpus request was refused before creation -- read "
        "reason in the rejection (bad name, duplicate, missing corpus, disk "
        "space, invalid word file) and fix that specific issue before retry."    ),
    "parse_morph_unresolved": (
        "a restricted decomposition piece did not resolve -- read resolved_to "
        "and candidates in the rejection: fix spelling, add a homograph sense "
        "number, or attach an analysis (MSA) to the entry. Do not resubmit the "
        "same morph list; use level='explain' on flextools_try_word to trace "
        "without a hypothesis."
    ),
    "parse_run_not_found": (
        "the run handle is unknown to this server process -- read "
        "available_runs in the rejection and pick one of those, or start a "
        "fresh run with flextools_try_word or flextools_parse_text. Handles "
        "from an earlier server restart are not valid."
    ),
    "parse_job_cancelled": (
        "the run has already ended -- do not cancel or poll it again. Read "
        "results with flextools_parse_log (or flextools_parse_status only "
        "while the run is still live)."    ),
    "invalid_api_mode": (
        # Issue #164: bad api_mode on flextools_start -- the rejection already
        # lists allowed_modes and a hint; retry loops must not send the model
        # to find_examples.
        "pick api_mode from allowed_modes in this payload (use "
        "api_mode='flexicon' for execution). Call flextools_start again with "
        "a valid mode -- do not resubmit with the same invalid value or "
        "search for APIs until the session mode is fixed."    ),
    "sandbox_unavailable": (
        # Issue #322 / #28: hcparse.ps1 unreadable means a broken install, not
        # bad parse scope or grammar -- retry loops must repair the package.
        "the packaged hcparse.ps1 could not be read, so the sandbox engine is "
        "down. Read script_path and hint in this payload, run flextools_health "
        "(verbose=True) for component paths, then reinstall or repair "
        "flextoolsmcp/FieldWorks -- do not keep resubmitting parse_sandbox or "
        "parse runs; the project grammar does not need changing."
    ),
    "TeardownError": (
        # Issue #302: the script body may have succeeded; CloseProject/SaveChanges
        # failed afterward. run_module sets error_type=TeardownError and next_steps
        # with writes_committed -- hammering the same write can duplicate data.
        "read writes_committed and the numbered next_steps on this rejection "
        "before changing anything. When writes_committed is true, confirm with "
        "a read-only run (write_enabled=false) instead of re-submitting the "
        "write. For an abandoned writing-system mutex, close FieldWorks/SIL "
        "apps once, then retry once -- not in a loop."
    ),
    # Issue #28: run_module keys retry-loop assistance on error_type when the
    # runtime diagnosis sets one (execution.py). Preflight codes above have
    # matching entries; these are the runtime-only keys that lacked hints.
    "UnknownImportError": (
        # Issue #305 runtime path: did_you_mean / access_path / help on payload.
        "flexicon does not export that import at runtime -- read did_you_mean, "
        "help, and access_path in this result (same recovery as the "
        "unknown_import preflight). Do not loop on import shuffles that ignore "
        "those fields."
    ),
    "AtomicPropertyIterationError": (
        # Issue #313 runtime: loop over *OA/*RA single-object property.
        "you looped over a single-object *OA/*RA property. Read help in this "
        "payload and stop iterating -- assign once, test `if x is not None:`, "
        "or use the matching *OS/*OC list sibling named in help."
    ),
    "NotIterableError": (
        "the receiver is not iterable at runtime -- read help and "
        "property_name in this payload and fix the loop/comprehension shape; "
        "do not resubmit the same iteration hoping the runner changes."
    ),
    "PolymorphicAttributeError": (
        "a cast or rename fix is already on this payload -- apply rewrite and "
        "imports_needed when present, otherwise follow help. Do not add "
        "modifyAllowed guards or hunt unrelated API discovery instead of "
        "using the inlined rewrite."
    ),
    "OverloadResolutionError": (
        "pythonnet could not match the call's argument types -- read help and "
        "candidate_overloads in this payload and fix the argument list; "
        "retrying the same call shape will not succeed."
    ),
    "ClassIdConstantError": (
        "kclsid/class-id constants are not exposed on LCM objects in "
        "IronPython -- read help in this payload; renaming the attribute "
        "will not work."
    ),
    "ServiceLookupAttributeError": (
        "GetInstance-style service lookups are not attribute access -- read "
        "help in this payload and use the documented flexicon entry point "
        "instead of dotted lookup on the locator."
    ),
    "WrapperInternalError": (
        "the failure is inside flexicon's wrapper, not your script's "
        "receiver type -- read help and raising_frame; do not cast or rename "
        "the user variable in a loop."    ),
    "recipe_not_found": (
        # unified-recipes FR-024: the rejection already carries recipe_id,
        # closest_matches, and hint -- do not guess a new id.
        "read closest_matches in this payload (or call "
        "flextools_list_recipes with query=...) and resubmit with a real "
        "recipe_id from that list."
    ),
    "refresh_failed": (
        # flextools_refresh_indexes machinery failure (not a per-step skip).
        "the index refresh pipeline crashed before finishing -- read the "
        "error message, fix the environment (paths, FieldWorks/pythonnet for "
        "liblcm), or run the same pipeline locally with "
        "`python -m flextoolsmcp.refresh` for a full traceback. Retrying "
        "identical args without fixing the root cause will not help."    ),
    "subprocess_execution_error": (
        "the runner failed before or outside the script body (spawn, temp file, "
        "or subprocess wrapper) -- read stderr and traceback in this payload and "
        "fix the environment or script setup; resubmitting unchanged code will "
        "fail the same way."    ),
    "ReportedError": (
        # Issue #28 / docs/SHARED-MODE.md: report.Error() fails the run even
        # when most work succeeded -- blind retries duplicate creates/appends.
        "the script called report.Error() -- read summary.error_count vs "
        "summary.total_messages and messages[] to see how much actually "
        "failed. Do not re-run the same script if it creates or appends "
        "(Create*, Add*); only idempotent setters (SetGloss, SetLexemeForm, "
        "and similar) are safe to retry as-is. Otherwise fix or narrow the "
        "run to the items that failed."    ),
    "undefined_variables": (
        "a name is used but never defined or imported -- read "
        "undefined_vars in the rejection. Do not invent MCP-internal names "
        "(session, api_index, etc.); use project/report/modifyAllowed and "
        "import Operations classes from flexicon (`from flexicon import "
        "LexEntryOperations`, etc.)."
    ),
    "missing_imports": (
        "add the Operations import the rejection names at the top of the "
        "script (`from flexicon import <Name>Operations` for flexicon mode). "
        "Do not retry the same body without that import -- the gate will not "
        "change its mind."
    ),
    "wrong_library_imports": (
        "the script imports from the wrong library for this session's "
        "api_mode -- read affected_symbols and re-import those names from "
        "flexicon (not flexlibs) when api_mode is flexicon. Switching "
        "api_mode is rarely the fix; fix the imports instead."
    ),
    # run_module runner / subprocess infrastructure (error_type keys, #28).
    "Timeout": (
        "the subprocess hit its time limit -- narrow the work (smaller batches, "
        "fewer full-corpus GetAll loops) or raise timeout_seconds on the next "
        "call; resubmitting the same heavy script will time out again."
    ),
    "TimeoutExpired": (
        "the subprocess hit its time limit -- narrow the work or raise "
        "timeout_seconds; identical resubmits will keep timing out."
    ),
    "JSONDecodeError": (
        "the runner could not parse the script's result JSON -- read raw_output "
        "and stderr in this payload and fix the script so it emits a valid "
        "===FLEXTOOLS_RESULT_JSON=== block via report/Result, not stray prints."
    ),
    "NoResultMarker": (
        "the script finished without the ===FLEXTOOLS_RESULT_JSON=== marker -- "
        "read raw_output and stderr; use report.Info/Result and do not exit "
        "before the runner captures output."
    ),
    "ProjectOpenError": (
        "FieldWorks could not open the project -- read the error text, verify "
        "project_name, and check for a lock from another process; "
        "flextools_list_projects or flextools_start can confirm the name."
    ),
    "ScanModuleImportError": (
        "the scan harness could not import the requested module path -- fix "
        "MODULE_IMPORT_PATH or the module's syntax; this is separate from "
        "flexicon Operations imports."
    ),
    "ScanFunctionNotFound": (
        "the scan module loaded but has no such function -- pass the correct "
        "FUNCTION_NAME or define it on the module before retrying."
    ),
}

def _assistance_message_for_error(
    error_code: Optional[str],
    count: int = 5,
    oscillating: bool = False,
) -> str:
    """Compose a human-readable assistance message for a detected retry pattern.

    Pulls a tailored hint from _ASSISTANCE_HINTS_BY_ERROR_CODE; falls back to
    a generic prompt for unknown error codes.
    """
    hint = _ASSISTANCE_HINTS_BY_ERROR_CODE.get(
        error_code or "",
        "the same error keeps firing. Stop iterating: call "
        "flextools_find_examples for a worked pattern, or "
        "flextools_search_by_capability to discover the right API."
    )
    if oscillating:
        prefix = (
            f"You've alternated between two code shapes {count} times and "
            f"all of them failed with {error_code!r}: "
        )
    else:
        prefix = f"You've hit {error_code!r} {count} times in a row: "
    return prefix + hint


@dataclass
class OperationRecord:
    """Records details of a single operation for history."""
    timestamp: datetime
    tool: str                    # tool name, currently always 'run_module'
    args_summary: str           # Human-readable summary of tool arguments
    script_code: str            # Full script code that was executed
    script_output: str          # Captured stdout/stderr from execution
    success: bool               # Whether operation succeeded
    project: str = ""           # Project name at execution time
    extracted_details: Dict[str, Any] = field(default_factory=dict)  # Parsed from output


@dataclass
class SessionState:
    """Tracks session-wide settings to ensure consistency across tool calls.

    Set by the 'start' tool and respected by all other tools unless overridden.
    Also tracks operation history (Feature 3).
    """
    session_id: str = ""                   # Session ID (uuid4 hex, stamped on configure())
    api_mode: str = "flexicon"            # API mode: flexicon, flexlibs_stable, liblcm
    output_type: str = "auto"              # Output type: auto, operation, module
    project_name: str = ""                 # FLEx project name (empty = prompt user)
    # Issue #174: set when a call re-points an already-set session project;
    # consumed once into the next tool response envelope.
    project_adopted_notice: Optional[Dict[str, Any]] = None
    write_enabled: bool = False            # Write access: False = read-only/dry-run
    # Diagnostic-report feature (spec section 4): verbatim human request text for
    # the current turn, set by flextools_start. run_module falls back to this when
    # its own per-op user_request override is absent. Reset (not inherited) on every
    # configure() call because flextools_start marks a new turn boundary.
    user_request: str = ""
    # Issue #318: per-session_id user_request slots. Concurrent agents share
    # one server process (and one SessionState); each configure() records its
    # turn-level request under its resolved session_id so a later agent's
    # start cannot overwrite an earlier agent's request. run_module resolves
    # its fallback through get_user_request(session_id).
    user_request_by_session: Dict[str, str] = field(default_factory=dict)
    initialized: bool = False
    discovered_apis: set = field(default_factory=set)        # APIs discovered via search_by_capability
    validated_apis: set = field(default_factory=set)         # APIs validated via get_object_api
    # Issue #47: auto-discovered entities on read-only runs.  Kept SEPARATE from
    # validated_apis so the write gate (detect_undiscovered_entities reads
    # validated_apis only) never sees auto-granted entities.
    auto_discovered_apis: set = field(default_factory=set)   # Auto-granted on READ-ONLY runs only
    api_versions: dict = field(default_factory=dict)         # Track active API versions: {api_name: version}

    # Feature 3: Session History
    operations_history: List[OperationRecord] = field(default_factory=list)  # Full audit trail

    # Issue #55 (Rung 2): projects for which a pre-write backup has already
    # been taken THIS session. Ensures the backup fires exactly once per
    # (session, project) instead of on every mutating run.
    backed_up_projects: set = field(default_factory=set)

    # Parser-check CP4 (FR-008): projects backed up by FILING this session.
    # A separate key from run_module's `backed_up_projects` above, so a
    # run_module backup taken earlier in the session never satisfies filing.
    filing_backed_up_projects: set = field(default_factory=set)

    # Parser-check CP4 (FR-006, R-08): the mutation plans this session has
    # issued, as {(project, scope_fingerprint_key): {plan_id, issued_at, plan}}.
    # Only the NEWEST plan per key is kept. A confirmed filing request must
    # carry a plan_id found here AND equal to the plan recomputed at confirm
    # time; anything else is a new preview. This is what makes a bare
    # `confirmed=True` -- or one carrying another session's plan_id -- unable
    # to reach filing.
    filing_plans: dict = field(default_factory=dict)

    # Issue #53: count of cold-start auto-initializations performed this
    # session (a READ_ONLY_SAFE tool -- or run_module with an explicit
    # project_name -- called with no prior flextools_start). The happy path
    # is exactly 0 or 1 per conversation. A count > 1 means the session was
    # observed uninitialized MORE THAN ONCE, which -- since nothing in this
    # codebase intentionally resets `initialized` back to False mid-session
    # -- signals the underlying session-loss bug (#10/#42) is biting, not
    # that cold-start tolerance is working as designed. record_auto_init()
    # logs at WARNING starting on the second occurrence; #53 must not mask
    # #10 by silently absorbing repeat auto-inits.
    auto_init_count: int = 0

    def record_auto_init(self) -> int:
        """Record a cold-start auto-initialization and return the new count.

        Call this exactly once per auto-init event (never for an explicit
        flextools_start call). Logs INFO for the first occurrence and
        WARNING for every subsequent one within the same session -- see
        the auto_init_count docstring for why repeats are suspicious.
        """
        self.auto_init_count += 1
        if self.auto_init_count > 1:
            logger.warning(
                f"[AUTO-INIT-REPEAT] Session auto-initialized {self.auto_init_count} "
                f"times this conversation -- this usually means the session was lost "
                f"between calls (see issues #10/#42), not that cold-start tolerance "
                f"is working as designed."
            )
        else:
            logger.info("[AUTO-INIT] Session auto-initialized (flexicon, read-only).")
        return self.auto_init_count

    # Issue #28: Retry-loop / size-oscillation detector. Each entry is
    # (timestamp, error_code, code_size_bytes); only the last 5 ops are
    # retained. error_code is None for successful ops -- a success resets
    # the loop detector (logically: we cleared the bad pattern).
    recent_op_signals: Deque[Tuple[datetime, Optional[str], int]] = field(
        default_factory=lambda: deque(maxlen=5)
    )
    # Issue #334: sha256 of the code submitted by the run_module call in
    # flight (set by begin_submission), and of the last REJECTED submission
    # (cleared by a success). Equal values mean the model resubmitted the
    # exact code that was just rejected.
    current_code_sha256: str = ""
    current_code_size_bytes: int = 0
    last_rejected_code_sha256: str = ""
    last_rejected_error_code: str = ""
    # Snapshot taken by begin_submission: was the code in flight the last
    # rejected code, and what was it rejected with? Taken at submission time
    # so a mid-preflight success signal (casting warn-only) cannot erase it.
    current_is_identical_resubmit: bool = False
    current_previous_error_code: str = ""
    # Issue #335: consecutive run_module failures that shared one user_intent
    # (normalized intent, count). The 2nd such failure points at the closest
    # library recipes; a success or a different intent restarts the streak.
    intent_failure_streak: Tuple[str, int] = ("", 0)

    def reset(self) -> None:
        """Reset all session fields to defaults without replacing the object.

        Every module that imported ``session_state`` at load time keeps the
        same object identity; only field values change. Used by
        ``kernel.reset_session()`` for test isolation.
        """
        fresh = SessionState()
        for f in fields(self):
            setattr(self, f.name, getattr(fresh, f.name))
        _reset_session_scoped_state()
        logger.info("Session state reset to defaults")

    def configure(self, **kwargs) -> None:
        """Configure session settings (called by start tool).

        Session identity rules (issue #42 + P0 fix):

        A new session boundary is crossed -- and discovery state wiped -- only
        when ONE of the following is true:
          (a) An explicit ``session_id`` kwarg is passed AND it differs from
              the currently stored session_id.
          (b) ``project_name`` kwarg is passed and is non-empty AND it differs
              from the currently stored project_name (project change).
          (c) ``new_session=True`` is passed as an explicit override signal.

        In all other cases (including the production re-start path where
        admin.py calls configure() with NO session_id kwarg for the SAME
        project) this is treated as a *continuation* of the current session
        and discovery state is preserved.

        A uuid4 fallback is used ONLY for the genuine first-configure case
        where no session identity anchor exists yet (self.session_id is empty
        and no kwarg provides one).

        Within the same session discovery is preserved -- the count==1
        requirement for auto-discovered entities (#47) depends on this.
        """
        explicit_session_id = kwargs.pop("session_id", None)
        new_session_flag = kwargs.pop("new_session", False)
        incoming_project = kwargs.get("project_name", None)

        # Detect which kind of session boundary we have.
        if explicit_session_id is not None:
            # Caller supplied an explicit token (test path or future callers).
            incoming_session_id = explicit_session_id
            is_new_session = (incoming_session_id != self.session_id)
        elif new_session_flag:
            # Explicit override signal -- always a new session.
            incoming_session_id = uuid.uuid4().hex
            is_new_session = True
        elif not self.session_id:
            # First configure ever -- mint a uuid anchored to project if given.
            anchor = incoming_project or uuid.uuid4().hex
            incoming_session_id = f"auto-{anchor[:32]}"
            is_new_session = True
        elif (
            incoming_project
            and incoming_project != self.project_name
        ):
            # Project changed -- this IS a new logical session.
            incoming_session_id = f"auto-{incoming_project[:32]}"
            is_new_session = True
        else:
            # No session_id kwarg, same project (or no project yet) --
            # continue current session; do NOT mint a new uuid.
            incoming_session_id = self.session_id
            is_new_session = False

        if is_new_session:
            logger.info(
                f"New session detected (old={self.session_id!r} -> new={incoming_session_id!r}); "
                f"clearing discovery state."
            )
            self.clear_discovered_apis()
            _reset_session_scoped_state()
        self.session_id = incoming_session_id

        # Warn on unrecognised kwargs to surface typos (e.g. write_enbled=True).
        _known_kwargs = {
            "api_mode", "output_type", "project_name", "write_enabled",
            "api_versions", "user_request",
        }
        _unknown = set(kwargs) - _known_kwargs
        if _unknown:
            logger.warning(
                f"configure() received unrecognised kwargs (possible typo?): "
                f"{sorted(_unknown)!r} -- ignored."
            )

        if "api_mode" in kwargs:
            self.api_mode = kwargs["api_mode"]
        if "output_type" in kwargs:
            self.output_type = kwargs["output_type"]
        if "project_name" in kwargs:
            self.project_name = kwargs["project_name"]
        if "write_enabled" in kwargs:
            self.write_enabled = kwargs["write_enabled"]
        if "api_versions" in kwargs:
            self.api_versions = kwargs["api_versions"]
        if "user_request" in kwargs:
            # Turn-level field: always reset to whatever this configure() call
            # provided (including ""), never inherited from the prior turn.
            # Issue #318: also filed under this configure()'s session_id so
            # concurrent agents keep their own turn-level request.
            self.user_request = kwargs["user_request"] or ""
            self.user_request_by_session[incoming_session_id] = self.user_request
        self.initialized = True
        mode_info = f"mode={self.api_mode}, output={self.output_type}"
        mode_info += f", project={self.project_name or '(prompt)'}"
        mode_info += f", write={self.write_enabled}"
        mode_info += f", session_id={self.session_id[:8]}..."
        if self.api_versions:
            parts: List[str] = []
            for lib, status in sorted(self.api_versions.items()):
                if isinstance(status, dict):
                    parts.append(
                        f"{lib} installed={status.get('installed') or '?'} "
                        f"index={status.get('index_loaded') or '?'} "
                        f"match={status.get('match', '?')}"
                    )
                else:
                    parts.append(f"{lib}={status}")
            mode_info += f", versions={{{'; '.join(parts)}}}"
        logger.info(f"Session configured: {mode_info}")

    def record_discovered_api(self, entity: str, method: str) -> None:
        """Record an API that was discovered via get_object_api or search_by_capability."""
        api_key = f"{entity}.{method}" if entity else method
        self.discovered_apis.add(api_key)

    def get_discovered_apis(self) -> set:
        """Get the set of discovered API methods."""
        return self.discovered_apis

    def was_api_discovered(self, entity: str, method: str) -> bool:
        """Check if a specific API was discovered."""
        api_key = f"{entity}.{method}" if entity else method
        # Also check just the method name for flexibility
        return api_key in self.discovered_apis or method in self.discovered_apis

    def clear_discovered_apis(self) -> None:
        """Clear discovered APIs (for new session boundary).

        Called from configure() when a new session_id is detected. Also clears
        auto_discovered_apis (#47) because auto-grants are session-scoped.
        """
        self.discovered_apis = set()
        self.validated_apis = set()
        self.auto_discovered_apis = set()
        # Issue #55 (Rung 2): a new session boundary means "no backup taken
        # yet" for any project -- the prior session's backup is still on disk,
        # but this session hasn't verified it applies to the current state.
        self.backed_up_projects = set()
        # CP4: the same boundary retires filing's backups and issued plans. A
        # plan issued in an earlier session cannot be confirmed in this one.
        self.filing_backed_up_projects = set()
        self.filing_plans = {}

    def record_validated_api(self, entity: str) -> None:
        """Record an API that was validated via get_object_api."""
        self.validated_apis.add(entity)

    # --- Issue #47: auto-discovery set (read-only runs only) ---

    def record_auto_discovered_api(self, entity: str) -> None:
        """Record an entity auto-discovered on a READ-ONLY run.

        Kept SEPARATE from validated_apis so the write gate continues to
        re-trigger for these entities on the first WRITE run.
        """
        self.auto_discovered_apis.add(entity)

    def was_auto_discovered(self, entity: str) -> bool:
        """Return True if entity was already auto-discovered this session."""
        return entity in self.auto_discovered_apis

    def get_unvalidated_apis(self) -> set:
        """Get APIs discovered but not yet validated via get_object_api."""
        return self.discovered_apis - self.validated_apis

    def get_mode(self) -> str:
        """Get the current session API mode."""
        return self.api_mode

    def get_output_type(self) -> str:
        """Get the current session output type."""
        return self.output_type

    def get_project(self) -> str:
        """Get the current session project name (empty if not set)."""
        return self.project_name

    def is_write_enabled(self) -> bool:
        """Get whether write access is enabled for the session."""
        return self.write_enabled

    def get_user_request(self, session_id: Optional[str] = None) -> str:
        """Get the turn-level verbatim user_request set by flextools_start.

        Diagnostic-report feature (spec section 4). Issue #318: when
        concurrent agents share this process, the caller passes the
        session_id its flextools_start call used and gets that agent's own
        request back; a session with no recorded request (or no session_id
        given) falls back to the scalar turn-level value, preserving the
        single-agent behavior. Empty string if never set or if the current
        turn's flextools_start call omitted it.
        """
        key = session_id or self.session_id
        if key and key in self.user_request_by_session:
            return self.user_request_by_session[key]
        return self.user_request

    # --- Issue #55 (Rung 2): per-(session, project) backup tracking ---

    def was_backed_up(self, project_name: str) -> bool:
        """Return True if a pre-write backup already ran this session for project_name."""
        return project_name in self.backed_up_projects

    def record_backup(self, project_name: str) -> None:
        """Mark project_name as backed-up for the remainder of this session."""
        self.backed_up_projects.add(project_name)

    # --- Parser-check CP4: issued filing plans (FR-006, R-08) ---

    def issue_filing_plan(self, project_name: str, scope_key: str, plan_id: str,
                          plan: dict, issued_at: str) -> None:
        """Record the newest plan issued for (project, scope). Replaces older."""
        self.filing_plans[(project_name, scope_key)] = {
            "plan_id": plan_id, "issued_at": issued_at, "plan": plan,
        }

    def issued_filing_plan(self, project_name: str, scope_key: str) -> Optional[dict]:
        """The newest plan issued for (project, scope) this session, or None."""
        return self.filing_plans.get((project_name, scope_key))

    def summary(self) -> dict:
        """Return session state summary for tool responses."""
        result = {
            "session_id": self.session_id,
            "api_mode": self.api_mode,
            "output_type": self.output_type,
            "project_name": self.project_name or "(not set)",
            "write_enabled": self.write_enabled,
            "initialized": self.initialized,
            "discovered_api_count": len(self.discovered_apis),
        }
        if self.api_versions:
            result["api_versions"] = self.api_versions
        return result

    # ===== Feature 3: Session History =====

    @staticmethod
    def _extract_operation_details(script_output: str) -> Dict[str, Any]:
        """Parse script output to extract operation details.

        Looks for patterns like:
        - "[OK] Created entry 'water' (hvo=12345)"
        - "[OK] Updated sense 1 of 'water'"
        - "[OK] Deleted entry with hvo=12345"

        Args:
            script_output: Captured stdout from script execution

        Returns:
            Dictionary with extracted details (operation_type, entity_name, hvo, etc.)
        """
        details = {}

        # Use pre-compiled patterns (module-level constants, 5-10x faster)
        match = _STATUS_PATTERN.search(script_output)
        if match:
            details["status"] = match.group(1)
            details["message"] = match.group(2).strip()

        # Try to detect Create/Update/Delete from message
        message = details.get("message", "").lower()
        if "creat" in message:
            details["operation_type"] = "CREATE"
        elif "updat" in message or "modif" in message or "chang" in message:
            details["operation_type"] = "UPDATE"
        elif "delet" in message or "remov" in message:
            details["operation_type"] = "DELETE"
        else:
            details["operation_type"] = "READ"

        # Extract entity name from quotes (using pre-compiled pattern)
        name_match = _NAME_PATTERN.search(details.get("message", ""))
        if name_match:
            details["entity_name"] = name_match.group(1)

        # Extract hvo (handle value, FLEx unique ID) (using pre-compiled pattern)
        hvo_match = _HVO_PATTERN.search(details.get("message", ""))
        if hvo_match:
            details["hvo"] = int(hvo_match.group(1))

        return details

    def get_history_summary(self) -> dict:
        """Get a summary of the operation history for the session.

        Returns:
            Dictionary with history stats (totals by operation type).
        """
        # Single-pass iteration: count operation types in O(n) instead of O(4n)
        create_count = update_count = delete_count = 0
        for op in self.operations_history:
            op_type = op.extracted_details.get("operation_type")
            if op_type == "CREATE":
                create_count += 1
            elif op_type == "UPDATE":
                update_count += 1
            elif op_type == "DELETE":
                delete_count += 1

        return {
            "total_operations": len(self.operations_history),
            "create_count": create_count,
            "update_count": update_count,
            "delete_count": delete_count,
        }

    # ===== Issue #28: Retry-loop / size-oscillation detection =====

    def record_op_signal(
        self,
        error_code: Optional[str],
        code_size_bytes: int,
        timestamp: Optional[datetime] = None,
    ) -> None:
        """Append a one-tuple signal for the retry-loop detector.

        Call this AFTER every run_module attempt (success OR failure):
          - On failure: pass the rejection or runtime error_code.
          - On success: pass error_code=None, which acts as a reset for the
            detector (a working op breaks the pattern by definition).

        Maintaining a fixed-size deque keeps the per-session footprint
        bounded at maxlen=5 entries.
        """
        self.recent_op_signals.append(
            (timestamp or datetime.now(), error_code, code_size_bytes)
        )
        if error_code is None:
            # A success breaks an identical-resubmit streak too (#334).
            self.last_rejected_code_sha256 = ""
            self.last_rejected_error_code = ""

    def reset_op_signals(self) -> None:
        """Drop all retry-loop signals (e.g., after a successful op)."""
        self.recent_op_signals.clear()
        self.last_rejected_code_sha256 = ""
        self.last_rejected_error_code = ""
        self.intent_failure_streak = ("", 0)

    # ===== Issue #334: identical-resubmit detection =====

    def begin_submission(self, code_sha256: str, code_size_bytes: int = 0) -> None:
        """Note the sha256 of the code a run_module call is about to check,
        and whether it is byte-identical to the last rejected submission."""
        self.current_code_sha256 = code_sha256 or ""
        self.current_code_size_bytes = code_size_bytes
        self.current_is_identical_resubmit = bool(self.current_code_sha256) and (
            self.current_code_sha256 == self.last_rejected_code_sha256
        )
        self.current_previous_error_code = (
            self.last_rejected_error_code if self.current_is_identical_resubmit else ""
        )

    def is_identical_resubmit(self) -> bool:
        """True when the code in flight is byte-identical to the last rejected one."""
        return self.current_is_identical_resubmit

    def _identical_resubmit_pattern(self, error_code: Optional[str]) -> Dict[str, Any]:
        previous = self.current_previous_error_code or error_code
        return {
            "pattern_detected": "identical_resubmit",
            "message": (
                f"This is the same code (sha256 {self.current_code_sha256[:12]}) "
                f"that was just rejected with {previous!r}. Resubmitting it "
                "unchanged gets the same answer: " + _ASSISTANCE_HINTS_BY_ERROR_CODE.get(
                    error_code or "",
                    "change the code as the rejection describes before "
                    "resubmitting.",
                )
            ),
            "error_code": error_code,
            "identical_resubmit": True,
            "previous_error_code": previous,
        }

    def record_failure_and_detect(
        self, error_code: Optional[str], code_size_bytes: int
    ) -> Optional[Dict[str, Any]]:
        """Record a failed op's signal and return the assistance pattern, if any.

        The single entry point _attach_assistance_if_loop uses (issue #28),
        extended for issue #334: the loop detector needs 5 failures in a row,
        so a model resubmitting the SAME code 2-4 times never got help. An
        identical resubmit of a just-rejected submission now fires on the
        first repeat. The 5-in-a-row patterns still win when they also match
        (they carry the stronger "stop iterating" message).
        """
        # Only call it an identical resubmit when it got the SAME answer.
        # Identical code can legitimately pass this time: a gate satisfied by
        # recorded state (#340 inline discovery) or by a different argument
        # (skip_module_check, write_enabled, confirmed). Then the "same answer"
        # message would be false.
        if error_code == "project_busy":
            # Not a fault in the script (project-access-queue D5): another
            # request holds the project. Never counts towards the detector.
            return None
        identical = self.is_identical_resubmit() and (
            (error_code or "") == self.current_previous_error_code
        )
        self.record_op_signal(error_code=error_code, code_size_bytes=code_size_bytes)
        pattern = self.detect_retry_loop_pattern()
        if pattern is None and identical:
            pattern = self._identical_resubmit_pattern(error_code)
        elif pattern is not None and identical:
            pattern["identical_resubmit"] = True
        if self.current_code_sha256:
            self.last_rejected_code_sha256 = self.current_code_sha256
            self.last_rejected_error_code = error_code or ""
        return pattern

    def preview_failure_pattern(
        self, error_code: Optional[str], code_size_bytes: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """What record_failure_and_detect WOULD return, without mutating state.

        Lets the JSONL close (written before the response is wrapped) record a
        truthful ``assistance_triggered`` (issue #334: it was hardcoded False).
        """
        saved_signals = deque(self.recent_op_signals, maxlen=self.recent_op_signals.maxlen)
        saved_sha = self.last_rejected_code_sha256
        saved_code = self.last_rejected_error_code
        if code_size_bytes is None:
            code_size_bytes = self.current_code_size_bytes
        try:
            return self.record_failure_and_detect(error_code, code_size_bytes)
        finally:
            self.recent_op_signals = saved_signals
            self.last_rejected_code_sha256 = saved_sha
            self.last_rejected_error_code = saved_code

    def record_intent_failure(self, user_intent: Optional[str]) -> int:
        """Count a failed run against its user_intent (issue #335).

        Returns how many consecutive failures share this intent, 0 when the
        run had no intent (which also ends any streak).
        """
        key = " ".join((user_intent or "").lower().split())
        if not key:
            self.intent_failure_streak = ("", 0)
            return 0
        prev_key, prev_count = self.intent_failure_streak
        count = prev_count + 1 if key == prev_key else 1
        self.intent_failure_streak = (key, count)
        return count

    def detect_retry_loop_pattern(self) -> Optional[Dict[str, Any]]:
        """Inspect the last 5 op signals for stuck-in-a-loop patterns.

        Two patterns trigger detection:

        1. ``same_error_retry_loop``: 4+ consecutive ops with identical
           non-None ``error_code`` within a 5-minute window. The LLM is
           hammering the same failure mode.

        2. ``size_oscillation``: 4 consecutive ops with code_size deltas
           alternating sign (up/down/up/down or down/up/down/up) and all
           4 prior + current failing. The LLM is bouncing between two
           shapes hoping one will work.

        Returns the detected pattern dict (with ``pattern_detected`` and a
        tailored ``message``) or None if no pattern matches. Caller is
        responsible for surfacing the result; this function never mutates
        state.
        """
        signals = list(self.recent_op_signals)
        # Need at least 5 entries to evaluate "4 prior + current".
        if len(signals) < 5:
            return None

        last5 = signals[-5:]
        # All five must be failures for either pattern to fire.
        if any(s[1] is None for s in last5):
            return None

        # --- Pattern 1: same error 4+ times in <5min ---
        error_codes = [s[1] for s in last5]
        if all(ec == error_codes[-1] for ec in error_codes):
            time_span = (last5[-1][0] - last5[0][0]).total_seconds()
            if time_span < 300:  # 5 minutes
                return {
                    "pattern_detected": "same_error_retry_loop",
                    "message": _assistance_message_for_error(error_codes[-1], count=5),
                    "error_code": error_codes[-1],
                    "occurrences": 5,
                    "window_seconds": int(time_span),
                }

        # --- Pattern 2: size oscillation across 5 consecutive failures ---
        sizes = [s[2] for s in last5]
        deltas = [sizes[i + 1] - sizes[i] for i in range(4)]
        # Need all deltas non-zero and alternating in sign.
        if all(d != 0 for d in deltas):
            signs = [1 if d > 0 else -1 for d in deltas]
            if signs == [1, -1, 1, -1] or signs == [-1, 1, -1, 1]:
                return {
                    "pattern_detected": "size_oscillation",
                    "message": _assistance_message_for_error(
                        error_codes[-1], count=5, oscillating=True
                    ),
                    "error_code": error_codes[-1],
                    "code_sizes": sizes,
                }

        return None

    def export_history(self) -> List[Dict[str, Any]]:
        """Export full operation history as list of dictionaries.

        Useful for get_session_history tool response.

        Returns:
            List of operation records with all details.
        """
        return [
            {
                "timestamp": op.timestamp.isoformat(),
                "tool": op.tool,
                "args_summary": op.args_summary,
                "success": op.success,
                "project": op.project,
                "extracted_details": op.extracted_details,
            }
            for op in self.operations_history
        ]


# Collapse legacy/packaged spellings as soon as this module finishes loading,
# so a later ``server.session`` import cannot create a second SessionState class
# before kernel's registrar runs (#172 / #10).
_alias_dual_path_modules(
    ("flextoolsmcp.server.session", "server.session"),
    ("flextoolsmcp.server._dual_path", "server._dual_path"),
)
