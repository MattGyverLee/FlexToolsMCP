#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Execution handler functions for FlexToolsMCP.

These handlers manage module and operation execution:
- start_module: Interactive wizard to create FlexTools modules
- run_module: Execute code against a FieldWorks project. Accepts both
  lightweight ad-hoc snippets (bare code, no Main) and full FlexTools
  modules (Main + docs + FlexToolsModule binding) in the same `code`
  parameter. The earlier separate run_operation tool was consolidated
  into this one.
- get_operation_logs: View execution logs and pattern recommendations
"""

import contextlib
import contextvars
import json
import sys
import tempfile
import os
import ast
import hashlib
import heapq
import time
import itertools
from typing import Callable, List, Dict, Any, Tuple, Optional, Sequence
from mcp.types import TextContent

from ._import_helper import (
    safe_import_kernel_deps,
    safe_import_session_state,
    safe_import_logging_helpers,
)

# Import async subprocess helper with fallback
try:
    from ..subprocess_helpers import run_script_async
except (ImportError, ValueError) as first_exc:
    try:
        from server.subprocess_helpers import run_script_async

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Issue #369 Phase 3: elapsed-time progress heartbeat for long subprocess
# waits (no-op unless the request supplied a progressToken).
try:
    from ..progress import progress_heartbeat
except (ImportError, ValueError) as first_exc:
    try:
        from server.progress import progress_heartbeat

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Project access queue (#499): the per-project turn, the LCM mutex wait and the
# detach code embedded in read runners.
try:
    from .. import project_queue, project_turn, runner_detach
except (ImportError, ValueError) as first_exc:
    try:
        from server import project_queue, project_turn, runner_detach

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Issue #302: teardown AbandonedMutexException recovery. The same source is
# embedded into the generated runner scripts, so it is stdlib-only.
from .teardown_recovery import (
    RUNNER_HELPER_SOURCE as TEARDOWN_HELPER_SOURCE,
    teardown_next_steps,
)
# Issue #498 follow-up: runner output reporting, tolerant stdout parsing and
# payload normalising. Runner-side parts are embedded in the generated script,
# so the module is stdlib-only (same pattern as teardown_recovery).
from .runner_output import (
    RUNNER_HELPER_SOURCE as OUTPUT_HELPER_SOURCE,
    apply_write_status,
    has_result_marker,
    normalise_execution_result,
    parse_commit_status,
    parse_runner_result,
    parse_user_result,
    parse_user_result_ex,
    salvage_execution_result,
    writes_committed_steps,
)

# Import kernel dependencies with fallback
json_response, session_state, get_log_dir, get_api_index = safe_import_kernel_deps()
_, get_operations_logger = safe_import_logging_helpers()
SessionState = safe_import_session_state()

try:
    from ..kernel import (
        get_pattern_tracker,
        get_project_write_lock,
        should_skip_discovery_gates,
    )
except (ImportError, ValueError) as first_exc:
    try:
        from server.kernel import (
            get_pattern_tracker,
            get_project_write_lock,
            should_skip_discovery_gates,
        )

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Local recipe store (unified-recipes US2): persist whole successful snippets.
try:
    from .. import local_recipes
except (ImportError, ValueError) as first_exc:
    try:
        from server import local_recipes

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
try:
    from ..constants import EXECUTION_API_MODE
except (ImportError, ValueError) as first_exc:
    try:
        from server.constants import EXECUTION_API_MODE

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Import validators with fallback
try:
    from ..validators import (
        detect_polymorphic_error, detect_flexicon_internal_attribute_error,
        detect_class_id_constant_error, detect_non_castable_attribute_error,
        detect_unknown_attribute_error, detect_unknown_import_error,
        detect_not_iterable_error,
        extract_python_did_you_mean,
        detect_overload_resolution_error,
        build_writeability_payload, build_write_certification_payload,
        compute_is_mutating_script,
    )
except (ImportError, ValueError) as first_exc:
    try:
        from server.validators import (
            detect_polymorphic_error, detect_flexicon_internal_attribute_error,
            detect_class_id_constant_error, detect_non_castable_attribute_error,
            detect_unknown_attribute_error, detect_unknown_import_error,
            detect_not_iterable_error,
            extract_python_did_you_mean,
            detect_overload_resolution_error,
            build_writeability_payload, build_write_certification_payload,
            compute_is_mutating_script,
        )

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# The write ladder's shared rungs (parser-check CP4, R-07): the access gate,
# the backup intent and the backup itself, extracted from handle_run_module
# so filing walks the same code. Reached as module attributes so the leaves
# stay patchable. The peer caveat (issue #93 CP4 T4.2) moved with them.
try:
    from .. import write_ladder
    from ..write_ladder import PEER_BACKUP_CAVEAT as _PEER_BACKUP_CAVEAT
except (ImportError, ValueError) as first_exc:
    try:
        from server import write_ladder
        from server.write_ladder import PEER_BACKUP_CAVEAT as _PEER_BACKUP_CAVEAT

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Writing-system / custom-field changes refused while FieldWorks holds the
# project (specs/_archive/exclusive-access-gate).
try:
    from .. import exclusive_access
except (ImportError, ValueError) as first_exc:
    try:
        from server import exclusive_access

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Issue #55 (Rung 2): automatic pre-write backup.
try:
    from ..backup import perform_pre_write_backup
except (ImportError, ValueError) as first_exc:
    try:
        from server.backup import perform_pre_write_backup

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Import response utilities and HeadlessReport with fallback
try:
    from ...response_utils import build_response_with_context, error_response
except (ImportError, ValueError) as first_exc:  # noqa: F841
    try:
        from response_utils import build_response_with_context, error_response
    except (ImportError, ValueError) as second_exc:
        try:
            from server.response_utils import build_response_with_context, error_response
        except (ImportError, ValueError) as third_exc:
            second_exc.__cause__ = first_exc  # preserve first tier in chain
            raise third_exc from second_exc

# Shared preflight module (ADR-0001): the one gate chain. run_module and
# validate_only call it; nothing here re-binds its helpers.
from ..preflight import (
    HostProbe,
    LiveHost,
    PreflightEnv,
    PreflightRequest,
    ReadOnlySession,
    RM_WARNING_ORDER,
    apply_session_updates,
    helpers as _pf_helpers,
    preflight,
)

# Import response field constants
from ..response_keys import (
    KEY_STATUS, KEY_MESSAGE, KEY_NEEDS_INPUT, KEY_COMPLETE,
    KEY_QUESTIONS, KEY_PROVIDED,
    KEY_TEMPLATE, KEY_NEXT_STEPS,
    KEY_AUTO_FIXES_APPLIED, KEY_AUTO_FIX_NOTE,
    KEY_AUTO_DISCOVERED, KEY_INLINE_DISCOVERY, KEY_DISCOVERY_NOTE,
    KEY_DIAGNOSTIC_REPORT,
    KEY_DISCOVERY_REDIRECT, KEY_CAPABILITY_SUGGESTIONS, KEY_EXECUTED,
    KEY_CLOSEST_RECIPES, KEY_RECIPE_HINT,
)


def _finalize_run_module_response(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Stamp TOOL-CONTRACT envelope keys on run_module JSON payloads (issue #119).

    Preflight rejections already go through ``error_response`` / discovery
    redirects through ``build_response_with_context``; the subprocess execution
    path returned the raw runner dict without ``_contract`` or ``status``.
    """
    if KEY_STATUS not in payload:
        if payload.get("success") is False:
            payload[KEY_STATUS] = "error"
        else:
            payload[KEY_STATUS] = "ok"
    # Issue #335: non-blocking pointer at a library recipe that matches this
    # run's user_intent when the submitted code is not from it.
    hint = (_RUN_RECIPE_CONTEXT.get() or {}).get("recipe_hint")
    if hint and KEY_RECIPE_HINT not in payload:
        payload[KEY_RECIPE_HINT] = hint
    return build_response_with_context(payload, include_session=True)


def build_effect_check_payload(
    execution_result: Dict[str, Any],
    *,
    write_enabled: bool,
    is_mutating_script: bool,
    uncounted_writes: Sequence[Any] = (),
) -> Optional[Dict[str, Any]]:
    """Issue #143: surface silent no-op writes on mutating runs.

    When preflight already classified the script as mutating but LCM recorded
    zero undoable actions, attach an advisory ``effect_check`` block so callers
    can distinguish success-with-no-exception from success-with-no-mutation.

    ``uncounted_writes`` are the script's exclusive-only matches (writing-system
    and custom-field definition changes). LCM keeps those outside the undo
    stack, so for them a zero count is not evidence of a no-op (issue #502).
    """
    if not write_enabled or not execution_result.get("success"):
        return None
    count = execution_result.get("lcm_undoable_action_count")
    if count is None:
        return None
    try:
        count_int = int(count)
    except (TypeError, ValueError):
        return None

    write_cert = execution_result.get("write_certification") or {}
    performs_writes = write_cert.get("performs_writes")

    if is_mutating_script and count_int == 0 and uncounted_writes:
        calls = ", ".join(dict.fromkeys(
            f"{m.call} (line {m.line})" if m.line is not None else m.call
            for m in uncounted_writes
        ))
        return {
            "signal": "lcm_undoable_action_count",
            "lcm_undoable_action_count": 0,
            "verdict": "effect_unconfirmed",
            "note": (
                "The effect of this run could not be confirmed. LCM does not "
                "reliably count writing-system or custom-field definition "
                f"changes as undoable actions, so a count of zero does not mean "
                f"nothing happened: {calls}. Read the changed values back before "
                "re-running. LCM recorded no other change, so check any other "
                "write in the script too."
            ),
        }

    if is_mutating_script and count_int == 0:
        return {
            "signal": "lcm_undoable_action_count",
            "lcm_undoable_action_count": 0,
            "verdict": "no_observable_effect",
            "note": (
                "Preflight classified this run as mutating, but LCM recorded zero "
                "undoable actions. The script reported success without raising, so "
                "a wrapper no-op or wrong collection target may have done nothing."
            ),
        }

    # Issue #280: index gaps can leave performs_writes false while LCM counted
    # real mutations (e.g. MakeFeatStruc thin wrappers).
    if performs_writes is False and count_int > 0:
        return {
            "signal": "lcm_undoable_action_count",
            "lcm_undoable_action_count": count_int,
            "verdict": "certification_underreported",
            "note": (
                "LCM recorded undoable actions, but write_certification reported "
                "performs_writes=false. Treat the run as mutating; refresh indexes "
                "or extend the certifier if this persists."
            ),
        }

    return None


# Issue #46: auto-fix config
try:
    from ...config import config_get, AUTO_FIX_ENABLED_KEY, AUTO_FIX_ENABLED_DEFAULT
except (ImportError, ValueError) as first_exc:
    try:
        from config import config_get, AUTO_FIX_ENABLED_KEY, AUTO_FIX_ENABLED_DEFAULT
    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc

# Issue #55 / #369 Phase 5 (S-P0-1): the write-path safety ladder's
# confirmation and backup rungs are NOT config-controlled for run_module.
# A value persisted through flextools_manage_config (an ungated tool call)
# must never weaken them -- the filing path established this pattern as
# R-08 (require_write_confirmation is disclosed in the filing plan, never
# honoured), and run_module now applies the same ignore-at-read rule:
# confirmation is unconditional, and the backup rung resolves to ON
# unless THIS call explicitly passes backup_before_write=False.
# (config_get itself is still imported above for the issue #46 auto-fix
# knob, which touches no write rung: auto-fix never runs on write runs.)


def _ladder_backup_before_write(args: dict) -> bool:
    """Resolve Rung 2 for a run_module call, S-P0-1-safe.

    The per-call ``backup_before_write`` argument is session-explicit and
    keeps its documented effect; when it is absent the backup is ON and
    the persisted config key is not consulted.
    """
    per_call = args.get("backup_before_write")
    return True if per_call is None else bool(per_call)

# Issue #50: structured JSONL telemetry (one line per op, alongside prose .log)
try:
    from .op_telemetry import _stash_op_start, _write_jsonl_line, compute_jsonl_statistics, stash_merge
except (ImportError, ValueError) as first_exc:
    try:
        from server.handlers.op_telemetry import _stash_op_start, _write_jsonl_line, compute_jsonl_statistics, stash_merge

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Diagnostic-report CP2: precision casting-recurrence signature (deferred
# cycle-2 QC P1). Pure function, no transmission -- see
# server/diagnostic/__init__.py for the no-transmission guard this import
# reaches into (one-way: execution.py -> diagnostic, never the reverse).
try:
    from ..diagnostic.triggers import compute_casting_signature
except (ImportError, ValueError) as first_exc:
    try:
        from server.diagnostic.triggers import compute_casting_signature

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# Diagnostic-report CP3: success-close advisory attach (spec sections 6.2,
# 6.5, 10). One-way dependency (execution.py -> handlers.diagnostic_report),
# fail-open by contract -- see build_advisory_for_success_close()'s docstring.
try:
    from .diagnostic_report import build_advisory_for_success_close
except (ImportError, ValueError) as first_exc:
    try:
        from server.handlers.diagnostic_report import build_advisory_for_success_close

    except (ImportError, ValueError) as second_exc:
        raise second_exc from first_exc
# ============================================================
# Constants (avoid stringly-typed code)
# ============================================================
# Error codes (execution-specific)
ERROR_PROJECT_NAME_REQUIRED = "project_name_required"
ERROR_CASTING_ISSUES = "casting_issues_detected"
ERROR_API_DISCOVERY_REQUIRED = "api_discovery_required"
ERROR_UNDEFINED_VARIABLES = "undefined_variables"
ERROR_MISSING_IMPORTS = "missing_imports"
ERROR_WRONG_LIBRARY = "wrong_library_imports"
ERROR_UNPROTECTED_CODE = "unprotected_code"


def _available_projects_payload() -> Dict[str, Any]:
    """Build the self-healing `available_projects` block for cold run_module
    rejections (project_not_open / project_name_required -- issue #53).

    Uses the SAME safe enumeration flextools_list_projects uses
    (project_discovery.list_projects) -- directory scan + .fwdata existence
    check only, never opens a project or loads the LCM cache. Capped at
    project_discovery.AVAILABLE_PROJECTS_CAP names + a total_count so the model can recover
    in one turn without the payload growing unbounded on large projects
    directories.

    NEVER auto-selects a project -- this is purely informational so the
    caller can choose and pass one to project_name explicitly.

    Delegates to project_discovery.available_projects_payload() so the
    project_not_found payload (issue #311) carries the identical block.
    """
    try:
        from ..project_discovery import available_projects_payload
    except (ImportError, ValueError) as first_exc:
        try:
            from server.project_discovery import available_projects_payload
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc
    return available_projects_payload()


# ---------------------------------------------------------------------------
# Retired: three-tier casting-helper injection ([#163](https://github.com/MattGyverLee/FlexToolsMCP/issues/163)).
#
# Runner-side injection died at commit d3e55d4 (2026-04-07) when the last call to
# `_get_api_mode_imports` was removed. The restore-vs-retire decision is **retire**:
# preflight casting detection, auto-fix rewrite, and runtime polymorphic hints
# already cover the supported path; the helpers swallow errors in ways that
# contradict the write-path safety guarantee.
#
# `_get_api_mode_imports` / `_get_casting_helpers_code` were deleted here. Archaeology:
# `specs/_archive/parser-check-cp2b/reviews/casting-injection-archivist.md`.
#
# `_validate_api_mode` remains for direct probes/tests (#146, #164). It is not
# wired into the runner import seam (`api_mode` is advisory; execution is flexicon-only).
# ---------------------------------------------------------------------------


def _validate_api_mode(api_mode: str) -> Tuple[bool, str]:
    """Validate that the requested API mode libraries are properly installed.

    Args:
        api_mode: One of 'flexlibs_stable', 'flexicon', 'liblcm'

    Returns:
        (is_valid, error_message)
    """
    # Both probes below catch the broad Exception on purpose. flexicon and
    # flexlibs each run FLExGlobals.InitialiseFWGlobals() at import time,
    # which raises a bare Exception ("64bit FieldWorks 9 not found") rather
    # than ImportError when FieldWorks is absent. An installed-but-
    # uninitializable library is exactly the "this mode is unusable here"
    # case this function exists to report, so it must come back as a clean
    # (False, reason) and never as a traceback out of a validation call.
    if api_mode == "flexicon":
        try:
            import flexicon  # type: ignore
        except ImportError as e:
            return False, f"flexicon not found: {e}"
        except Exception as e:  # noqa: BLE001 -- non-ImportError: no FieldWorks
            return False, f"flexicon installed but not initializable: {e}"
        # Issue #146: do not treat version/__version__ as a capability proxy.
        # Old builds can expose version while lacking every token this runner
        # assumes; flexicon.CAPABILITIES is the supported probe surface.
        if getattr(flexicon, "CAPABILITIES", None) is None:
            return False, (
                "flexicon missing CAPABILITIES (upgrade pyflexicon; "
                "version attributes are not a capability probe)"
            )
        return True, ""

    elif api_mode == "flexlibs_stable":
        try:
            import flexlibs  # type: ignore  # noqa: F401  # availability probe
            return True, ""
        except ImportError as e:
            return False, f"flexlibs not found: {e}"
        except Exception as e:  # noqa: BLE001 -- non-ImportError: no FieldWorks
            return False, f"flexlibs installed but not initializable: {e}"

    elif api_mode == "liblcm":
        # LibLCM is optional, validated at runtime
        return True, ""

    return False, f"Unknown API mode: {api_mode}"


# ---------------------------------------------------------------------------
# Operation logging: per-call traceable block in the .log file.
# Each handle_run_module invocation produces a self-contained block bookended
# by `=== Operation #N Start (op-id) ===` / `=== Operation #N End ===` so a
# user pasting a slice of the log can be cross-referenced to the response
# returned to the LLM (which carries the same op_id).
# ---------------------------------------------------------------------------

_op_counter = itertools.count(1)


def _next_op_id() -> Tuple[int, str]:
    """Return (sequence_number, short_id) for the next operation.

    The short id is timestamp-based so it stays unique across server restarts,
    which is important when correlating a .log block with a stale response in
    a bug report. The sequence number is for human-skimmable ordering within
    a single session.
    """
    seq = next(_op_counter)
    # 9-char timestamp suffix (HHMMSS + ms) is short enough to grep, long enough
    # to be unique across the rare same-second double-call.
    ts = time.strftime("%H%M%S") + f"{int(time.time() * 1000) % 1000:03d}"
    return seq, f"op-{ts}-{seq:03d}"


def _code_fingerprint(code: str) -> Dict[str, Any]:
    """Compute a short digest for change-detection between near-identical attempts.

    Returns the first 12 hex chars of SHA256 plus byte/line counts -- enough to
    eyeball "is this the same code with a one-line tweak" across consecutive
    operations without diffing 50-line code blocks.
    """
    raw = code.encode("utf-8", errors="replace")
    digest = hashlib.sha256(raw).hexdigest()[:12]
    return {
        "sha256_short": digest,
        "bytes": len(raw),
        "lines": code.count("\n") + (0 if code.endswith("\n") else 1),
    }


def _classify_code_source(code: str, code_tree: Optional[ast.AST]) -> str:
    """Identify whether `code` is a bare snippet, partial module, or full module.

    Item 8 in the logging plan: when the runner accepts both shapes, the .log
    should record which one it just executed so a "module saves but snippet
    doesn't" issue is visible without re-reading the code.
    """
    if code_tree is None:
        return "unknown"
    if not isinstance(code_tree, ast.Module):
        return "unknown"
    has_main = any(
        isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "Main"
        for n in code_tree.body
    )
    has_binding = any(
        isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "FlexToolsModule" for t in n.targets)
        for n in code_tree.body
    )
    if has_main and has_binding:
        return "full_module"
    if has_main:
        return "partial_module"
    return "bare_snippet"


def _log_operation_start(
    op_id: str,
    seq: int,
    project_name: str,
    write_enabled: bool,
    code: str,
    source_kind: str,
    casting_check: Optional[Dict[str, Any]] = None,
    user_intent: Optional[str] = None,
    user_request: Optional[str] = None,
    session_id: Optional[str] = None,
) -> None:
    """Emit the opening block of a per-operation log entry.

    Logged unconditionally as the *first* thing in handle_run_module so even
    operations rejected by pre-flight validators still appear in the log --
    the user explicitly wants every attempted call to be visible.

    `user_intent` (issue #18) is a one-line paraphrase of the human request,
    supplied by the LLM. We log it (or "(not provided)") so post-mortem
    readers know what the op was TRYING to accomplish without scrolling back
    through the conversation.

    `user_request` (diagnostic-report feature, spec section 4) is the
    VERBATIM human request text -- Claude's compression-free source, not a
    paraphrase. It is optional and, when absent, falls back to `user_intent`
    for both the logged line and the stashed/JSONL value (same "(not
    provided)" idiom already used for user_intent alone).

    `session_id` (issue #62): the stable session-identity anchor from
    `SessionState.configure()`. Stashed alongside the other per-op metadata
    so the JSONL record carries a grouping key that does not change when the
    LLM edits its `user_intent` string mid-session (see
    `op_telemetry.group_records_by_session`).
    """
    logger = get_operations_logger()
    fp = _code_fingerprint(code)
    logger.info(f"=== Operation #{seq} Start ({op_id}) ===")
    logger.info(f"Project:         {project_name}")
    logger.info(f"Write enabled:   {write_enabled}")
    logger.info(f"Source kind:     {source_kind}")
    intent_display = (user_intent or "").strip() or "(not provided)"
    logger.info(f"User intent:     {intent_display}")
    # Effective user_request: explicit value if given, else fall back to
    # user_intent (spec section 4: "absent user_request falls back to
    # user_intent, same as user_intent already falls back to '(not provided)'").
    effective_user_request = (user_request or "").strip() or (user_intent or "").strip()
    request_display = effective_user_request or "(not provided)"
    logger.info(f"User request:    {request_display}")
    logger.info(
        f"Code fingerprint: sha256={fp['sha256_short']} bytes={fp['bytes']} lines={fp['lines']}"
    )

    # Issue #50: stash metadata so the close functions can emit a JSONL line
    # without receiving these fields as extra parameters.  The stash is drained
    # (pop) exactly once, by whichever close function runs first.
    _raw_bytes = code.encode("utf-8", errors="replace")
    _full_sha256 = hashlib.sha256(_raw_bytes).hexdigest()
    _stash_op_start(
        op_id=op_id,
        project=project_name,
        write_enabled=write_enabled,
        source_kind=source_kind,
        user_intent=user_intent,
        user_request=effective_user_request,
        code_sha256=_full_sha256,
        code_bytes=fp["bytes"],
        code_lines=fp["lines"],
        session_id=session_id,
    )

    if casting_check is not None:
        # Reached by no caller today -- all three call sites omit
        # `casting_check` -- but kept because the shape is right and the
        # caller that wants it is a one-line change. What is NOT kept is the
        # injection tier: nothing injects, so nothing may report a tier.
        issues = casting_check.get("casting_issues") or []
        _pf_helpers.log_casting_issues_to_logger(
            logger,
            issues,
            summary=_pf_helpers.casting_summary_detected(len(issues)),
        )

    logger.debug("Code:")
    for code_line in code.split("\n"):
        logger.debug(code_line)


def _classify_message_level(m: Dict[str, Any]) -> str:
    """Return one of "INFO", "WARNING", "ERROR", or "OTHER" for a raw
    runner message dict. Accepts both the string `type` shape and the older
    int `msgType` shape so legacy payloads still classify correctly."""
    INT_TO_LABEL = {0: "INFO", 1: "WARNING", 2: "ERROR", 3: "BLANK"}
    raw = m.get("type", m.get("msgType"))
    if isinstance(raw, int):
        label = INT_TO_LABEL.get(raw, "")
    else:
        label = (raw or "").upper()
    return label if label in ("INFO", "WARNING", "ERROR") else "OTHER"


def _cap_info_messages(
    messages: List[Dict[str, Any]],
    cap: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Cap the number of report.Info entries returned to the LLM (issue #25).

    A single run_module call can emit hundreds of info messages -- 785 in
    one of Dennis's sessions -- which floods the response context with no
    semantic gain. We keep the first ``cap // 2`` info messages and the
    last ``cap // 2`` and drop the middle, leaving a synthetic INFO marker
    in between so the LLM can see how many were elided.

    - Warnings and errors are NEVER capped: they always pass through intact,
      preserving their original positions relative to the surviving infos.
    - Pass ``cap == 0`` to disable the cap (returns ``messages`` unchanged).
    - When the info count is at-or-below ``cap``, messages are returned as-is.

    Returns ``(capped_messages, info_stats)`` where info_stats is::

        {
            "original_info_count": <int>,
            "kept_info_count":     <int>,
            "truncated":           <bool>,
            "cap":                 <int>,
        }

    The caller logs info_stats on the op-Start block and (optionally)
    attaches it to the response payload so the LLM can see whether output
    was trimmed.
    """
    if not messages:
        return messages, {
            "original_info_count": 0,
            "kept_info_count": 0,
            "truncated": False,
            "cap": cap,
        }

    # Index every entry so we can preserve original order on reassembly.
    info_indices = [
        i for i, m in enumerate(messages)
        if _classify_message_level(m) == "INFO"
    ]
    original_info_count = len(info_indices)

    # cap == 0 means "no cap" -- pass through.
    # Likewise when we're already under the cap.
    if cap <= 0 or original_info_count <= cap:
        return messages, {
            "original_info_count": original_info_count,
            "kept_info_count": original_info_count,
            "truncated": False,
            "cap": cap,
        }

    head_count = cap // 2
    tail_count = cap - head_count  # honors odd cap values
    set(info_indices[:head_count])
    set(info_indices[-tail_count:]) if tail_count else set()
    drop_indices = set(info_indices[head_count:-tail_count]) if tail_count \
        else set(info_indices[head_count:])
    dropped_count = len(drop_indices)

    # Truncation marker -- inserted at the position of the first dropped info
    # so its location in the timeline matches reality.
    first_drop_pos = min(drop_indices) if drop_indices else None
    marker = {
        "type": "INFO",
        "message": (
            f"... [{dropped_count} additional info messages truncated; "
            f"pass max_info_messages=0 to disable cap] ..."
        ),
        "ref": None,
    }

    capped: List[Dict[str, Any]] = []
    inserted_marker = False
    for i, m in enumerate(messages):
        if i in drop_indices:
            if not inserted_marker and i == first_drop_pos:
                capped.append(marker)
                inserted_marker = True
            continue
        capped.append(m)

    return capped, {
        "original_info_count": original_info_count,
        "kept_info_count": head_count + tail_count,
        "truncated": True,
        "cap": cap,
    }


def _log_report_messages(messages: List[Dict[str, Any]], include_info: bool) -> None:
    """Spill captured report.* messages into the log.

    User wants: warnings/errors logged always, info logged only on failure
    (to keep success-path .log noise low while preserving debugging context
    when something breaks). The runner's SimpleReporter encodes the level as
    the string "INFO" / "WARNING" / "ERROR" / "BLANK" / "DEBUG" in the `type`
    field; older payloads may use the int "msgType" instead, so we accept both.
    """
    if not messages:
        return
    logger = get_operations_logger()
    INT_TO_LABEL = {0: "INFO", 1: "WARNING", 2: "ERROR", 3: "BLANK"}

    logged_any = False
    for m in messages:
        raw_type = m.get("type", m.get("msgType"))
        if isinstance(raw_type, int):
            label = INT_TO_LABEL.get(raw_type)
        else:
            label = (raw_type or "").upper() or None
        if label not in ("INFO", "WARNING", "ERROR"):
            continue
        if label == "INFO" and not include_info:
            continue
        text = m.get("message", m.get("msg", m.get("text", ""))) or ""
        ref = m.get("ref")
        if not logged_any:
            logger.debug("Report messages:")
            logged_any = True
        suffix = f"  ref={ref}" if ref else ""
        # Route warnings/errors to their matching log levels so the existing
        # errors_only filter in handle_get_operation_logs catches them; INFO
        # replays on failure stay at DEBUG -- they're context, not a fault.
        if label == "ERROR":
            logger.error(f"  report.Error: {text}{suffix}")
        elif label == "WARNING":
            logger.warning(f"  report.Warning: {text}{suffix}")
        else:
            logger.debug(f"  report.Info: {text}{suffix}")




def _require_jsonl_log_dir(log_dir_fn: Optional[Any]) -> Any:
    """Issue #109: refuse silent fallback to the production log directory."""
    if log_dir_fn is None:
        raise TypeError(
            "log_dir_fn is required for JSONL telemetry closes (issue #109). "
            "Pass get_log_dir at production call sites or a tmp-path callable in tests."
        )
    return log_dir_fn

def _log_operation_end_success(
    op_id: str,
    seq: int,
    duration_s: float,
    info_count: int,
    warning_count: int,
    error_count: int,
    messages: Optional[List[Dict[str, Any]]] = None,
    *,
    log_dir_fn: Optional[Any] = None,
) -> None:
    """Close a successful operation block.

    `log_dir_fn` (issue #74): overridable JSONL log-dir resolver, threaded
    through to `_write_jsonl_line` so tests can inject a tmp path instead of
    silently writing synthetic rows into the real `operations.jsonl`. Defaults
    to `None`, which resolves to the module-level `get_log_dir` AT CALL TIME
    (not baked into the signature) so tests that monkeypatch
    `execution.get_log_dir` directly (the pre-existing pattern) keep working
    unchanged alongside tests that pass `log_dir_fn` explicitly.
    """
    log_dir_fn = _require_jsonl_log_dir(log_dir_fn)
    logger = get_operations_logger()
    # Always replay warnings/errors even when overall result was success --
    # report.Warning() doesn't fail the run but the user wants visibility.
    _log_report_messages(messages or [], include_info=False)
    logger.info("[OK] Operation completed successfully")
    logger.info(f"Messages:        {info_count} info, {warning_count} warnings, {error_count} errors")
    logger.info(f"Duration:        {duration_s:.3f}s")
    logger.info(f"=== Operation #{seq} End ({op_id}) ===")

    # Issue #50: emit JSONL line (same code path as prose .log -- cannot diverge)
    _write_jsonl_line(
        op_id=op_id,
        seq=seq,
        outcome="ok",
        duration_s=duration_s,
        error_code=None,
        preflight_gate=None,
        info_count=info_count,
        warning_count=warning_count,
        error_count=error_count,
        assistance_triggered=False,
        log_dir_fn=log_dir_fn,
    )


def _error_message_text(value: Any) -> Optional[str]:
    """Human-readable text of an `error` payload that may be a string or the
    dual-envelope nested error object ({code, message, ...})."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        message = value.get("message")
        return message if isinstance(message, str) else None
    return None


def _log_operation_failure(
    op_id: Optional[str] = None,
    seq: Optional[int] = None,
    duration_s: Optional[float] = None,
    error: Optional[str] = None,
    error_type: Optional[str] = None,
    stderr: Optional[str] = None,
    info_count: int = 0,
    warning_count: int = 0,
    error_count: int = 0,
    messages: Optional[List[Dict[str, Any]]] = None,
    traceback_text: Optional[str] = None,
    polymorphic_hint: Optional[Dict[str, Any]] = None,
    *,
    log_dir_fn: Optional[Any] = None,
    assistance_error_code: Optional[str] = None,
    assistance_code_size_bytes: Optional[int] = None,
) -> None:
    """Emit the [FAIL] / Messages / Operation End block with diagnostic detail.

    `log_dir_fn` (issue #74): overridable JSONL log-dir resolver, see
    `_log_operation_end_success` for rationale (None default, resolved at
    call time so monkeypatching `execution.get_log_dir` still works).

    `assistance_error_code` (issue #334): passed only by the call site whose
    response is then wrapped by `_attach_assistance_if_loop` with that code,
    so the JSONL `assistance_triggered` field previews it truthfully. Left
    None (False) for failures that never get assistance (timeouts etc.).

    On failure we dump *everything* useful for reconstruction:
    - [FAIL] marker, error type, first error line at ERROR (the operation
      genuinely failed; this should surface in standard error filters)
    - polymorphic resolve_property hint at ERROR (it's part of the failure)
    - full traceback at DEBUG (long but only present on failures)
    - stderr tail at DEBUG (subprocess noise)
    - all captured report.* messages including Info (context before the crash)
    - Messages/Duration tally + Operation End marker at INFO (bookkeeping)

    op_id/seq/duration are optional because some early-exception paths in the
    handler don't have them yet -- losing the close marker is still better
    than no log at all.
    """
    log_dir_fn = _require_jsonl_log_dir(log_dir_fn)
    logger = get_operations_logger()
    logger.error("[FAIL] Operation failed")
    if error_type:
        logger.error(f"Error type:      {error_type}")
    if isinstance(error, dict):
        # Dual-envelope refusals (requires_exclusive_access at runtime) nest
        # the message under "error"; log its text like the flat string.
        error = _error_message_text(error)
    if error:
        first_line = error.strip().splitlines()[0] if error.strip() else ""
        if len(first_line) > 500:
            first_line = first_line[:500] + "..."
        logger.error(f"Error:           {first_line}")
    if polymorphic_hint and polymorphic_hint.get("is_polymorphic_error"):
        # Issue #122: preflight is stateless -- identical code resubmitted after
        # a runtime polymorphic miss does NOT gain new casting_issues. Log the
        # actionable hint at ERROR so it survives error-level log filters (#122).
        obj = polymorphic_hint.get("object_type")
        prop = polymorphic_hint.get("property_name")
        guidance = polymorphic_hint.get("help") or polymorphic_hint.get("suggestion")
        if guidance:
            logger.error(
                f"Polymorphic guidance ({obj}.{prop}): {guidance}"
            )
        elif polymorphic_hint.get("rewrite"):
            logger.error(
                f"Polymorphic guidance ({obj}.{prop}): apply rewrite "
                f"{polymorphic_hint.get('rewrite')}"
            )
        else:
            logger.error(
                f"Polymorphic guidance ({obj}.{prop}): cast before accessing "
                f"'{prop}' or call flextools_resolve_property."
            )
    if traceback_text:
        logger.debug("Traceback:")
        for tb_line in traceback_text.rstrip().splitlines():
            logger.debug(f"  {tb_line}")
    if stderr:
        for line in stderr.strip().splitlines()[:20]:
            logger.debug(f"stderr: {line}")
    # On failure, include the info messages too -- they're the context that
    # ran before the break.
    _log_report_messages(messages or [], include_info=True)
    logger.info(f"Messages:        {info_count} info, {warning_count} warnings, {error_count} errors")
    if duration_s is not None:
        logger.info(f"Duration:        {duration_s:.3f}s")
    if seq is not None and op_id is not None:
        logger.info(f"=== Operation #{seq} End ({op_id}) ===")
    else:
        logger.info("=== Operation End ===")

    # Issue #50: emit JSONL line.
    # Timeout is distinguished from generic runtime_fail by error_type:
    #   "Timeout" -> result["timeout"] True path (async runner; #517 removed
    #                the dead subprocess.TimeoutExpired handler)
    # Any other error_type maps to "runtime_fail".
    if op_id is not None and seq is not None:
        _is_timeout = (error_type or "").lower() in ("timeout", "timeoutexpired")
        _outcome = "timeout" if _is_timeout else "runtime_fail"
        _write_jsonl_line(
            op_id=op_id,
            seq=seq,
            outcome=_outcome,
            duration_s=duration_s,
            error_code=error_type or "runtime_error",
            preflight_gate=None,
            info_count=info_count,
            warning_count=warning_count,
            error_count=error_count,
            assistance_triggered=(
                _assistance_preview(assistance_error_code, assistance_code_size_bytes)
                if assistance_error_code else False
            ),
            log_dir_fn=log_dir_fn,
        )


def _log_writeability_reject(
    cert: Dict[str, Any],
    mutating: List[Dict[str, Any]],
) -> None:
    """Emit the per-issue DEBUG breakdown for an `unprotected_writes` reject.

    Mirrors the casting-reject pattern: an INFO summary plus per-issue DEBUG
    lines so the .log captures WHY writeability failed, not just that it did.
    Without this the reject's `detail` field only carries the first 5 method
    names and the actual line numbers / contexts are lost.

    Issue #82: this is DIAGNOSTIC-ONLY -- it describes a rejection the gate has
    already decided. It must never be able to take down the response it is
    describing, so every failure mode degrades the log instead:

    - The three lists it reads have *different* element shapes.
      `mutating_calls` and `unprotected_liblcm_calls` hold dicts, but
      `raw_lcm_patterns` holds plain formatted strings (`"CREATE (Create())"`)
      extended from `detect_cud_operations()["operations"]`. A copy-pasted
      `p.get("line")` over the string list raised AttributeError here and
      replaced the caller's `unprotected_mutations_detected` guidance with a
      bare `'str' object has no attribute 'get'`.
    - The blanket try/except makes that structural: a future shape drift in any
      of the three lists costs a log line, not the tool result.
    - `get_operations_logger()` is `Optional` and returns None before kernel
      init, which was a second latent path to the same symptom (an opaque
      `'NoneType' object has no attribute 'info'` in place of the guidance).
      No logger simply means no diagnostics to write.
    """
    op_logger = get_operations_logger()
    if op_logger is None:
        return
    try:
        unprotected_lcm = cert.get("unprotected_liblcm_calls", []) or []
        raw_lcm = cert.get("raw_lcm_patterns", []) or []
        merged = cert.get("unprotected_mutations")
        total_mutations = (
            len(merged)
            if merged is not None
            else len(mutating) + len(unprotected_lcm)
        )
        op_logger.info(
            f"Preflight writeability: mutating={total_mutations} "
            f"(flexicon={len(mutating)} unprotected_lcm={len(unprotected_lcm)} "
            f"raw_lcm={len(raw_lcm)}) (rejected)"
        )
        if merged:
            for rec in merged[:10]:
                op_logger.debug(
                    f"  writeability: line={rec.get('line')} "
                    f"mutation={rec.get('label')!r} sources={rec.get('sources')}"
                )
        for m in mutating[:10]:
            op_logger.debug(
                f"  writeability: class={m.get('class')} method={m.get('method')} "
                f"source={m.get('source')}"
            )
        for c in unprotected_lcm[:10]:
            op_logger.debug(
                f"  writeability: line={c.get('line')} method={c.get('method')} "
                f"context={(c.get('context') or '')[:80]!r}"
            )
        # Strings, not dicts -- see the shape note in the docstring.
        for p in raw_lcm[:10]:
            op_logger.debug(f"  writeability: raw_lcm_pattern={p!r}")
    except Exception as log_exc:
        # The fallback line is itself best-effort -- if the log backend is the
        # thing that broke, reporting that must not raise either.
        with contextlib.suppress(Exception):
            op_logger.debug(f"  writeability: per-issue logging failed: {log_exc!r}")


def _assistance_preview(
    error_code: Optional[str], code_size_bytes: Optional[int] = None
) -> bool:
    """Will _attach_assistance_if_loop attach ``_assistance`` for this failure?

    Issue #334: the JSONL close is written before the response is wrapped, so
    ``assistance_triggered`` used to be hardcoded False on every row. This asks
    the session the same question without recording anything. Fail-safe: any
    error reads as False rather than breaking the close.
    """
    try:
        return session_state.preview_failure_pattern(error_code, code_size_bytes) is not None
    except Exception:
        return False


def _log_preflight_reject(
    op_id: str,
    seq: int,
    duration_s: float,
    reason_code: str,
    detail: str,
    *,
    casting_signature: Optional[str] = None,
    log_dir_fn: Optional[Any] = None,
) -> None:
    """Close an operation that was rejected by a pre-flight validator.

    Pre-flight rejects never reach the subprocess so they have no traceback /
    stderr / report messages -- just the validator reason. We still emit the
    block so the user sees that the LLM tried something and was blocked.

    The [REJECT] marker, reason code, and detail lines are emitted at WARNING
    because the LLM's submission was blocked (worth surfacing in default-level
    filters); Duration and the Operation End marker stay at INFO as bookkeeping.

    `casting_signature` (diagnostic-report CP2): only meaningful -- and only
    ever passed -- on a `"casting_issues_detected"` reason_code close. See
    `op_telemetry._write_jsonl_line`'s docstring for why this thread exists
    (precision fix for the CP1 casting-recurrence fallback).

    `log_dir_fn` (issue #74): overridable JSONL log-dir resolver, threaded
    through to `_write_jsonl_line` so tests calling `_log_preflight_reject`
    directly can inject a tmp path instead of silently writing synthetic
    `test-op-*` rows into the real `operations.jsonl`. Defaults to `None`,
    resolved to the module-level `get_log_dir` AT CALL TIME (not baked into
    the signature) -- existing callers, including tests that monkeypatch
    `execution.get_log_dir` directly, are unaffected.
    """
    log_dir_fn = _require_jsonl_log_dir(log_dir_fn)
    logger = get_operations_logger()
    logger.warning("[REJECT] Pre-flight validation blocked execution")
    logger.warning(f"Reason code:     {reason_code}")
    if detail:
        # Detail can be a multi-line `suggestion` from validators -- keep it.
        for line in detail.strip().splitlines()[:30]:
            logger.warning(f"  {line}")
    logger.info(f"Duration:        {duration_s:.3f}s")
    logger.info(f"=== Operation #{seq} End ({op_id}) ===")

    # Issue #50: emit JSONL line (written here, NOT at each of the ~12 call
    # sites, so prose .log and JSONL can never diverge).
    _write_jsonl_line(
        op_id=op_id,
        seq=seq,
        outcome="preflight_reject",
        duration_s=duration_s,
        error_code=reason_code,
        preflight_gate=reason_code,
        info_count=0,
        warning_count=0,
        error_count=0,
        # Issue #334: every preflight reject is wrapped by
        # _attach_assistance_if_loop with this same code, AFTER this line is
        # written -- so preview what it will attach instead of hardcoding False.
        assistance_triggered=_assistance_preview(reason_code),
        log_dir_fn=log_dir_fn,
        casting_signature=casting_signature,
    )


def _log_discovery_redirect(
    op_id: str,
    seq: int,
    duration_s: float,
    reason: str,
    detail: str,
    *,
    log_dir_fn: Optional[Any] = None,
) -> None:
    """Close an operation that was gently redirected for discovery (issue #80).

    A discovery redirect is NEITHER a success (the code did not run) NOR a
    reject (it is not an error -- the workflow simply needs a discovery step
    first). It gets its own [REDIRECT] .log block and a JSONL line with
    outcome ``"discovery_redirect"`` so telemetry does not miscount it as a
    preflight_reject in the green-rate / rejects-by-code stats. A redirect that
    is later followed by an ``ok`` in the same intent-group still contributes to
    turns-to-green; one that is never resubmitted reads as abandoned -- both
    honest.

    `log_dir_fn` (issue #74): overridable JSONL log-dir resolver, see
    `_log_operation_end_success` for rationale (None default, resolved at
    call time so monkeypatching `execution.get_log_dir` still works).
    """
    log_dir_fn = _require_jsonl_log_dir(log_dir_fn)
    logger = get_operations_logger()
    if logger is not None:
        logger.info("[REDIRECT] Gentle discovery redirect (code not executed)")
        logger.info(f"Reason:          {reason}")
        if detail:
            for line in detail.strip().splitlines()[:20]:
                logger.info(f"  {line}")
        logger.info(f"Duration:        {duration_s:.3f}s")
        logger.info(f"=== Operation #{seq} End ({op_id}) ===")
    _write_jsonl_line(
        op_id=op_id,
        seq=seq,
        outcome="discovery_redirect",
        duration_s=duration_s,
        error_code=None,
        preflight_gate=reason,
        info_count=0,
        warning_count=0,
        error_count=0,
        assistance_triggered=False,
        log_dir_fn=log_dir_fn,
    )


def _graceful_discovery_redirect(
    *,
    op_id: str,
    seq: int,
    duration_s: float,
    reason: str,
    message: str,
    undiscovered: List[str],
    inline: Dict[str, Any],
    capability_suggestions: List[Dict[str, Any]],
    code_size_bytes: int,
) -> list[TextContent]:
    """Build a status:"ok" advisory that redirects to discovery WITHOUT erroring.

    Issue #80: on a READ-ONLY run, a turn-1/turn-2 attempt to run code before
    the relevant APIs were discovered should nudge, not fail. The MCP still
    PREFERS proactive discovery -- so this payload tells the model to apply the
    inlined docs / capability suggestions and resubmit -- but it is not dressed
    as an error. ``executed`` is False and ``discovery_redirect.needs_resubmit``
    is True so a client cannot mistake it for a completed run.
    """
    _log_discovery_redirect(op_id, seq, duration_s, reason, f"undiscovered={undiscovered}", log_dir_fn=get_log_dir)

    prefer_tools = [
        "flextools_get_object_api(object_type='...')",
        "flextools_search_by_capability(query='...')",
        "flextools_start(task='...')",
    ]
    data: Dict[str, Any] = {
        KEY_STATUS: "ok",
        KEY_EXECUTED: False,
        "op_id": op_id,
        KEY_MESSAGE: message,
        "hint": (
            "This is a workflow redirect, NOT an error -- your code was not run. "
            "Apply the method/property shapes in _inline_discovery (and "
            "capability_suggestions, if present), then resubmit the same run_module "
            "call. Proactive discovery is still preferred: calling get_object_api / "
            "search_by_capability first avoids this hop entirely."
        ),
        KEY_DISCOVERY_REDIRECT: {
            "needs_resubmit": True,
            "reason": reason,
            "undiscovered": undiscovered,
            "prefer_tools": prefer_tools,
        },
        "session": session_state.summary(),
    }
    if inline:
        data[KEY_INLINE_DISCOVERY] = inline
    if capability_suggestions:
        data[KEY_CAPABILITY_SUGGESTIONS] = capability_suggestions

    data = build_response_with_context(data, include_session=True)
    return [TextContent(type="text", text=json.dumps(data, indent=2, ensure_ascii=False))]


# Issue #335: the current run_module call's user_intent and code, set at the
# top of handle_run_module so the shared failure wrapper and the response
# finalizer can reach them without threading two more arguments through ~25
# return sites. A ContextVar keeps concurrent calls apart.
_RUN_RECIPE_CONTEXT: contextvars.ContextVar = contextvars.ContextVar(
    "flextoolsmcp_run_recipe_context", default=None
)

# Preflight rejects whose fix is usually "start over": a library recipe is
# the better starting point than another hand-written attempt.
_RECIPE_POINTER_ERROR_CODES = frozenset({
    "partial_module_structure",
    "casting_issues_detected",
})

# Failures that say nothing about the code (a lock, a confirmation gate, a
# server-state problem): they neither count toward nor break the same-intent
# failure streak, and never draw a recipe pointer.
_NON_CODE_FAILURE_CODES = frozenset({
    "project_locked",
    "confirmation_required",
    "server_state_error",
})


def _recipes_module():
    try:
        from .. import recipes as _r
    except (ImportError, ValueError) as first_exc:
        try:
            from server import recipes as _r
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc
    return _r


def _closest_recipes_for_failure(
    error_code: str,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Closest library recipes for a failed run, or ``([], None)``.

    Fires on the _RECIPE_POINTER_ERROR_CODES rejects and on the 2nd
    consecutive code failure with the same user_intent (_NON_CODE_FAILURE_CODES
    are skipped). Matches on the intent when the run gave one, else on the
    code, and leaves out any recipe the submitted code is already from.
    Never raises.
    """
    try:
        if error_code in _NON_CODE_FAILURE_CODES:
            return [], None
        ctx = _RUN_RECIPE_CONTEXT.get() or {}
        user_intent = ctx.get("user_intent")
        streak = session_state.record_intent_failure(user_intent)
        if error_code not in _RECIPE_POINTER_ERROR_CODES and streak < 2:
            return [], None
        code = ctx.get("code") or ""
        query = (user_intent or "").strip() or code
        r = _recipes_module()
        rows = [
            row for row in r.closest_recipes(query, 4)
            if not r.code_is_from_recipe(code, r.CURATED_RECIPES.get(row["id"]) or {})
        ][:3]
        step = r.closest_recipes_step(query, 3, rows=rows) if rows else None
        return rows, step
    except Exception:
        return [], None


def _append_next_step(data: Dict[str, Any], step: str) -> None:
    """Append ``step`` to ``next_steps``, keeping its list-or-string type."""
    existing = data.get(KEY_NEXT_STEPS)
    if isinstance(existing, list):
        existing.append(step)
    elif isinstance(existing, str) and existing.strip():
        data[KEY_NEXT_STEPS] = existing.rstrip() + "\n" + step
    else:
        data[KEY_NEXT_STEPS] = [step]


def _attach_assistance_if_loop(
    response: list[TextContent],
    error_code: str,
    code_size_bytes: int,
) -> list[TextContent]:
    """Record a failure signal on the session, run the retry-loop detector,
    and attach a top-level ``_assistance`` block to the response payload
    when a stuck-loop or size-oscillation pattern is detected (issue #28).

    Always returns the (possibly-mutated) response list so callers can use it
    as a transparent wrapper:

        return _attach_assistance_if_loop(
            error_response("casting_issues_detected", ...),
            error_code="casting_issues_detected",
            code_size_bytes=len(code.encode("utf-8")),
        )

    The function is safe to call with response lists whose payload is already
    JSON (the usual case from error_response()) or with a plain dict-bearing
    list (the unit-test path). If JSON parsing fails for any reason, the
    response is returned unchanged -- the detector should never break a
    response that would otherwise have shipped fine.
    """
    # 1+2. Record the signal and run the detector (5-in-a-row loop / size
    # oscillation, plus issue #334's identical resubmit of just-rejected
    # code). None means no pattern fired.
    pattern = session_state.record_failure_and_detect(error_code, code_size_bytes)

    # Issue #335: point at the closest library recipes on the preflight
    # rejects that mean "rewrite this", and on the 2nd consecutive failure
    # with the same user_intent.
    recipe_rows, recipe_step = _closest_recipes_for_failure(error_code)
    if pattern is None and recipe_step is None:
        return response

    # 3. Mutate the response payload to inject _assistance.
    if not response:
        return response
    first = response[0]
    text = getattr(first, "text", None)
    if text is None and isinstance(first, dict):
        text = first.get("text")
    if not isinstance(text, str):
        return response
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return response
    if not isinstance(data, dict):
        return response

    if recipe_step is not None:
        _append_next_step(data, recipe_step)
        data[KEY_CLOSEST_RECIPES] = recipe_rows
        # TOOL-CONTRACT 1.x: the nested legacy `error` object mirrors the
        # flat keys, so it gets the same pointer.
        legacy = data.get("error")
        if isinstance(legacy, dict):
            _append_next_step(legacy, recipe_step)
            legacy[KEY_CLOSEST_RECIPES] = recipe_rows

    if pattern is not None:
        data["_assistance"] = {
            "pattern_detected": pattern["pattern_detected"],
            "message": pattern["message"],
            "error_code": pattern.get("error_code"),
        }
        # Include the diagnostic counters when available.
        if "occurrences" in pattern:
            data["_assistance"]["occurrences"] = pattern["occurrences"]
        if "window_seconds" in pattern:
            data["_assistance"]["window_seconds"] = pattern["window_seconds"]
        if "code_sizes" in pattern:
            data["_assistance"]["code_sizes"] = pattern["code_sizes"]
        if pattern.get("identical_resubmit"):
            # Issue #334: say so at the top level too, so a client keyed on it
            # does not have to dig into _assistance.
            data["_assistance"]["identical_resubmit"] = True
            data["identical_resubmit"] = True

    new_text = json.dumps(data, indent=2, ensure_ascii=False)
    # Update the underlying object in place so callers don't need to swap refs.
    if hasattr(first, "text"):
        try:
            first.text = new_text
        except Exception:
            # TextContent is a pydantic model in modern MCP; fall back to
            # replacing the entry in the list.
            return [TextContent(type="text", text=new_text)] + response[1:]
        return response
    if isinstance(first, dict):
        first["text"] = new_text
        return response
    return response


_OPEN_PROJECT_PREFIX = "Failed to open project"
# Network-share letters that FieldWorks sometimes stores in stale paths.
# Listed in the project's settings hint when the drive isn't currently mounted.
# Issue #23 follow-up: widen the flagged-drive set. Original list (U:..Z:)
# missed common SIL mapping letters like D:, E:, F:. We now flag every
# non-C: letter -- the cross-check still verifies the drive actually
# doesn't exist before raising project_drive_unavailable, so this just
# means we DETECT more offline-share cases. C: is excluded (it's the OS
# drive and is always present on Windows).
_DRIVE_LETTERS_TO_FLAG = tuple(
    f"{chr(c)}:" for c in range(ord("A"), ord("Z") + 1) if chr(c) != "C"
)


def _extract_attempted_path(error_msg: str) -> Optional[str]:
    """Pull the path out of a .NET 'Could not find a part of the path' error.

    The full message shape from the runner is roughly:
        Failed to open project 'X': System.IO.DirectoryNotFoundException:
        Could not find a part of the path 'V:\\fau-iya-flex\\SharedSettings'.
    """
    import re as _re

    match = _re.search(r"Could not find a part of the path '([^']+)'", error_msg)
    if match:
        return match.group(1)
    return None


def _own_worker_lock_diagnosis(project_name: str, access) -> Optional[Dict[str, Any]]:
    """Diagnosis fields if this server's own parse worker holds the lock,
    else None (issue #315). Never spins up a runner (`peek_runner`).
    """
    try:
        from ..parse import own_worker as _own_worker
        from .parse import peek_runner
    except (ImportError, ValueError) as first_exc:
        try:
            from server.parse import own_worker as _own_worker
            from server.handlers.parse import peek_runner
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc
    runner = peek_runner()
    role = _own_worker.own_holder_role(runner, project_name, access)
    if role is None:
        return None
    return _own_worker.own_worker_lock_diagnosis(runner, project_name, role)


def _diagnose_project_open_error(
    execution_result: Dict[str, Any], project_name: str
) -> Optional[Dict[str, Any]]:
    """Recognize known project-open failure modes and return a structured payload.

    Issue #23: path-resolution failures (.NET DirectoryNotFoundException) should
    cross-check against the safe-enumeration list and surface project_path_mismatch
    / project_drive_unavailable diagnostics so the user isn't left guessing.

    Issue #27: "in use by another program" should hint at closing the FieldWorks
    GUI (the most common cause).

    Returns None if the error doesn't match a recognized open-time failure
    pattern. Otherwise returns a dict the caller merges into execution_result.
    """
    raw_error = execution_result.get("error") or ""
    if not isinstance(raw_error, str):
        return None
    if not raw_error.startswith(_OPEN_PROJECT_PREFIX):
        # Only diagnose open-time failures; runtime errors flow through the
        # polymorphic / attribute hint paths.
        return None

    # ----- Issue #499 / #513: abandoned shared-XML project mutex at startup. -----
    # Require the abandoned-mutex signal itself. StartupInternal and
    # GlobalMutex.Init appear in many unrelated stack traces (for example a
    # project simply open in FieldWorks) and must not drive this diagnosis.
    abandoned_markers = (
        "AbandonedMutexException",
        "abandoned mutex",
    )
    if any(marker.lower() in raw_error.lower() for marker in abandoned_markers):
        queue_on = project_queue.queue_enabled()
        hint = (
            "A previous run was interrupted while opening or closing this shared "
            "project, leaving LCM's project mutex abandoned. "
        )
        if queue_on:
            hint += (
                "Run again: this server clears a safe abandoned mutex before "
                "launch when the project queue is enabled. "
            )
        else:
            hint += (
                "The project queue is disabled "
                "(FLEXTOOLSMCP_PROJECT_QUEUE=off), so automatic mutex recovery "
                "before launch is off; enable the queue or restart after killing "
                "leftover runner processes. "
            )
        hint += (
            "If the error persists, stop leftover FlexTools MCP runner and "
            "parse-worker processes for this project (from this or another "
            "session), then restart the MCP server. Use flextools_health with "
            "verbose=True to see LCM mutex state for the session project."
        )
        return {
            "error_code": "abandoned_project_mutex",
            "message": (
                f"Project '{project_name}' could not open because a shared-XML "
                "mutex was abandoned by an earlier process."
            ),
            "hint": hint,
        }

    # ----- Issue #27: project locked by another process. ------------------
    # The real LCM class is LcmFileLockedException (NOT LcmCacheLockedException;
    # the latter doesn't exist in LCM 11). flexicon catches it in
    # FLExProject.py and re-raises as FP_FileLockedError, whose message
    # contains "This project is in use by another program." We match all
    # three so we catch the error whether it surfaced from the wrapper or
    # raw LCM.
    locked_markers = (
        "in use by another program",
        "LcmFileLockedException",
        "FP_FileLockedError",
        "currently in use",
    )
    if any(marker.lower() in raw_error.lower() for marker in locked_markers):
        diag: Dict[str, Any] = {
            "error_code": "project_locked",
            "message": (
                f"Project '{project_name}' is currently locked by another process."
            ),
            "hint": (
                "Most common cause: FieldWorks GUI is open with this project. "
                "Close FieldWorks and retry. Other causes: another MCP session "
                "has the project open, or a stuck `.fwdata.lock` file sibling "
                "to the project's `.fwdata`. Delete it only when sure no FW "
                "process is running."
            ),
            "attempted_path": None,
        }

        # Issue #93 CP3 (T3.1-T3.4): sharpen the generic hint above with the
        # CP2 access probe when we can. probe_project_access() is pure
        # filesystem (the .fwdata.lock JSON + SharedSettings\LexiconSettings
        # .plsx) and never opens a project, so it is safe to call from this
        # read-only diagnosis -- but it touches the registry (via
        # get_projects_directory()) and the filesystem, both of which can
        # raise or be unresolvable in ways we haven't enumerated. A
        # diagnosis must never turn a lock error into a crash, so any
        # failure here -- import, probe, or diagnosis -- degrades silently
        # back to the generic hint set above.
        try:
            try:
                from ..project_access import (
                    build_access_next_steps,
                    build_access_remedy,
                    build_lock_diagnosis,
                    probe_project_access,
                )
            except (ImportError, ValueError) as first_exc:
                try:
                    from server.project_access import (
                        build_access_next_steps,
                        build_access_remedy,
                        build_lock_diagnosis,
                        probe_project_access,
                    )
                except (ImportError, ValueError) as second_exc:
                    raise second_exc from first_exc
            access = probe_project_access(project_name)
            holder = access.holder
            # Issue #315: the same holder check the write gate makes before
            # it refuses (`_release_own_worker_or_refuse`), so a lock held by
            # our own parse worker is never reported as a foreign process.
            # It cannot raise past here: a failure falls to the generic hint.
            own = _own_worker_lock_diagnosis(project_name, access)
            if own is not None:
                own.update(
                    verdict=access.verdict,
                    sharing_enabled=access.sharing_enabled,
                    holder_pid=holder.pid if holder else None,
                )
                diag.update(own)
                return diag
            # Our workers were checked just above, so the text may say the
            # holder is not one of ours and skip flextools_parse_release --
            # identical to the pre-flight refusal for the same verdict.
            specific_hint = build_lock_diagnosis(access, own_workers_ruled_out=True)
            if specific_hint is None and getattr(access, "verdict", None) == "open_shared":
                # exclusive-access-gate FR-011: with sharing on, FieldWorks
                # holding the lock is expected and is not why the open
                # failed, so "Close FieldWorks and retry" is the wrong advice.
                diag["hint"] = (
                    "FieldWorks has this project open with sharing on, so the "
                    "lock file is not the cause. Report the underlying error "
                    "below; closing FieldWorks is not required."
                )
            if specific_hint is not None:
                # build_lock_diagnosis() only returns non-None for
                # "open_exclusive", "held_by_other", and "stale_lock" --
                # "free" / "open_shared" (and anything unrecognized) fall
                # through and keep the generic dict built above.
                extra: Dict[str, Any] = {
                    "hint": specific_hint,
                    "verdict": access.verdict,
                    "sharing_enabled": access.sharing_enabled,
                    "holder_pid": holder.pid if holder else None,
                    "holder_process": holder.process_name if holder else None,
                    # remedy mirrors build_access_remedy()'s own semantics
                    # (only non-None for the two verdicts that block a
                    # WRITE), which is narrower than "hint" on purpose: for
                    # stale_lock there is genuinely nothing the user must
                    # DO, just information that the lock has already been
                    # vacated.
                    "remedy": build_access_remedy(access, own_workers_ruled_out=True),
                    # Issue #315: the same numbered steps as the pre-flight
                    # refusal (empty for stale_lock, like remedy).
                    "next_steps": build_access_next_steps(
                        access, own_workers_ruled_out=True
                    ),
                }
                # Single atomic update so a failure in the block above (e.g.
                # build_access_remedy() raising) can never leave `diag` with
                # some CP3 keys set (verdict/hint/...) but no `remedy` --
                # a third payload shape neither the generic nor CP3 path
                # intends. See specs/_archive/shared-mode-access/reviews/cycle5-qc.md
                # P1-1.
                diag.update(extra)
        except Exception as exc:
            _diag_logger = get_operations_logger()
            if _diag_logger is not None:
                _diag_logger.debug(f"CP3 lock diagnosis unavailable: {exc!r}")

        return diag

    # ----- Issue #23: path-resolution failure. ----------------------------
    path_failed_markers = (
        "Could not find a part of the path",
        "DirectoryNotFoundException",
    )
    if any(marker in raw_error for marker in path_failed_markers):
        attempted_path = _extract_attempted_path(raw_error)

        # Cross-check against the safe-enumeration list.
        try:
            from ..project_discovery import list_projects, get_last_directory
        except (ImportError, ValueError) as first_exc:
            try:
                from server.project_discovery import list_projects, get_last_directory
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
        try:
            discovered_names, _src = list_projects()
            discovered_dir = get_last_directory()
        except Exception as disc_exc:
            # If project discovery itself fails here, the eventual error
            # message will claim "no nearby projects" for the wrong reason.
            # Log so the operator can tell the two failure modes apart.
            get_operations_logger().warning(
                f"path_failed diagnostic: list_projects() failed: {disc_exc}"
            )
            discovered_names, discovered_dir = [], None

        # Drive-letter heuristic: if the attempted path lives on an unusual
        # network-share letter (U:..Z:) that doesn't currently exist on this
        # machine, surface project_drive_unavailable as a separate code so
        # the user can immediately see "your share is probably down".
        if attempted_path:
            upper_path = attempted_path[:2].upper()
            if (
                upper_path in _DRIVE_LETTERS_TO_FLAG
                and not os.path.exists(upper_path + os.sep)
            ):
                return {
                    "error_code": "project_drive_unavailable",
                    "message": (
                        f"Project '{project_name}' references drive {upper_path} "
                        f"({attempted_path}), but that drive is not currently "
                        f"reachable from this machine."
                    ),
                    "hint": (
                        "The drive is likely an offline network share. Reconnect "
                        "the share (or remap the drive letter) and retry. If the "
                        "project really lives elsewhere, check "
                        "flextools_list_projects for the canonical location."
                    ),
                    "attempted_path": attempted_path,
                }

        # Path-mismatch case: we know where the project actually lives.
        if project_name in (discovered_names or []) and discovered_dir:
            return {
                "error_code": "project_path_mismatch",
                "message": (
                    f"Project '{project_name}' was found in {discovered_dir} "
                    f"but FieldWorks tried to open it at "
                    f"{attempted_path or '(path not parsed from error)'}."
                ),
                "discovered_at": str(discovered_dir),
                "attempted_path": attempted_path,
                "hint": (
                    # Issue #23 follow-up: "Restart FieldWorks" was misleading
                    # -- FW reads the projects-dir path on every call, so a
                    # restart doesn't help. The actual config file is
                    # ProjectsDir.txt under %ProgramData%\SIL\FieldWorks 9.
                    "Check `%ProgramData%\\SIL\\FieldWorks 9\\ProjectsDir.txt` "
                    "-- if it points at a moved/unavailable location, update it. "
                    "Or use flextools_list_projects to confirm the canonical "
                    "location."
                ),
            }

        # Fall-through: path-not-found and the project isn't in the discovered
        # list. Re-use resolve_or_explain so the LLM gets normalized
        # suggestions instead of a bare "directory not found" string.
        try:
            from ..project_discovery import resolve_or_explain
        except (ImportError, ValueError) as first_exc:
            try:
                from server.project_discovery import resolve_or_explain
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
        _resolved, payload = resolve_or_explain(project_name)
        if payload is not None:
            payload = dict(payload)  # don't mutate the shared dict
            payload["attempted_path"] = attempted_path
            return payload
        return {
            "error_code": "project_not_found",
            "message": (
                f"Could not open project '{project_name}': the path "
                f"{attempted_path or '(unparsed)'} does not exist, and the "
                f"safe-enumeration list also did not contain this name."
            ),
            "attempted_path": attempted_path,
            "hint": (
                "Call flextools_list_projects to see what's actually available, "
                "then retry with the canonical name."
            ),
        }

    return None


# Issue #310: liblcm's UnitOfWorkService.RegisterCommon raises
# InvalidOperationException("Not in the right state to register a change")
# when a change is registered while no unit of work is open. Matched
# case-insensitively on the stable prefix. On per-operation-uow builds the
# supported raw-LCM path is `_pf_helpers.RAW_UOW_PATH` (see
# `_diagnose_no_unit_of_work_error` below). Not refused by the nested_unit_of_work
# gate (validators.detect_nested_unit_of_work flags only the raw helpers and
# Begin*Task calls): flexicon's _FLExUndoableOperation opens an
# UndoableUnitOfWorkHelper when none is open and joins the enclosing one
# otherwise, so it never nests.
_NO_UOW_MARKERS = (
    "not in the right state to register a change",
)


def _no_uow_error_text(execution_result: Dict[str, Any]) -> Optional[str]:
    """Return the text carrying the no-unit-of-work marker, or None.

    Looks at the runner's `error` string first, then at ERROR-level report
    messages -- a script that catches the exception and calls report.Error()
    turns it into a ReportedError whose `error` no longer carries the text.
    """
    candidates: List[str] = []
    raw_error = execution_result.get("error")
    if isinstance(raw_error, str):
        candidates.append(raw_error)
    for m in execution_result.get("messages") or []:
        if isinstance(m, dict) and str(m.get("type", "")).upper() == "ERROR":
            msg = m.get("message")
            if isinstance(msg, str):
                candidates.append(msg)
    for text in candidates:
        low = text.lower()
        if any(marker in low for marker in _NO_UOW_MARKERS):
            return text
    return None


_RUNTIME_EXCLUSIVE_MARKERS = ("FP_ExclusiveAccessRequiredError", "PeerSchemaGuardUnavailable")


def _diagnose_exclusive_access_runtime_error(
    execution_result: Dict[str, Any],
    project_name: str,
    *,
    operations: Sequence[Dict[str, Any]] = (),
    verdict: Optional[str] = None,
    holder_pid: Optional[int] = None,
    holder_process: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Map a runtime refusal by flexicon's peer schema guard (exclusive-access-gate).

    The gate let a conditional `WritingSystems.Ensure()` through, and at run
    time it turned out to need a write (the project changed since the
    snapshot, or the argument was not a literal), so flexicon raised
    FP_ExclusiveAccessRequiredError before writing. Or the run's flexicon
    could not enable the guard at all, and the runner stopped before any user
    code ("PeerSchemaGuardUnavailable"). Same code and recovery as the
    up-front refusal; `stage` says where it happened. Writes the script made
    BEFORE the refused call have already been saved.

    `operations` are the conditional matches the preflight plan let through
    (as `ExclusiveOnlyMatch.to_dict()` dicts); `verdict`/`holder_pid`/
    `holder_process` are the probe facts from the run's access decision. They
    travel into the response so the runtime refusal carries the same
    `operations`/`verdict` detail the preflight refusal documents -- an empty
    operation list means the guard refused a call the static gate never saw
    (e.g. reached dynamically).
    """
    raw_error = execution_result.get("error") or ""
    if not isinstance(raw_error, str) or not any(m in raw_error for m in _RUNTIME_EXCLUSIVE_MARKERS):
        return None
    unavailable = "PeerSchemaGuardUnavailable" in raw_error
    ops_text = ""
    if operations:
        calls = ", ".join(
            f"{op.get('call')} (line {op.get('line')})"
            if op.get("line") is not None else str(op.get("call"))
            for op in operations
        )
        ops_text = f" Operations: {calls}."
    if unavailable:
        message = (
            "The script was not run: it calls WritingSystems.Ensure() while "
            f"FieldWorks has '{project_name}' open, and this run's flexicon cannot "
            "refuse an Ensure() that would change writing systems. Close FieldWorks, "
            "re-submit this same call, then reopen FieldWorks."
            f"{ops_text}"
        )
        remedy = "Close FieldWorks, re-submit unchanged, reopen FieldWorks."
    else:
        message = (
            "A writing-system change was refused while the script ran: FieldWorks "
            f"has '{project_name}' open, and this call would have changed the "
            "project's writing systems (it was not a no-op after all). Nothing was "
            "written by that call. Close FieldWorks, re-submit this same call, then "
            "reopen FieldWorks."
            f"{ops_text}"
        )
        remedy = (
            "Close FieldWorks, re-submit unchanged, reopen FieldWorks. Writes the "
            "script made before the refused call were already saved; check them "
            "with a read-only run before re-submitting if the script is not "
            "idempotent."
        )
    return {
        "error_code": "requires_exclusive_access",
        "message": message,
        "hint": remedy,
        "guidance": (
            "1. Close FieldWorks (all windows for this project). "
            "2. Re-submit this exact run_module call unchanged. "
            "3. Reopen FieldWorks after it finishes."
        ),
        "verdict": verdict,
        "holder_pid": holder_pid,
        "holder_process": holder_process,
        "operations": list(operations),
        "remedy": remedy,
        "stage": "runtime",
    }


def _diagnose_no_unit_of_work_error(
    execution_result: Dict[str, Any], write_enabled: bool
) -> Optional[Dict[str, Any]]:
    """Map liblcm's "Not in the right state to register a change" (issue #310).

    That InvalidOperationException means a raw LCM mutation ran while no unit
    of work was open. The guidance depends on the run's mode:

    - read-only (write_enabled=False): nothing opens a unit of work, so no
      write can register by any route. Guard writes under `if modifyAllowed:`
      and re-run write-enabled.
    - write-enabled on a per-operation-uow build (the runner's `undoable`
      flag True -- every supported install): the runner opens no
      session-long task; each Flexicon operation opens its own. A raw write
      outside one has nothing to register in. The supported raw path is
      `with project.UndoableOperation(label):`. The raw
      UndoableUnitOfWorkHelper / BeginUndoTask route is refused by the
      nested_unit_of_work gate, and project.Transaction() opens no unit of
      work on these builds.
    - write-enabled legacy (`undoable` False): the session-long task should
      be open around the whole run, so the script must have closed it.

    Returns None when the error does not carry the marker; otherwise a dict
    the caller merges into execution_result (same shape as
    _diagnose_project_open_error).
    """
    matched = _no_uow_error_text(execution_result)
    if matched is None:
        return None

    wrappers = "project.POS.*, project.LexEntry.*, project.Senses.*"
    undoable = execution_result.get("undoable")
    if not write_enabled:
        uow_mode = "read_only"
        message = (
            "A raw LCM mutation ran with no unit of work open (liblcm: 'Not "
            "in the right state to register a change'). This run is "
            "read-only (write_enabled=false): no unit of work is ever open, "
            "so no write can register by any route, wrapper or raw."
        )
        guidance = (
            "Put every write under `if modifyAllowed:` so the dry run skips "
            "it, then re-run with write_enabled=true. Prefer the Flexicon "
            f"operations wrappers ({wrappers}); each opens its own unit of "
            "work. For a raw LCM write in the write-enabled run, wrap it in "
            f"`{_pf_helpers.RAW_UOW_PATH}`."
        )
        next_steps = [
            "1. Guard the mutation with `if modifyAllowed:` -- a read-only "
            "run cannot write.",
            f"2. Prefer a Flexicon operations wrapper ({wrappers}) over the "
            "raw LCM call.",
            "3. If you must write raw LCM, wrap it in "
            f"`{_pf_helpers.RAW_UOW_PATH}` (inside the modifyAllowed guard).",
            "4. Re-run flextools_run_module() with write_enabled=true.",
        ]
    elif undoable is False:
        uow_mode = "session_envelope"
        message = (
            "A raw LCM mutation ran with no unit of work open (liblcm: 'Not "
            "in the right state to register a change'). This flexicon build "
            "holds one session-long non-undoable task for the whole run, so "
            "the script must have closed it (EndNonUndoableTask, a failed "
            "SaveChanges, or a raw helper that rolled it back)."
        )
        guidance = (
            "Remove whatever ends the runner's session task. In this mode raw "
            "LCM writes under `if modifyAllowed:` are legal as they are. "
            f"Prefer the Flexicon operations wrappers ({wrappers})."
        )
        next_steps = [
            "1. Remove EndNonUndoableTask/EndUndoTask/SaveChanges calls and "
            "raw UnitOfWork helpers from the script.",
            "2. Keep raw writes under `if modifyAllowed:`; the session task "
            "covers them.",
            "3. Re-run flextools_run_module().",
        ]
    else:
        uow_mode = "per_operation"
        message = (
            "A raw LCM mutation ran outside any undo task (liblcm: 'Not in "
            "the right state to register a change'). The runner opens no "
            "session-long unit of work on this flexicon build: each Flexicon "
            "operation opens its own, so a raw LCM write outside one has "
            "nothing to register in."
        )
        guidance = (
            f"Prefer the Flexicon operations wrappers ({wrappers}); they "
            "open their own unit of work. For a raw LCM write, the supported "
            f"path is `{_pf_helpers.RAW_UOW_PATH}` around it (under `if modifyAllowed:`) "
            "-- it opens a unit of work, or joins the enclosing one. Do not "
            "use UndoableUnitOfWorkHelper or BeginUndoTask (refused by the "
            "nested_unit_of_work gate), and do not rely on "
            "project.Transaction(): it opens no unit of work on this build."
        )
        next_steps = [
            f"1. Prefer a Flexicon operations wrapper ({wrappers}) over the "
            "raw LCM call.",
            "2. Otherwise wrap the raw LCM writes in "
            f"`{_pf_helpers.RAW_UOW_PATH}` inside the `if modifyAllowed:` guard.",
            "3. Re-run flextools_run_module() with write_enabled=true.",
        ]

    return {
        "error_code": "no_unit_of_work",
        "message": message,
        "hint": guidance,
        "guidance": guidance,
        "next_steps": next_steps,
        "uow_mode": uow_mode,
        "write_enabled": bool(write_enabled),
        "undoable": undoable if isinstance(undoable, bool) else None,
        "lcm_message": matched.split("\n", 1)[0][:500],
    }


def _build_capability_query(
    code_tree: Optional[ast.AST],
    undiscovered: List[str],
    user_intent: Optional[str],
) -> str:
    """Build a free-text query for the capability-search injection (issue #80).

    Blends the human's paraphrased intent (when supplied) with the undiscovered
    entity names and any guessed method names pulled off the AST. The intent is
    the strongest signal for "what were they trying to do", so it leads; entity
    and method tokens sharpen it toward the right API surface.
    """
    parts: List[str] = []
    if user_intent:
        parts.append(user_intent.strip())
    # Strip the noisy "Operations" suffix so "LexSenseOperations" contributes
    # the useful token "LexSense".
    for name in undiscovered[:5]:
        parts.append(name[: -len("Operations")] if name.endswith("Operations") else name)
    # Guessed method names: attribute accesses / calls rooted at project.* or an
    # Operations class give a strong capability hint (e.g. GetSensePartOfSpeech).
    if code_tree is not None:
        method_tokens: List[str] = []
        for node in ast.walk(code_tree):
            if isinstance(node, ast.Attribute) and node.attr and node.attr[:1].isupper():
                method_tokens.append(node.attr)
        # De-dupe, keep order, cap.
        seen: set = set()
        for tok in method_tokens:
            if tok not in seen:
                seen.add(tok)
                parts.append(tok)
            if len(seen) >= 6:
                break
    return " ".join(p for p in parts if p).strip()


def _search_capability_inline(query: str, api_index: Any, limit: int = 5) -> List[Dict[str, Any]]:
    """Lightweight keyword capability-search over the flexicon index (issue #80).

    A self-contained scorer -- deliberately NOT the full handle_search_by_capability
    machinery (that is coupled to `args`, semantic search, and worked-example
    augmentation). This returns just enough for a redirect nudge: the top method
    hits with their entity, signature, summary, and import statement so the model
    can find the RIGHT method for a guessed/nonexistent one in the same round-trip.

    Fail-open: returns [] on any error or empty query -- capability suggestions
    are an additive nudge, never load-bearing.
    """
    if not query or api_index is None:
        return []
    try:
        flexicon = getattr(api_index, "flexicon", None) or {}
        entities = flexicon.get("entities") or {}
        if not entities:
            return []
        terms = {t for t in query.lower().split() if len(t) > 2}
        if not terms:
            return []
        scored: List[Tuple[int, Dict[str, Any]]] = []
        for entity_name, entity in entities.items():
            for method in entity.get("methods", []) or []:
                mname = method.get("name") or ""
                if not mname:
                    continue
                name_lower = mname.lower()
                summary = (method.get("description") or method.get("docstring") or "")
                summary_lower = summary.lower()
                score = 0
                for term in terms:
                    if term in name_lower:
                        score += 3
                    elif term in summary_lower:
                        score += 1
                if score > 0:
                    scored.append((score, {
                        "entity": entity_name,
                        "name": mname,
                        "signature": method.get("signature") or method.get("python_signature"),
                        "summary": summary[:160],
                        "import_statement": entity.get("import_statement"),
                        "is_mutating": method.get("is_mutating", False),
                    }))
        top = heapq.nlargest(limit, scored, key=lambda pair: pair[0])
        return [row for _score, row in top]
    except Exception:
        return []








def _capture_skeletons_after_success(
    code: str,
    op_id: str,
    duration_s: float,
    *,
    user_intent: Optional[str] = None,
    project_name: Optional[str] = None,
    is_mutating_script: bool = False,
    execution_result: Optional[Dict[str, Any]] = None,
    write_enabled: Optional[bool] = None,
    messages: Optional[List[Any]] = None,
) -> None:
    """Persist the whole successful snippet as one local recipe (US2).

    Replaces the per-def skeleton closet: the store derives entities from
    this code's AST (never the ambient session), dedupes by fingerprint,
    and never raises. The op has already succeeded by the time we reach here.

    Issue #309: the run's write evidence (write_enabled, the
    write_certification verdict, LCM's undoable-action count) and its full
    report messages go to the store, which derives requires_write from them
    and refuses to remember swallowed-exception / trivial-output runs.
    """
    try:
        result = execution_result or {}
        write_cert = result.get("write_certification") or {}
        local_recipes.capture(
            code,
            user_intent=user_intent,
            project=project_name,
            is_mutating_script=is_mutating_script,
            write_enabled=write_enabled,
            performs_writes=write_cert.get("performs_writes"),
            lcm_undoable_action_count=result.get("lcm_undoable_action_count"),
            messages=messages,
            op_id=op_id,
        )
    except Exception:
        pass


def _run_validator(validator_func, code: str, check_key: str, error_code: str, **validator_kwargs) -> Optional[list[TextContent]]:
    """Run a single validator and return error response if validation fails.

    Reduces code duplication in handle_run_module by centralizing validator pattern.

    Args:
        validator_func: The validator function to call (e.g., detect_cud_operations)
        code: The code to validate
        check_key: The key in validator result to check (e.g., 'has_cud_operations')
        error_code: The error code to return if validation fails
        **validator_kwargs: Additional keyword args to pass to validator_func

    Returns:
        Error response list if validation fails, None if validation passes
    """
    check_result = validator_func(code, **validator_kwargs)
    if check_result.get(check_key):
        return error_response(
            error_code,
            check_result.get("suggestion", "Validation failed"),
            **check_result.get("extras", {})
        )
    return None


# ---------------------------------------------------------------------------
# Issue #49: validate_only mode -- full preflight without execution.
# ---------------------------------------------------------------------------

def _log_validate_only_close(
    op_id: str,
    seq: int,
    duration_s: float,
    status: str,
    fault_gates: List[str],
) -> None:
    """Close a validate_only operation with its own [VALIDATE] log block.

    Deliberately NOT `_log_preflight_reject`: a validate_only call that comes
    back `validation_failed` is the caller opting into red (asking "what's
    wrong?"), not backtracking from a real attempt, so it must NOT be counted
    as a preflight reject in green-rate statistics. Emits telemetry with
    outcome="validate_only" instead, which the JSONL green-rate/reject
    aggregates in op_telemetry.py already ignore.
    """
    logger = get_operations_logger()
    logger.info(f"[VALIDATE] validate_only close: status={status}")
    if fault_gates:
        logger.info(f"  failing_gates={fault_gates}")
    logger.info(f"Duration:        {duration_s:.3f}s")
    logger.info(f"=== Operation #{seq} End ({op_id}) ===")

    _write_jsonl_line(
        op_id=op_id,
        seq=seq,
        outcome="validate_only",
        duration_s=duration_s,
        error_code=None,
        preflight_gate=",".join(fault_gates) if fault_gates else None,
        info_count=0,
        warning_count=0,
        error_count=0,
        assistance_triggered=False,
        log_dir_fn=get_log_dir,
    )


def _effective_auto_fix(args: dict, write_enabled: bool) -> bool:
    """Issue #46: the auto-fix switch. The call's `auto_fix` argument wins, else
    the config default; a write run NEVER auto-fixes (hard constraint)."""
    arg = args.get("auto_fix")  # None means use the config default
    configured = bool(config_get(AUTO_FIX_ENABLED_KEY, AUTO_FIX_ENABLED_DEFAULT))
    return bool(arg if arg is not None else configured) and not write_enabled


def _build_preflight_request(
    args: dict,
    *,
    code: str,
    write_enabled: bool,
    api_mode: str,
    auto_fix: bool,
) -> PreflightRequest:
    """The one request factory (ADR-0001): run_module and validate_only both
    build their PreflightRequest here, so they cannot disagree about
    provenance, escape hatches or the auto-fix decision.

    `auto_fix=True` asks for the effective switch (`_effective_auto_fix`);
    both callers pass True, so validate_only predicts exactly the auto-fix
    run_module would make (#489).
    """
    source_existing = args.get("source", "authored") == "existing"
    # Issue #80: 'existing' code (from disk / pasted by the human) skips the two
    # API-DISCOVERY gates -- a COST lever only; write-safety and casting are
    # never affected. S-P1-3: a revoked skip carries its assessment.
    assessment = (
        _recipes_module().existing_source_discovery_assessment(code or "")
        if source_existing
        else None
    )
    return PreflightRequest(
        code=code,
        write_enabled=write_enabled,
        api_mode=api_mode,
        skip_api_check=bool(args.get("skip_api_check", False)),
        provenance_existing=source_existing and assessment is None,
        skip_module_check=bool(args.get("skip_module_check", False)),
        provenance_assessment=assessment,
        auto_fix=bool(auto_fix) and _effective_auto_fix(args, write_enabled),
    )


# The one injection seam for the host (ADR-0001 HostProbe): a zero-argument
# factory returning the HostProbe a preflight call reads (server health,
# per-operation undo capability, stateless mode). Production never changes it
# (LiveHost reads the real server). Tests replace it with a `StaticHost`
# factory instead of patching validators / ports / kernel internals.
_host_factory: Callable[[], HostProbe] = LiveHost


def _preflight_env(
    api_idx: Any, *, session_state_obj: Any | None = None,
) -> PreflightEnv:
    """The environment of one preflight call: the session as a read-only view
    and the host from `_host_factory` (live unless a test injected a fake).

    ``session_state_obj`` defaults to the module ``session_state``; validate_only
    and its test harness pass an explicit object so the caller controls which
    session is wrapped.
    """
    state = session_state if session_state_obj is None else session_state_obj
    return PreflightEnv(
        api_index=api_idx,
        session=ReadOnlySession(state),
        host=_host_factory(),
    )


def _log_discovery_gate_notes(
    request: PreflightRequest, args: dict, session: Any, *,
    write_enabled: bool, stateless: bool,
) -> None:
    """The audit log lines run_module writes when the discovery gates are reached."""
    logger = get_operations_logger()
    skip_api_check = request.skip_api_check
    if skip_api_check:
        # Audit the escape hatch so it shows up in operations logs.
        # Bypassing discovery is a real foot-gun; make every use visible.
        msg = (
            "skip_api_check=True passed -- bypassing api_discovery_required and "
            "undiscovered_entity gates. This is an escape hatch; prefer calling "
            "flextools_get_object_api for each entity used."
        )
        if not write_enabled:
            # Issue #47: on read-only runs auto-discovery supersedes skip_api_check.
            msg += (
                " On READ-ONLY runs, skip_api_check is superseded by auto-discovery "
                "(#47): undiscovered entities that qualify will be auto-granted without "
                "requiring this flag."
            )
        logger.warning(msg)
    # Same signal as the gates: provenance on PreflightRequest, not a second
    # read of args["source"] (#497 standards P2-4).
    source_existing = (
        request.provenance_existing or request.provenance_assessment is not None
    )
    if source_existing:
        if request.provenance_existing:
            logger.info(
                "[DISCOVERY] source='existing' -- skipping api_discovery_required and "
                "undiscovered_entity gates (issue #80). Write-safety + casting already "
                "ran and are unaffected by provenance."
            )
        else:
            logger.info(
                "[DISCOVERY] source='existing' but discovery skip revoked "
                "(S-P1-3) -- running api_discovery and "
                "undiscovered_entity gates anyway. "
                + _recipes_module().existing_source_revocation_summary(
                    request.provenance_assessment
                )
            )
    if stateless and not skip_api_check and not source_existing:
        logger.info(
            "[DISCOVERY] FLEXTOOLS_STATELESS=1 -- skipping api_discovery_required and "
            "undiscovered_entity gates (issue #142). Write-safety + casting already "
            "ran and are unaffected."
        )
    skipped = should_skip_discovery_gates(
        skip_api_check=skip_api_check,
        provenance_existing=request.provenance_existing,
        stateless=stateless,
    )
    if not skipped and not write_enabled and len(session.get_discovered_apis()) == 0:
        # READ-ONLY (issue #80): a turn-1 zero-discovery run is no longer a
        # hard error; the per-entity gate auto-discovers or redirects.
        logger.info(
            "[DISCOVERY] read-only run, zero prior discovery -- deferring to "
            "per-entity auto-discovery/redirect instead of a hard reject (issue #80)."
        )


def _build_validate_only_checks(
    request: PreflightRequest,
    *,
    api_idx: Any,
    session_state_obj: Any,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """validate_only's view of the shared preflight run.

    Runs `preflight()` (every gate, run_module's production order, no
    short-circuit except a syntax failure) and renders the report's outcomes
    into `checks[]`. The gate list itself lives in `preflight.gates.GATES`:
    count entries there, not here. The session goes in as a read-only view, so
    discovery gates REPORT and never record a discovery (issue #49). The
    request comes from the one factory (`_build_preflight_request`); there is
    no other way in, so validate_only cannot disagree with run_module about
    provenance or auto-fix (#489). The loop is pure: nothing is applied to
    the session.

    Returns (checks, writeability).
    """
    report = _run_validate_only_preflight(
        request, api_idx=api_idx, session_state_obj=session_state_obj)
    return report.checks(), report.writeability()


def _run_validate_only_preflight(
    request: PreflightRequest, *, api_idx: Any, session_state_obj: Any,
) -> Any:
    """The read-only preflight run behind validate_only: the session goes in
    as a read-only view and the host comes from `_host_factory`. Returns the
    PreflightReport (checks, writeability and the cert the exclusive-access
    report reuses)."""
    env = _preflight_env(api_idx, session_state_obj=session_state_obj)
    return preflight(request, env)


_RUNNER_PEER_GUARD_LINE = "PEER_SCHEMA_GUARD = 'off'\n"


def _set_runner_peer_guard(script_path: str, mode: str) -> None:
    """Rewrite the generated runner's `PEER_SCHEMA_GUARD` line to `mode`.

    The runner is written before the access probe, and the guard mode
    depends on the probe, so the gate patches the one config line afterwards.
    """
    with open(script_path, encoding="utf-8") as fh:
        text = fh.read()
    if _RUNNER_PEER_GUARD_LINE not in text:
        raise RuntimeError("generated runner has no PEER_SCHEMA_GUARD line")
    text = text.replace(_RUNNER_PEER_GUARD_LINE, f"PEER_SCHEMA_GUARD = {mode!r}\n", 1)
    with open(script_path, "w", encoding="utf-8") as fh:
        fh.write(text)


#: .fwdata path -> ((size, mtime_ns), active lists). Re-read only when the
#: file changes: any FLEx save or MCP write changes it, so a writing system
#: added since the last read is never refused from a stale entry. What FLEx
#: holds unsaved is invisible either way; the runtime guard covers that.
_ACTIVE_WS_CACHE: Dict[str, Tuple[Tuple[int, int], Dict[str, List[str]]]] = {}


def _read_active_writing_systems(project_name: str) -> Optional[Dict[str, List[str]]]:
    """The project's active WS lists, read from its .fwdata on disk, or None.

    Pure filesystem, like the access probe: it never opens the project.
    Cached per file on (size, mtime); a cache hit costs one stat(). None (no
    .fwdata, unreadable, elements not found) leaves conditional calls to the
    runtime guard, and is not cached.
    """
    try:
        try:
            from ..project_discovery import get_project_fwdata_path
        except (ImportError, ValueError) as first_exc:
            try:
                from server.project_discovery import get_project_fwdata_path
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
        fwdata = get_project_fwdata_path(project_name)
        active = None
        if fwdata:
            st = os.stat(fwdata)
            signature = (st.st_size, st.st_mtime_ns)
            key = str(fwdata)
            cached = _ACTIVE_WS_CACHE.get(key)
            if cached is not None and cached[0] == signature:
                return cached[1]
            active = exclusive_access.read_active_writing_systems(fwdata)
            if active is not None:
                _ACTIVE_WS_CACHE[key] = (signature, active)
            else:
                _ACTIVE_WS_CACHE.pop(key, None)
    except Exception as exc:  # noqa: BLE001 -- a failed read only defers to the guard
        active = None
        get_operations_logger().warning(
            f"[SHARED] '{project_name}': active writing-system read failed: {exc!r}"
        )
    if active is None:
        get_operations_logger().info(
            f"[SHARED] '{project_name}': active writing systems not read from "
            ".fwdata; conditional Ensure() is left to the runtime guard."
        )
    return active


def _peer_schema_guard_available() -> bool:
    """Does the installed flexicon offer the peer schema guard?

    Probed in this process; the run's own subprocess re-checks, and with
    PEER_SCHEMA_GUARD='required' refuses to start if the guard is missing
    there, so a mismatch fails closed. Same broad except as
    `preflight.probe_undoable_capability` (importing flexicon without FieldWorks
    raises a bare Exception).
    """
    try:
        import flexicon  # type: ignore
    except Exception:  # noqa: BLE001
        return False
    caps = getattr(flexicon, "CAPABILITIES", frozenset())
    return (
        exclusive_access.PEER_SCHEMA_GUARD_CAPABILITY in caps
        and callable(getattr(getattr(flexicon, "FLExProject", None), "SetPeerSchemaGuard", None))
    )


def _plan_conditional_for(project_name: str, matches: List[Any], code_tree: Optional[ast.AST]):
    """plan_conditional with this project's file read and the guard probe."""
    guard = _peer_schema_guard_available()
    active = _read_active_writing_systems(project_name) if guard else None
    return exclusive_access.plan_conditional(
        matches, exclusive_access.ensure_call_args(code_tree), active, guard
    )


def _exclusive_access_report(
    code: str, code_tree: Optional[ast.AST], write_enabled: bool,
    cert: Optional[Dict[str, Any]],
) -> Tuple[Dict[str, Any], List[Any]]:
    """`project_lock.exclusive_access` for validate_only (minus `blocking`),
    and the matches behind it.

    Read-only runs are not gated (their guarded code never runs), so they
    report `required: False` like the real run's gate sees them. A syntax
    error also reports `required: False`; validate_only already fails that
    script at the syntax gate. `cert` is the preflight report's certification
    of this code (one certification, not a second one made here).
    """
    matches: List[Any] = []
    if write_enabled and code_tree is not None:
        matches = exclusive_access.detect_exclusive_only_operations(
            code, code_tree, cert or {}
        )
    return {
        "required": bool(matches),
        "operations": [m.to_dict() for m in matches],
    }, matches


def _queue_status_for_report(project_name: str) -> Dict[str, Any]:
    """`project_queue.queue_status` for a report; never raises, creates nothing."""
    try:
        return project_queue.queue_status(project_name)
    except Exception as exc:  # noqa: BLE001
        return {"enabled": None, "held": None, "holder": None, "waiting": None,
                "error": "{}: {}".format(type(exc).__name__, exc)}


async def _handle_validate_only(
    *,
    args: dict,
    code: str,
    project_name: str,
    write_enabled: bool,
    api_mode: str,
    op_id: str,
    seq: int,
    t_start: float,
) -> list[TextContent]:
    """Issue #49: run the full preflight + a read-only lock probe, then STOP.

    The gate list lives in preflight.gates.GATES (one `checks[]` entry per
    gate); do not restate its count here.

    Never opens the project, never spawns the subprocess. Reports ALL faults
    in one response (no short-circuit except syntax_error, which blocks the
    AST-dependent gates after it).
    """
    api_idx = get_api_index()
    # The shared request factory (also run_module's): validate_only predicts
    # the auto-fix run_module would make, as "would auto-fix" notes (#489).
    request = _build_preflight_request(
        args, code=code, write_enabled=write_enabled, api_mode=api_mode,
        auto_fix=True,
    )
    _pf_report = _run_validate_only_preflight(
        request, api_idx=api_idx, session_state_obj=session_state,
    )
    checks, writeability = _pf_report.checks(), _pf_report.writeability()
    _pf_cert = _pf_report.cert
    # The exclusive-access report uses the report's own code / tree / cert: one
    # coherent set. A syntax failure leaves code_tree None (the report then
    # says `required: False`). auto-fix runs only when not write_enabled and the
    # report below is only non-trivial when write_enabled, so these are the
    # submitted code in every case where they matter.
    code_tree = _pf_report.code_tree
    _pf_code = _pf_report.code

    # READ-ONLY project-lock probe -- never opens the project, just checks
    # for a stale/live .fwdata.lock file next to it.
    try:
        from ..project_discovery import find_lock_file
    except (ImportError, ValueError) as first_exc:
        try:
            from server.project_discovery import find_lock_file
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc
    try:
        _lock_path = find_lock_file(project_name) if project_name else None
    except Exception:
        _lock_path = None
    project_lock: Dict[str, Any] = {"locked": _lock_path is not None}
    if _lock_path is not None:
        project_lock["lock_file"] = str(_lock_path)

    # Issue #93 sweep follow-up (see specs/_archive/shared-mode-access/reviews/
    # cycle5-qc.md P1-2): `locked` above is bare .fwdata.lock existence,
    # the exact false positive CP3 exists to remove (a stale lock, or a
    # live open_shared holder, both leave a lock file on disk without
    # actually blocking a write). Additively enrich with the CP2 access
    # probe so callers can distinguish "a lock file exists" from "a write
    # would actually be refused", without changing what `locked` itself
    # means. Same defensive try/except + debug-log pattern as the CP3 fix
    # above: this is a read-only preflight report, never allowed to crash
    # on a probe failure.
    try:
        try:
            from ..project_access import probe_project_access
        except (ImportError, ValueError) as first_exc:
            try:
                from server.project_access import probe_project_access
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
        _access = probe_project_access(project_name) if project_name else None
        if _access is not None:
            project_lock["sharing_enabled"] = _access.sharing_enabled
            project_lock["probed"] = _access.probed
            project_lock["verdict"] = _access.verdict
            if _access.probed:
                # The one refusing set (pattern audit sweep 3): a copied
                # literal here could drift from the write ladder's.
                project_lock["blocking"] = _access.verdict in write_ladder.REFUSING_VERDICTS
            else:
                # Issue #118: projects directory unresolvable -- never assert
                # blocking:false; LCM remains the backstop at open time.
                project_lock["blocking"] = None
            project_lock["lock_note"] = (
                "locked reflects bare .fwdata.lock file existence on disk; "
                "blocking reflects whether the access probe would refuse a write."
            )
            # Exclusive-access gate (FR-009): report the refusal the real run
            # would give. The real run refuses `unknown` (probed=False) too,
            # so that verdict reports blocking:true, not null.
            _excl, _excl_matches = _exclusive_access_report(_pf_code, code_tree, write_enabled, _pf_cert)
            _excl_gated = bool(
                write_enabled
                and _excl["required"]
                and _access.verdict in exclusive_access.GATED_VERDICTS
            )
            if _excl_gated and all(m.conditional for m in _excl_matches):
                # Only WritingSystems.Ensure(): the same decision the real run
                # makes, from the same .fwdata read (no project open).
                _excl_plan = _plan_conditional_for(project_name, _excl_matches, code_tree)
                _excl["blocking"] = not _excl_plan.allowed
                _excl["conditional"] = True
                _excl["deferred_to_runtime"] = [m.to_dict() for m in _excl_plan.deferred]
                if _excl_plan.notes:
                    _excl["notes"] = list(_excl_plan.notes)
            else:
                _excl["blocking"] = _excl_gated
            project_lock["exclusive_access"] = _excl
            if _excl.get("conditional") and not _excl["blocking"]:
                project_lock["lock_note"] += (
                    " exclusive_access: the script's only exclusive-only calls are "
                    "WritingSystems.Ensure(), and the real run allows them"
                    + (
                        "; deferred_to_runtime calls are checked by flexicon "
                        "while the script runs."
                        if _excl["deferred_to_runtime"] else "."
                    )
                )
            elif _excl["blocking"]:
                project_lock["lock_note"] += (
                    " exclusive_access.blocking: this script changes writing "
                    "systems or custom fields while FieldWorks holds the project; "
                    "the real run is refused with requires_exclusive_access."
                )
    except Exception as exc:
        _lock_logger = get_operations_logger()
        if _lock_logger is not None:
            _lock_logger.debug(
                f"validate_only project_lock probe unavailable: {exc!r}"
            )
        # Probe unavailable: never assert blocking either way (#118).
        try:
            _excl, _ = _exclusive_access_report(_pf_code, code_tree, write_enabled, _pf_cert)
            _excl["blocking"] = None
            project_lock["exclusive_access"] = _excl
        except Exception as excl_exc:
            if _lock_logger is not None:
                _lock_logger.debug(
                    f"validate_only exclusive_access report unavailable: {excl_exc!r}"
                )

    all_passed = all(c.get("passed", False) for c in checks)
    status = "validated" if all_passed else "validation_failed"
    fault_gates = [c["gate"] for c in checks if not c.get("passed", False)]

    duration_s = time.monotonic() - t_start
    _log_validate_only_close(op_id, seq, duration_s, status, fault_gates)

    data: Dict[str, Any] = {
        KEY_STATUS: status,
        "validate_only": True,
        "checks": checks,
        "writeability": writeability,
        "project_lock": project_lock,
        # #499: validate_only never waits for the project's turn; it only reports it.
        "queue_status": _queue_status_for_report(project_name),
        "op_id": op_id,
        "session": session_state.summary(),
    }
    data = build_response_with_context(data, include_session=True)
    return [TextContent(type="text", text=json.dumps(data, indent=2, ensure_ascii=False))]


async def handle_start_module(args: dict) -> list[TextContent]:
    """Interactive wizard to start creating a new FlexTools module."""
    import platform

    # Gather environment info
    env_info = {
        "python_version": "{}.{}.{}".format(sys.version_info.major, sys.version_info.minor, sys.version_info.micro),
        "python_implementation": platform.python_implementation(),
        "platform": platform.system(),
        "can_use_modern_python": sys.version_info >= (3, 6),
    }

    # Check what parameters were provided
    provided = {k: v for k, v in args.items() if v is not None}

    # Define required and optional questions
    required_questions = []
    optional_questions = []

    if "module_name" not in provided:
        required_questions.append({
            "field": "module_name",
            "question": "What should the module be named?",
            "type": "string",
            "example": "Export Custom Data"
        })

    if "synopsis" not in provided:
        required_questions.append({
            "field": "synopsis",
            "question": "Provide a short description of what the module does:",
            "type": "string",
            "example": "Exports custom field data to a file"
        })

    if "api_target" not in provided:
        required_questions.append({
            "field": "api_target",
            "question": "Which API should the module target?",
            "type": "choice",
            "options": [
                {
                    "value": "flexicon",
                    "label": "Flexicon (Recommended)",
                    "description": "Modern Python wrappers with 99% documentation coverage and examples. Best for new modules. Use api_mode='flexicon' in searches."
                },
                {
                    "value": "flexlibs_stable",
                    "label": "FlexLibs Stable + LibLCM fallback",
                    "description": "Legacy Python wrappers (~40 functions) with LibLCM fallback for advanced features. Use api_mode='flexlibs_stable' in searches."
                },
                {
                    "value": "liblcm",
                    "label": "Pure LibLCM",
                    "description": "Direct C# API access via pythonnet. Maximum flexibility but requires .NET knowledge. Use api_mode='liblcm' in searches."
                }
            ],
            "recommended": "flexicon"
        })

    if "modifies_db" not in provided:
        required_questions.append({
            "field": "modifies_db",
            "question": "Will this module modify the FieldWorks database?",
            "type": "boolean",
            "hint": "Set to True if the module creates, updates, or deletes entries, senses, or other data."
        })

    if "domain" not in provided:
        required_questions.append({
            "field": "domain",
            "question": "What is the primary domain this module works with?",
            "type": "choice",
            "options": [
                {"value": "lexicon", "label": "Lexicon", "description": "Entries, senses, definitions, glosses"},
                {"value": "grammar", "label": "Grammar", "description": "Parts of speech, morphology, inflection"},
                {"value": "texts", "label": "Texts", "description": "Interlinear texts, discourse analysis"},
                {"value": "media", "label": "Media", "description": "Pictures, audio files, linked files"},
                {"value": "general", "label": "General", "description": "Project-wide operations, multiple domains"}
            ]
        })

    if args.get("modifies_db") and "include_dry_run" not in provided:
        required_questions.append({
            "field": "include_dry_run",
            "question": "Include a DRY_RUN safety mode? (Recommended for write operations)",
            "type": "boolean",
            "hint": "DRY_RUN mode shows what would happen without making changes. Useful for testing.",
            "recommended": True
        })

    # Optional question - only ask if no required questions remain
    if "test_project" not in provided:
        optional_questions.append({
            "field": "test_project",
            "question": "Do you have a FieldWorks test project to verify the script against?",
            "type": "string",
            "hint": "Provide the project name (e.g., 'Sena 3') or path. This helps verify the script works before running on production data.",
            "optional": True,
            "example": "Sena 3"
        })

    # If we have required questions, return them along with optional ones
    if required_questions:
        questions = required_questions + optional_questions
        payload = {
            KEY_STATUS: KEY_NEEDS_INPUT,
            "environment": env_info,
            KEY_PROVIDED: provided,
            "required_questions": required_questions,
            "optional_questions": optional_questions,
            KEY_QUESTIONS: questions,
            "instructions": "Please ask the user these questions and call start_module again with the answers. Optional questions can be skipped."
        }
        return json_response(
            build_response_with_context(payload, include_session=True)
        )

    # All questions answered - generate the template
    module_name = args["module_name"]
    synopsis = args["synopsis"]
    api_target = args["api_target"]
    modifies_db = args["modifies_db"]
    domain = args.get("domain", "general")
    include_dry_run = args.get("include_dry_run", False)
    test_project = args.get("test_project")

    # Build imports
    imports = ["from flextoolslib import *"]

    # Build helper code
    helpers = []
    if include_dry_run:
        helpers.append("""
#----------------------------------------------------------------
# Configuration

DRY_RUN = True  # Set to False to actually make changes
""")

    # Build main function body
    main_body_lines = []

    if modifies_db and include_dry_run:
        main_body_lines.append("""    if not modifyAllowed and not DRY_RUN:
        report.Error("This module requires write access.")
        return

    if DRY_RUN:
        report.Warning("DRY RUN mode - no changes will be made")
""")
    elif modifies_db:
        main_body_lines.append("""    if not modifyAllowed:
        report.Error("This module requires write access.")
        return
""")

    main_body_lines.append("""
    report.Info("Starting...")

    # TODO: Implement module logic

    report.Info("Done.")
""")

    # Combine main body
    main_body = "".join(main_body_lines)

    # Generate final template
    template = """#
#   {module_name}
#    - A FlexTools Module -
#
#   {synopsis}
#
#   API Target: {api_target}
#   Platforms: Python .NET and IronPython
#

{imports}
{helpers}
#----------------------------------------------------------------
# Documentation that the user sees:

docs = {{FTM_Name        : "{module_name}",
        FTM_Version     : 1,
        FTM_ModifiesDB  : {modifies_db},
        FTM_Synopsis    : "{synopsis}",
        FTM_Description :
\"\"\"
{synopsis}

<additional details here>
\"\"\" }}

#----------------------------------------------------------------
# The main processing function

def Main(project, report, modifyAllowed):
    \"\"\"
    Main entry point for the FlexTools module.

    Args:
        project: FLExProject instance providing access to the FieldWorks database
        report: Reporter object for logging (report.Info, report.Warning, report.Error)
        modifyAllowed: Boolean indicating if database modifications are permitted
    \"\"\"
{main_body}

#----------------------------------------------------------------

FlexToolsModule = FlexToolsModuleClass(Main, docs)

#----------------------------------------------------------------
if __name__ == '__main__':
    print(FlexToolsModule.Help())
""".format(
        module_name=module_name,
        synopsis=synopsis,
        api_target=api_target,
        imports="\n".join(imports),
        helpers="".join(helpers),
        modifies_db=modifies_db,
        main_body=main_body
    )

    # API-specific notes and search guidance
    api_notes = {
        "flexicon": {
            "search_mode": "flexicon",
            "tips": [
                "Use project.Senses.GetAll() to iterate senses",
                "Use project.CustomFields.GetValue/SetValue for custom fields",
                "Use project.Media.* for file operations",
                "Full documentation at 99% coverage with examples"
            ],
            "search_reminder": "Use api_mode='flexicon' when calling search_by_capability"
        },
        "flexlibs_stable": {
            "search_mode": "flexlibs_stable",
            "tips": [
                "Use project.LexiconAllEntries() to iterate entries",
                "More limited API (~40 functions)",
                "LibLCM fallback available for advanced features",
                "Compatible with older FlexTools installations"
            ],
            "search_reminder": "Use api_mode='flexlibs_stable' when calling search_by_capability (includes LibLCM fallback)"
        },
        "liblcm": {
            "search_mode": "liblcm",
            "tips": [
                "Direct access to C# LibLCM API via pythonnet",
                "Requires understanding of .NET and LibLCM architecture",
                "Most powerful but also most complex",
                "Use ILexEntry, ILexSense, etc. interface types"
            ],
            "search_reminder": "Use api_mode='liblcm' when calling search_by_capability"
        }
    }

    # Build next steps based on configuration
    next_steps = [
        "Save the template to your FlexTools Modules folder",
        "Replace TODO comments with your implementation",
    ]

    if include_dry_run:
        next_steps.append("Test with DRY_RUN=True first to verify behavior without making changes")

    if test_project:
        next_steps.append("Run the module against '{}' to verify it works correctly".format(test_project))
        next_steps.append("Check the FlexTools report output for any errors or warnings")
    else:
        next_steps.append("IMPORTANT: Test on a backup/sample project before running on production data")

    next_steps.append("Use search_by_capability to find specific API methods you need")

    # Build configuration output
    config = {
        "module_name": module_name,
        "synopsis": synopsis,
        "api_target": api_target,
        "modifies_db": modifies_db,
        "domain": domain,
        "include_dry_run": include_dry_run
    }
    if test_project:
        config["test_project"] = test_project

    api_info = api_notes.get(api_target, {})

    payload = {
        KEY_STATUS: KEY_COMPLETE,
        "environment": env_info,
        "configuration": config,
        KEY_TEMPLATE: template,
        "api_guidance": {
            "mode": api_target,
            "search_mode": api_info.get("search_mode", api_target),
            "search_reminder": api_info.get("search_reminder", ""),
            "tips": api_info.get("tips", [])
        },
        KEY_NEXT_STEPS: next_steps,
        "testing_reminder": "Always test FlexTools modules on a backup or sample project first!" if not test_project else None
    }
    # Issue #54 / mcp-modernization batch 2: success payloads need the envelope.
    return json_response(build_response_with_context(payload, include_session=True))


def _invalidate_sandbox_cache_after_write(project_name: str) -> None:
    """Invalidate the project's sandbox config cache (CP5 FR-026).

    The import is lazy (this module imports nothing from the sandbox at load
    time) and every failure -- an import error included -- is logged, never
    raised: a cache must never break run_module.
    """
    try:
        from ..sandbox.cache import invalidate

        invalidate(project_name)
    except Exception as exc:  # noqa: BLE001 -- must never break run_module
        op_logger = get_operations_logger()
        if op_logger is not None:
            with contextlib.suppress(Exception):
                op_logger.warning(
                    f"[SANDBOX] could not invalidate the config cache for "
                    f"'{project_name}' after a write run: {exc}"
                )


async def _release_own_worker_or_refuse(project_name: str, decision, *, op_id: Optional[str] = None):
    """Own idle parse worker -> release it and re-probe; own busy one ->
    refuse, naming it plainly. Neither ours -> unchanged (issue #223).

    `write_ladder.probe_write_access` is pure filesystem: it cannot tell
    this server's own parse worker (`flextools_try_word` /
    `flextools_parse_text`'s shared read worker, or the bounded measurement
    worker) apart from a genuinely foreign Python process holding the same
    `.fwdata.lock`. Both report as `held_by_other`. Mirrors filing's own
    handling of this (`handlers/parse/filing.py:_held_by_own_read_worker` and the
    release around L1700), generalized to any of the pool's roles and
    shared through `parse/own_worker.py` so the two write gates cannot
    answer "is this ours?" differently.

    Called only from the point where a refusal would actually be issued
    (after `run_module`'s confirmation gate), never from the earlier probe
    used to build the confirmation preview -- releasing there would tear
    down a warm worker under an unconfirmed, maybe-never-submitted call.

    STILL NEEDED AFTER THE #223 SCOPE CHANGE (the worker now releases the
    project itself the instant its queue goes idle --
    `parse/worker_main.py`'s `ParseWorker._release_if_idle` -- rather than
    holding it for the rest of `DEFAULT_IDLE_TIMEOUT_SECONDS`). Two gaps
    that self-release does not close on its own:
      (1) the busy case -- a write landing WHILE a parse is genuinely
          running still needs this function's refusal, which is now this
          function's PRIMARY remaining job rather than a secondary one;
      (2) a small race window between a result going out and the worker's
          own next idle check (`_POLL_INTERVAL_SECONDS`, 50ms) -- a write
          landing in that window still sees `held_by_other` and still
          needs the idle-release branch below on non-shared projects, just
          for a far smaller window than the up-to-600s gap this originally
          closed.
      (3) on shared projects, an idle own worker is left running and the
          write proceeds anyway (L-0 coexistence, mirroring filing's gate) --
          the probe's `held_by_other` is cleared without a release.

    Returns `(refusal_response, decision)`:
      * own worker, busy   -> `(refusal_response, decision)` (unchanged
        decision; caller returns the refusal as-is).
      * own worker, idle   -> `(None, new_decision)`, released and
        re-probed. Any holder remaining in `new_decision` is genuine.
      * not our worker     -> `(None, decision)`, unchanged.

    THE CHECK AND THE RELEASE ARE NOW ONE ATOMIC CALL (#223 QC P1): a
    separate `worker_busy()` check followed by a separate `release_worker()`
    left a real `await` gap (worker teardown) between "found idle" and
    "popped from the pool", long enough for a run that had just registered
    itself to grab this same worker and have it torn down mid-parse.
    `release_worker_if_idle` re-checks busyness under the pool's own lock
    at the moment of the pop, closing that gap (see
    `WorkerPool.release_if_idle`'s docstring for why registration order
    makes that sufficient rather than just narrower).
    """
    try:
        from ..parse import own_worker as _own_worker
    except (ImportError, ValueError) as first_exc:
        try:
            from server.parse import own_worker as _own_worker
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc
    try:
        from .parse import peek_runner
    except (ImportError, ValueError) as first_exc:
        try:
            from server.handlers.parse import peek_runner
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc

    runner = peek_runner()
    if runner is None:
        return None, decision

    # Issue #315: the decision itself lives in parse/own_worker.py, shared
    # with filing's confirmed gate so the two cannot drift; only the
    # response shapes are built here.
    outcome, role, decision = await _own_worker.settle_own_worker_hold(
        runner, project_name, decision, write_ladder.probe_write_access
    )
    if outcome == _own_worker.BUSY:
        message, fields = _own_worker.busy_own_worker_refusal(
            runner, project_name, role, decision, "resubmit the write"
        )
        return error_response("project_locked", message, **fields, op_id=op_id), decision
    if outcome == _own_worker.COEXISTS:
        # Mirror filing's confirmed gate (handlers/parse/filing.py row 11): on a
        # shared project our read worker coexists with a writable open, so
        # do not release it first -- the probe's `held_by_other` is our own
        # worker, not a foreign collision (issue #223, second repro).
        return None, write_ladder.AccessDecision(
            project_name=project_name,
            access=decision.access,
            verdict=_own_worker.HELD_BY_OWN_READ_WORKER,
            refusal=None,
        )
    # NOT_OURS: unchanged. RELEASED: re-probed (or, if the re-probe failed,
    # the decision as it stood before, so it reads as "still refused with
    # the original detail" rather than crashing the write gate).
    return None, decision


def _with_queue_block(response: Any, queue_box: Dict[str, Any]) -> Any:
    """Add ``queue`` to a run_module response that waited (#499, D5). One place for all returns.

    ``queue_box["queue"]`` is set for a refusal (project_busy); otherwise the
    turn's own block is used. A response that did not wait is returned as is.
    """
    block = queue_box.get("queue")
    turn = queue_box.get("turn")
    if block is None and turn is not None:
        try:
            block = turn.queue_block()
        except Exception:  # noqa: BLE001 - never lose the response
            block = None
    if block is None:
        return response
    try:
        data = json.loads(response[0].text)
        if not isinstance(data, dict):
            return response
        data["queue"] = block
        return json_response(data)
    except Exception:  # noqa: BLE001
        return response


async def handle_run_module(args: dict) -> list[TextContent]:
    """Execute code against a FieldWorks project (see `_handle_run_module_impl`).

    Thin wrapper (#499): it owns the one place that stamps the ``queue`` block
    and the last-resort release of the project's turn, whatever way the run
    ends (the impl releases it too; releasing twice is safe).
    """
    queue_box: Dict[str, Any] = {"turn": None, "queue": None}
    try:
        response = await _handle_run_module_impl(args, queue_box)
    finally:
        _turn = queue_box.get("turn")
        if _turn is not None:
            _turn.release()
    return _with_queue_block(response, queue_box)


async def _handle_run_module_impl(args: dict, queue_box: Dict[str, Any]) -> list[TextContent]:
    """Execute code (snippet or full module) against a FieldWorks project.

    Accepts:
    - Minimal snippets: entries = project.LexEntry.GetAll()
    - Full modules: def Main(project, report, modifyAllowed): ...
    - Anything in between

    If code defines Main(), it will be called. Otherwise, code runs as-is.
    """
    # Get code from parameter (unified interface)
    code = args.get("code")
    if not code:
        # Fallback for backwards compatibility (shouldn't happen)
        code = args.get("module_code") or args.get("operations", "")

    # Use session state as fallback for project and write settings.
    # An explicit None from args also falls back to session state, so the value
    # passed to the subprocess is always a proper bool (not None).
    # Issue #311: normalize first -- a punctuation-only name ("``") is treated
    # as omitted (session fallback), and "`Sena 3`" is unwrapped to "Sena 3".
    try:
        from ..project_discovery import normalize_project_name, project_not_found_fields
    except (ImportError, ValueError) as first_exc:
        try:
            from server.project_discovery import normalize_project_name, project_not_found_fields
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc
    _raw_project_name = args.get("project_name")
    project_name = normalize_project_name(_raw_project_name) or session_state.get_project()
    write_enabled_arg = args.get("write_enabled")
    write_enabled = bool(write_enabled_arg if write_enabled_arg is not None else session_state.is_write_enabled())
    api_mode = session_state.get_mode()
    # user_intent (issue #18) is optional LLM-provided context paraphrasing
    # the human's actual request. Logged on the Start block; never required.
    user_intent = args.get("user_intent")
    # Issue #335: remember intent + code for the recipe pointers on failure
    # and the recipe_hint on the final response.
    _RUN_RECIPE_CONTEXT.set({
        "user_intent": user_intent,
        "code": code or "",
        "recipe_hint": _recipes_module().recipe_hint_for_run(user_intent, code or ""),
    })
    # user_request (diagnostic-report feature, spec section 4): optional
    # per-op VERBATIM override. Falls back to the turn-level value captured
    # by flextools_start (session_state.get_user_request()) when this op
    # didn't pass its own; _log_operation_start further falls back to
    # user_intent when both are empty. Issue #318: concurrent agents pass
    # their flextools_start session_id so the fallback resolves to their own
    # turn-level request, not whichever agent started last.
    user_request = args.get("user_request") or session_state.get_user_request(
        args.get("session_id")
    )
    # max_info_messages (issue #25): cap the number of report.Info messages
    # returned to the LLM. Default 100 (first 50 + last 50 + truncation marker).
    # 0 disables the cap. Warnings/errors are NEVER capped regardless.
    max_info_messages = int(args.get("max_info_messages", 100))
    # Issue #28: precompute code size for the retry-loop / size-oscillation
    # detector. Same byte count used at every rejection / runtime-failure site.
    _code_size_bytes = len(code.encode("utf-8", errors="replace")) if code else 0
    # Issue #498 follow-up: set once the runner subprocess has returned; the
    # commit status is the runner's own COMMIT_STATUS line (None = unknown).
    # _runner_may_have_launched is set just before the launch block, so any
    # failure from then on reports a write status (null until the runner's
    # commit line is parsed). _execution_result_ref holds the runner's result
    # from the moment it is parsed so a later server-side failure keeps it.
    _runner_may_have_launched = False
    _runner_commit_status = None
    _execution_result_ref = None
    # Issue #334: fingerprint the submission so a byte-identical resubmit of
    # just-rejected code is called out on its first repeat.
    session_state.begin_submission(
        hashlib.sha256(code.encode("utf-8", errors="replace")).hexdigest() if code else "",
        _code_size_bytes,
    )
    # Validate project_name is available BEFORE assigning an op_id -- without
    # both code and project the call isn't really an "operation" worth logging
    # as a full Start/End block. But we still WARN so the .log records what
    # the LLM tried and why we bounced it -- otherwise these pre-op rejects
    # leave no trace and a "user keeps hitting project_name_required" debug
    # has no .log evidence.
    if not project_name:
        get_operations_logger().warning(
            "[PRE-OP REJECT] project_name_required: no project_name in args or session"
            + (f" (ignored non-name project_name={_raw_project_name!r})" if _raw_project_name else "")
        )
        return error_response(
            "project_name_required",
            "No project specified. Either set project_name in start() or provide it directly.",
            session=session_state.summary(),
            **_available_projects_payload(),
        )

    # Fuzzy resolution: autocorrect case/whitespace-only typos, return an
    # error with suggestions for bigger mismatches. Runs BEFORE the op_id
    # block so unresolvable names don't pollute the operation log.
    try:
        from ..project_discovery import resolve_or_explain
    except (ImportError, ValueError) as first_exc:
        try:
            from server.project_discovery import resolve_or_explain
        except (ImportError, ValueError) as second_exc:
            raise second_exc from first_exc
    resolved, _resolve_err = resolve_or_explain(project_name)
    if _resolve_err:
        get_operations_logger().warning(
            f"[PRE-OP REJECT] {_resolve_err['error_code']}: "
            f"project_name={project_name!r} reason={_resolve_err.get('reason')!r}"
        )
        return error_response(
            _resolve_err["error_code"],
            _resolve_err["message"],
            session=session_state.summary(),
            **project_not_found_fields(_resolve_err),
        )
    if resolved:
        try:
            from ...project_adoption import adopt_resolved_project
        except (ImportError, ValueError) as first_exc:
            try:
                from project_adoption import adopt_resolved_project
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc
        project_name = adopt_resolved_project(
            session_state,
            resolved,
            log_context="flextools_run_module",
        )

    # === Operation logging begins here ===
    # Every code-bearing call gets an op_id and a Start block, regardless of
    # whether it later passes pre-flight. The user wants ALL attempted ops
    # visible in the .log so a "what did the LLM try" reconstruction is possible.
    seq, op_id = _next_op_id()
    t_start = time.monotonic()

    # Issue #49: validate_only mode -- run the full preflight (plus a
    # read-only project-lock probe) and STOP. Diverted here, before the
    # normal ast.parse()/SyntaxError early-return below, because validate_only
    # must surface a syntax failure as a `checks[]` entry (gate 1) rather than
    # the standard syntax_error rejection -- and must never open the project
    # or spawn the subprocess.
    if args.get("validate_only", False):
        _log_operation_start(
            op_id, seq, project_name, write_enabled, code, "validate_only",
            user_intent=user_intent,
            user_request=user_request,
        )
        return await _handle_validate_only(
            args=args,
            code=code,
            project_name=project_name,
            write_enabled=write_enabled,
            api_mode=api_mode,
            op_id=op_id,
            seq=seq,
            t_start=t_start,
        )

    # Parse AST early; we need it to classify the source kind on the Start line.
    code_tree: Optional[ast.AST]
    try:
        code_tree = ast.parse(code)
        source_kind = _classify_code_source(code, code_tree)
    except SyntaxError as syn_exc:
        code_tree = None
        source_kind = "parse_failed"
        _log_operation_start(
            op_id, seq, project_name, write_enabled, code, source_kind,
            user_intent=user_intent,
            user_request=user_request,
            session_id=getattr(session_state, "session_id", "") or "",
        )
        _log_preflight_reject(
            op_id, seq, time.monotonic() - t_start,
            "syntax_error",
            _pf_helpers.syntax_error_log_detail(syn_exc.lineno, syn_exc.msg),
        log_dir_fn=get_log_dir,
        )
        return _attach_assistance_if_loop(
            error_response(
                "syntax_error",
                _pf_helpers.syntax_error_message(syn_exc.lineno, syn_exc.msg),
                line_number=syn_exc.lineno,
                guidance=_pf_helpers.SYNTAX_ERROR_GUIDANCE,
                op_id=op_id,
            ),
            error_code="syntax_error",
            code_size_bytes=_code_size_bytes,
        )

    # Canonical Operation Start block (with source_kind). Casting details are
    # appended as their own line after the casting validator runs.
    _log_operation_start(
        op_id, seq, project_name, write_enabled, code, source_kind,
        user_intent=user_intent,
        user_request=user_request,
        session_id=getattr(session_state, "session_id", "") or "",
    )

    # === PREFLIGHT: the shared module runs every gate (ADR-0001) ===
    # The module checks and returns data: the first rejection, the session
    # updates the real run would make, the final (possibly auto-fixed) code.
    # Everything that WRITES (session updates), LOGS or shapes the response
    # stays here. A syntax error was already answered above (it precedes the
    # Start block), so the syntax gate always passes here.
    api_idx = get_api_index()
    request = _build_preflight_request(
        args, code=code, write_enabled=write_enabled, api_mode=api_mode,
        auto_fix=True,
    )
    env = _preflight_env(api_idx)
    report = preflight(request, env)
    logger = get_operations_logger()
    for _level, _text in report.fix_log:
        getattr(logger, _level)(_text)
    # An accepted auto-fix replaces the code for everything below.
    code = report.code
    code_tree = report.code_tree
    cud_info = report.cud_info
    cert = report.cert
    _auto_fixes_applied: Optional[List[Dict[str, Any]]] = report.auto_fixes
    _auto_fix_note: Optional[str] = report.auto_fix_note

    # What a real run (which stops at the first reject) would have done up to
    # and including the first reject: telemetry, logs, session writes.
    _reached = {o.gate: o for o in report.reached}
    _refl = _reached.get("reflection_bypass")
    if _refl is not None and op_id:
        stash_merge(
            op_id,
            reflection_bypass_count=int(_refl.data.get("reflection_bypass_count") or 0),
        )
    _casting_out = _reached.get("casting")
    if _casting_out is not None:
        for _level, _text in _casting_out.data.get("warn_log", ()):
            getattr(logger, _level)(_text)
    if "api_discovery_required" in _reached:
        _log_discovery_gate_notes(
            request, args, session_state, write_enabled=write_enabled,
            stateless=env.host.stateless_mode())
    apply_session_updates(
        session_state, report.session_updates,
        api_index=api_idx, code_size_bytes=_code_size_bytes,
    )

    _first_reject = report.first_reject
    if _first_reject is not None:
        rejection = report.render_first_reject(op_id, session_state.summary())
        if rejection.kind == "redirect":
            # Issue #80: a read-only run with APIs it could not auto-resolve is
            # a gentle redirect, not an error. Grants were applied above.
            still_undiscovered = rejection.redirect["undiscovered"]
            inline = _pf_helpers.inline_discovery_docs(
                list(dict.fromkeys(
                    still_undiscovered
                    + (rejection.redirect.get("imported_undiscovered") or [])
                )),
                api_idx,
            )
            cap_query = _build_capability_query(
                code_tree, still_undiscovered, user_intent
            )
            capability_suggestions = _search_capability_inline(cap_query, api_idx)
            return _graceful_discovery_redirect(
                op_id=op_id,
                seq=seq,
                duration_s=time.monotonic() - t_start,
                reason="undiscovered_entity",
                message=(
                    "I couldn't auto-resolve every API your code uses "
                    f"({', '.join(still_undiscovered)}), so I looked up what I "
                    "could -- see _inline_discovery"
                    + (" and capability_suggestions" if capability_suggestions else "")
                    + ". Apply those shapes and resubmit. Your code was NOT run "
                    "(this is a workflow redirect, not an error). Calling "
                    "get_object_api / search_by_capability first avoids this hop."
                ),
                undiscovered=still_undiscovered,
                inline=inline,
                capability_suggestions=capability_suggestions,
                code_size_bytes=_code_size_bytes,
            )
        for _level, _text in rejection.log_notes:
            getattr(logger, _level)(_text)
        if rejection.writeability is not None:
            _log_writeability_reject(*rejection.writeability)
        _log_kwargs: Dict[str, Any] = {}
        if rejection.casting_issues is not None:
            # Diagnostic-report CP2: a real per-issue signature, so two
            # unrelated casting issues in one turn do not collapse into a
            # single false recurrence.
            _log_kwargs["casting_signature"] = compute_casting_signature(
                rejection.casting_issues)
        _log_preflight_reject(
            op_id, seq, time.monotonic() - t_start,
            rejection.error_code,
            rejection.log_detail,
            log_dir_fn=get_log_dir,
            **_log_kwargs,
        )
        # Issue #28: wrap the rejection with the retry-loop detector so
        # repeated failures surface _assistance hints.
        return _attach_assistance_if_loop(
            error_response(rejection.error_code, rejection.message, **rejection.extras),
            error_code=rejection.error_code,
            code_size_bytes=_code_size_bytes,
        )

    # Issue #47 accumulators: populated when read-only auto-discovery fired
    # (the grants themselves were applied above).
    _auto_discovered_entities: Optional[List[str]] = None
    _auto_discovery_inline: Optional[Dict[str, Any]] = None
    _discovery_note: Optional[str] = None
    _undiscovered_out = report.outcome("undiscovered_entity")
    _qualifying = (_undiscovered_out.data.get("auto_discovered") if _undiscovered_out else None)
    if _qualifying:
        _auto_discovered_entities = _qualifying
        _auto_discovery_inline = _pf_helpers.inline_discovery_docs(
            _qualifying, api_idx, limit=_pf_helpers.AUTO_DISCOVER_CAP
        )
        _discovery_note = (
            f"Auto-discovered {len(_qualifying)} entity/entities on this "
            f"READ-ONLY run: {', '.join(_qualifying)}. "
            f"These entities will re-trigger the undiscovered_entity gate "
            f"on the first WRITE run (write-gate isolation, issue #47). "
            f"Call flextools_get_object_api to promote them to validated_apis."
        )
        logger.info(
            f"[AUTO-DISCOVER] read-only: granted {_qualifying} (cap={_pf_helpers.AUTO_DISCOVER_CAP})"
        )

    timeout_seconds = args.get("timeout_seconds", 300)

    # Operation Start was logged at the top of handle_run_module; now that
    # pre-flight has passed, append the casting telemetry and an explicit
    # "preflight passed" marker so a failure later in the subprocess can be
    # told apart from a failure that never made it past validation.
    #
    # NO INJECTION TIER IS REPORTED, because nothing is injected. This used
    # to read `Preflight: passed (tier=full)` while injecting nothing -- a
    # log line that answered the reader's question with something untrue.
    # The casting DETECTION below is real and stays: `casting_issues` is
    # what pre-flight actually found.
    casting_issues = (_casting_out.data.get("casting_issues") if _casting_out else None) or []
    _pf_helpers.log_casting_issues_to_logger(
        logger,
        casting_issues,
        summary=_pf_helpers.casting_summary_detected(len(casting_issues)),
    )
    logger.info("Preflight:       passed")

    # Build warnings
    warnings = []
    if api_mode != EXECUTION_API_MODE:
        warnings.append(
            f"[api_mode] Session api_mode is {api_mode!r}, but flextools_run_module "
            f"executes with {EXECUTION_API_MODE!r} imports. Write flexicon-compatible "
            "code for execution; use your selected mode when searching APIs and "
            "matching imports in preflight."
        )
    if write_enabled:
        warnings.extend([
            "*** WRITE MODE ENABLED ***",
            "Changes WILL be made to the database!",
            "Make sure you have a backup of your project!",
            ""
        ])
    else:
        warnings.extend([
            "Running in READ-ONLY mode (dry-run)",
            "No changes will be made to the database.",
            "Set write_enabled=True to enable modifications.",
            ""
        ])

    # Non-blocking advisories, in run_module's explicit warning order (not
    # the gate order). A write-enabled run with an hvo / AddCustomField /
    # reflection / double-Main risk was rejected above, so reaching here with
    # one set means the run is read-only.
    for _gate in RM_WARNING_ORDER:
        _outcome = report.outcome(_gate)
        _lines = _outcome.data.get("warning_lines") if _outcome else None
        if _lines:
            warnings.extend(_lines)
            warnings.append("")

    # Create the runner script that will be executed in a subprocess
    # (Large script template - hardcoded imports to avoid placeholder/indentation issues)
    runner_script = '''# -*- coding: utf-8 -*-
"""FlexTools Module Runner - Generated by FlexToolsMCP"""
import sys
import json
import os
import traceback
import types

# Reconfigure stdout/stderr to UTF-8 BEFORE any print() runs.
# Without this, messages containing non-cp1252 characters (Yi, IPA, tones, ...)
# raise UnicodeEncodeError mid-print, killing the result-marker output and
# producing a silent failure. Must run before SimpleReporter prints anything.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    # reconfigure is Python 3.7+; fall back for older runtimes / detached streams.
    import codecs
    if getattr(sys.stdout, "buffer", None):
        sys.stdout = codecs.getwriter("utf-8")(sys.stdout.buffer, errors="replace")
    if getattr(sys.stderr, "buffer", None):
        sys.stderr = codecs.getwriter("utf-8")(sys.stderr.buffer, errors="replace")

# Create fake flextoolslib module
flextoolslib = types.ModuleType('flextoolslib')

# FlexTools module documentation keys
flextoolslib.FTM_Name = "FTM_Name"
flextoolslib.FTM_Version = "FTM_Version"
flextoolslib.FTM_ModifiesDB = "FTM_ModifiesDB"
flextoolslib.FTM_Synopsis = "FTM_Synopsis"
flextoolslib.FTM_Description = "FTM_Description"
flextoolslib.FTM_Help = "FTM_Help"

# Minimal FlexToolsModuleClass
class FlexToolsModuleClass:
    def __init__(self, runFunction=None, docs=None, configuration=None):
        self.runFunction = runFunction
        self.docs = docs or {}
        self.configuration = configuration or []

    def Run(self, project, report, modifyAllowed=False):
        if self.runFunction:
            self.runFunction(project, report, modifyAllowed)

    def Help(self):
        return self.docs.get(flextoolslib.FTM_Description, "")

flextoolslib.FlexToolsModuleClass = FlexToolsModuleClass
sys.modules['flextoolslib'] = flextoolslib

# Simple Reporter Class - mimics FLExTools FTReporter
# Outputs to console AND collects messages for structured response
class SimpleReporter:
    INFO = 0
    WARNING = 1
    ERROR = 2
    BLANK = 3
    TYPE_NAMES = ["INFO", "WARNING", "ERROR", "BLANK"]
    MAX_MESSAGES = 10000  # Prevent unbounded memory growth from verbose operations

    def __init__(self, max_messages=None):
        self.messages = []
        self.messageCounts = [0, 0, 0, 0]
        self.max_messages = max_messages or self.MAX_MESSAGES
        self.dropped_message_count = 0

    def _report(self, msg_type, msg, ref=None):
        if msg is not None and not isinstance(msg, str):
            msg = _ro_safe_repr(msg)
        # Issue #498: a non-JSON ref is reported as its repr NOW (LCM objects
        # are dead after CloseProject), so the final dump cannot fail on it.
        ref = _ro_report_ref(ref)

        # Enforce message buffer limit (keep most recent messages)
        if len(self.messages) < self.max_messages:
            self.messages.append({
                "type": self.TYPE_NAMES[msg_type],
                "message": msg,
                "ref": ref
            })
        else:
            # Buffer full - drop oldest message and track it
            self.messages.pop(0)
            self.messages.append({
                "type": self.TYPE_NAMES[msg_type],
                "message": msg,
                "ref": ref
            })
            self.dropped_message_count += 1

        self.messageCounts[msg_type] += 1

        # Print to console for immediate feedback (transparent reporting)
        # (a broken console must never raise into the user's script)
        if msg_type == self.INFO:
            _ro_safe_print("[INFO] {}".format(msg))
        elif msg_type == self.WARNING:
            _ro_safe_print("[WARN] {}".format(msg))
        elif msg_type == self.ERROR:
            _ro_safe_print("[ERROR] {}".format(msg))
        elif msg_type == self.BLANK:
            _ro_safe_print("")

        # Print reference if provided
        if ref:
            _ro_safe_print("       {}".format(ref))

    def Info(self, msg, ref=None):
        self._report(self.INFO, msg, ref)

    def Warning(self, msg, ref=None):
        self._report(self.WARNING, msg, ref)

    def Error(self, msg, ref=None):
        self._report(self.ERROR, msg, ref)

    def Blank(self):
        self._report(self.BLANK, "", None)

    def Debug(self, msg, ref=None):
        """Debug messages (only printed if DEBUG env var set)"""
        if msg is not None and not isinstance(msg, str):
            msg = _ro_safe_repr(msg)
        ref = _ro_report_ref(ref)

        # Enforce message buffer limit for debug messages too
        if len(self.messages) < self.max_messages:
            self.messages.append({
                "type": "DEBUG",
                "message": msg,
                "ref": ref
            })
        else:
            # Buffer full - drop oldest message
            self.messages.pop(0)
            self.messages.append({
                "type": "DEBUG",
                "message": msg,
                "ref": ref
            })
            self.dropped_message_count += 1

        import os
        if os.getenv("DEBUG"):
            _ro_safe_print("[DEBUG] {}".format(msg))
            if ref:
                _ro_safe_print("        {}".format(ref))

    def ProgressStart(self, max_val, msg=None):
        pass

    def ProgressUpdate(self, value):
        pass

    def ProgressStop(self):
        pass

    def FileURL(self, fname):
        import pathlib
        return pathlib.Path(os.path.abspath(fname)).as_uri()

    def Result(self, data):
        """Issue #35: return structured data from a user script.

        Serializes `data` as JSON and stores it for inclusion in the response
        envelope under `result_data`. Multiple calls overwrite (last-wins).
        Size cap: 1 MB serialized. Raises ValueError if exceeded.
        """
        payload = _ro_user_result_text(data, 1 * 1024 * 1024)  # 1 MB
        _ro_emit_user_result(payload)


def _maybe_refresh_from_disk(project):
    # Issue #147: a foreign FLEx save while this runner holds the project open
    # leaves the in-memory cache stale; reconcile before CloseProject() commits.
    if not WRITE_ENABLED or project is None:
        return
    try:
        import flexicon

        if "refresh-from-disk" not in getattr(flexicon, "CAPABILITIES", ()):
            return
        refresh = getattr(project, "RefreshFromDisk", None)
        if callable(refresh):
            refresh()
    except Exception:
        pass


def run_module():
    result = {
        "success": False,
        "project": PROJECT_NAME,
        "write_enabled": WRITE_ENABLED,
        "messages": [],
        "summary": {},
        "error": None
    }

    project = None
    # Issue #498: commit-status inputs. _script_started is set immediately
    # before exec(MODULE_CODE) (a bare script writes during that exec);
    # _ui_injected only when HeadlessLcmUI was passed to OpenProject.
    _script_started = False
    _ui_injected = False
    # #499: True once a READ runner has detached from its project (then its
    # close runs under a 60 s watchdog that emits the result before exiting).
    _rd_detached = False

    # Create reporter early: setup steps below (the ui= fallback check) need
    # somewhere visible to report a degraded-but-working state, and the
    # OpenProject failure path also benefits from returning any such warning.
    report = SimpleReporter()

    try:
        # API Mode-specific imports
        from flexicon import FLExInitialize, FLExCleanup, FLExProject

        # Issue #96 (A-8) / #148: inject HeadlessLcmUI when flexicon advertises
        # ui-injection. flexicon >=4.8 defaults ui=None to HeadlessLcmUI
        # (flexicon #285); the pre-4.8 hazard was WinForms FwLcmUI modal dialogs
        # in a headless subprocess (flexicon #238). Probe CAPABILITIES instead of
        # importing flexicon.code.headless_ui (internal path; top-level export
        # since 4.8.0).
        import flexicon as _flexicon_pkg
        _UI_CAPS = getattr(_flexicon_pkg, "CAPABILITIES", frozenset())
        if "ui-injection" in _UI_CAPS:
            try:
                from flexicon import HeadlessLcmUI
                _lcm_ui = HeadlessLcmUI()
            except ImportError:
                _lcm_ui = None
                report.Warning(
                    "flexicon advertises ui-injection but HeadlessLcmUI is not "
                    "importable from the top-level flexicon package; OpenProject "
                    "will omit ui= and use flexicon's default LcmUI."
                )
        else:
            _lcm_ui = None
            report.Warning(
                "This flexicon build does not advertise ui-injection in "
                "CAPABILITIES; OpenProject will omit ui= and use flexicon's "
                "default LcmUI."
            )

        FLExInitialize()

        # Issue #302: a process that died holding the global writing-system
        # store mutex leaves it abandoned, and every later LcmCache.Dispose
        # then fails with AbandonedMutexException (and re-abandons it on
        # exit). Clear a stale one before opening. Best-effort, never fatal.
        try:
            _ws_mutex_state = clear_stale_ws_mutex()
            result["stale_ws_mutex_cleared"] = bool(_ws_mutex_state.get("cleared"))
            if _ws_mutex_state.get("cleared"):
                report.Warning(
                    "Cleared a stale (abandoned) global writing-system mutex "
                    "left by an earlier process (issue #302)."
                )
        except Exception:
            result["stale_ws_mutex_cleared"] = False

        # Issue #159: the `ui=` kwarg only exists on flexicon builds >=4.4.0
        # (OpenProject(..., ui=None)); on older builds passing it -- even as
        # ui=None -- raises TypeError and kills the session's very first
        # operation ("got an unexpected keyword argument 'ui'"). Probe the
        # INSTALLED signature in THIS process, not in the server process: the
        # subprocess venv can hold a different flexicon than the server's, so
        # a server-side probe could approve a kwarg that fails here. Broad
        # except so any introspection failure (uninspectable method, no
        # flexicon) degrades to omitting `ui=` -- matching this repo's
        # graceful-degrade-with-visible-warning convention for flexicon skew.
        try:
            import inspect
            _openproject_accepts_ui = "ui" in inspect.signature(FLExProject.OpenProject).parameters
        except Exception:
            _openproject_accepts_ui = False

        # Open project
        project = FLExProject()
        try:
            # Issue #144: CP1 / issue #92's premise (undoable=True opens no
            # envelope and every mutating call raises) is false on flexicon
            # builds that advertise the "per-operation-uow" capability: under
            # undoable=True, OpenProject() itself opens no session-long task
            # BECAUSE each mutation opens its own named task instead
            # (FLExProject.py's `writeEnabled and self._undoable` branch) --
            # nothing raises. Probe for that capability using the exact
            # one-line form flexicon's own docstring prescribes for this
            # consumer (flexicon/__init__.py).
            #
            # When CAPABILITIES is missing or lacks the token, _undoable is
            # False -- byte-identical to the old hardcoded behaviour. Under
            # the declared pyflexicon floor that branch is unreachable; it
            # remains as defence-in-depth for unsupported installs. Issue
            # #153: surface the resolved mode on the result so a silent
            # non-undoable degradation cannot hide behind a successful run.
            import flexicon
            _CAPS = getattr(flexicon, "CAPABILITIES", frozenset())
            _undoable = "per-operation-uow" in _CAPS
            # Issue #153: machine-readable mode flags. timestamps_updated
            # tracks DateModified stamping, which rides the same undoable
            # path (absent under the legacy session envelope).
            result["undoable"] = _undoable
            result["timestamps_updated"] = _undoable
            if not _undoable:
                report.Warning(
                    "OpenProject chose undoable=False: this flexicon build "
                    "does not advertise CAPABILITIES 'per-operation-uow'. "
                    "DateModified will not be stamped and mid-operation "
                    "exceptions will not roll back. Supported installs "
                    "(the declared pyflexicon floor) always advertise this "
                    "capability; this fallback is defence-in-depth for "
                    "unsupported installs (issue #153)."
                )
            if _openproject_accepts_ui:
                project.OpenProject(projectName=PROJECT_NAME, writeEnabled=WRITE_ENABLED, undoable=_undoable, ui=_lcm_ui)
                _ui_injected = _lcm_ui is not None
            else:
                report.Warning(
                    "this flexicon build's OpenProject() does not accept the "
                    "ui= argument; opening with this build's default LCM UI "
                    "instead (issue #159)."
                )
                project.OpenProject(projectName=PROJECT_NAME, writeEnabled=WRITE_ENABLED, undoable=_undoable)
        except Exception as e:
            result["error"] = "Failed to open project '{}': {}".format(PROJECT_NAME, str(e))
            result["messages"] = report.messages
            result["summary"] = {
                "info_count": report.messageCounts[SimpleReporter.INFO],
                "warning_count": report.messageCounts[SimpleReporter.WARNING],
                "error_count": report.messageCounts[SimpleReporter.ERROR],
                "total_messages": len(report.messages)
            }
            return result

        # #499 (T015): a READ run lets go of its project right after the open
        # (sharing ON only; otherwise the outcome is "not_shared" and nothing is
        # touched) and tells the server, which then frees the project's turn.
        if not WRITE_ENABLED:
            def _rd_reopen():
                _p = FLExProject()
                if _openproject_accepts_ui:
                    _p.OpenProject(projectName=PROJECT_NAME, writeEnabled=False, undoable=_undoable, ui=_lcm_ui)
                else:
                    _p.OpenProject(projectName=PROJECT_NAME, writeEnabled=False, undoable=_undoable)
                return _p

            project, _rd_detached, _rd_outcome, _rd_error = _rd_detach_after_open(project, _rd_reopen)
            if _rd_error:
                result["error"] = "Failed to open project '{}': {}".format(PROJECT_NAME, _rd_error)
                result["messages"] = report.messages
                return result
            if _rd_outcome not in (DETACH_DETACHED, DETACH_NOT_SHARED, DETACH_UNKNOWN_BACKEND):
                report.Warning(
                    "The read could not detach from the project ({}); the project stays "
                    "attached until this run ends. {}".format(_rd_outcome, " ".join(_RD_LOG))
                )

        # FLEx uses '***' as placeholder for empty/unset multilingual string values
        FLEX_EMPTY_PLACEHOLDER = "***"

        def is_empty_multistring(text):
            """Return True if `text` represents an empty/unset FLEx multistring.

            Accepts EITHER an already-resolved Python str (e.g. from a
            flexicon Operations method like GetGloss()/GetDefinition()) OR a
            raw LCM multistring/tsstring object obtained via direct C# field
            access (e.g. `sense.Gloss`, `form.Form`). A non-str input is
            resolved to text via, in order: `.Text` (ITsString), then
            `.BestAnalysisAlternative.Text`, then
            `.BestVernacularAlternative.Text` (IMultiUnicode / IMultiString).
            Each resolution attempt is independently guarded so it can never
            raise; if none of them yields a str, this falls back to
            str(text) rather than raising, because this helper is injected
            into user scripts and must never be the thing that crashes them.

            True for None, "" , or "***" (after resolution and whitespace
            stripping).
            """
            if text is None:
                return True
            if not isinstance(text, str):
                resolved = None
                try:
                    candidate = text.Text
                    if isinstance(candidate, str):
                        resolved = candidate
                except Exception:
                    pass
                if resolved is None:
                    try:
                        candidate = text.BestAnalysisAlternative.Text
                        if isinstance(candidate, str):
                            resolved = candidate
                    except Exception:
                        pass
                if resolved is None:
                    try:
                        candidate = text.BestVernacularAlternative.Text
                        if isinstance(candidate, str):
                            resolved = candidate
                    except Exception:
                        pass
                text = resolved if resolved is not None else str(text)
            text = text.strip()
            return text == "" or text == FLEX_EMPTY_PLACEHOLDER

        def find_writing_system(project, query):
            """
            Find a writing system by name, tag, or partial match.

            Args:
                project: FLExProject instance
                query: String to search for (e.g., "pyn", "Pinyin", "zh-CN")

            Returns:
                Writing system handle if found, None otherwise
                Also searches display names and language tags

            Usage:
                ws_handle = find_writing_system(project, "pyn")
                if ws_handle:
                    text = project.WritingSystems.GetDisplayName(ws_handle)
                    print(f"Found: {text}")
            """
            try:
                query_lower = query.lower()
                all_ws = list(project.WritingSystems.GetAll())

                # Search for exact match first
                for ws in all_ws:
                    try:
                        display_name = project.WritingSystems.GetDisplayName(ws)
                        language_tag = project.WritingSystems.GetLanguageTag(ws)

                        if (query_lower == display_name.lower() or
                            query_lower == language_tag.lower()):
                            return ws
                    except:
                        pass

                # Then search for substring match
                for ws in all_ws:
                    try:
                        display_name = project.WritingSystems.GetDisplayName(ws)
                        language_tag = project.WritingSystems.GetLanguageTag(ws)

                        if (query_lower in display_name.lower() or
                            query_lower in language_tag.lower()):
                            return ws
                    except:
                        pass

                return None
            except Exception as e:
                return None

        def list_writing_systems(project):
            """
            List all available writing systems with their names and tags.

            Returns:
                List of dicts with 'name' and 'tag' keys

            Usage:
                for ws_info in list_writing_systems(project):
                    print(f"{ws_info['name']} ({ws_info['tag']})")
            """
            try:
                all_ws = list(project.WritingSystems.GetAll())
                result = []

                for ws in all_ws:
                    try:
                        display_name = project.WritingSystems.GetDisplayName(ws)
                        language_tag = project.WritingSystems.GetLanguageTag(ws)
                        result.append({
                            'name': display_name,
                            'tag': language_tag
                        })
                    except:
                        pass

                return result
            except Exception as e:
                return []

        # Execute the module code in a namespace
        # Expose both `write_enabled` and `modifyAllowed` so top-level code can
        # call its own helper (e.g. `MyMain(project, report, write_enabled)`)
        # without a NameError. The standard FLExTools entry point still receives
        # WRITE_ENABLED as the third positional argument when `Main` is detected.
        module_namespace = {
            "__name__": "__flextools_module__",
            "__file__": "module.py",
            "is_empty_multistring": is_empty_multistring,
            "FLEX_EMPTY_PLACEHOLDER": FLEX_EMPTY_PLACEHOLDER,
            "find_writing_system": find_writing_system,
            "list_writing_systems": list_writing_systems,
            "project": project,
            "report": report,
            "write_enabled": WRITE_ENABLED,
            "modifyAllowed": WRITE_ENABLED,
        }

        # Issue #314: the helpers above are injected globals, but models read
        # the tool description's helper list as a module name and write
        # `from helpers import is_empty_multistring`. Register a `helpers`
        # shim so that import resolves to the same objects instead of failing
        # with "No module named 'helpers'". Skip if a real module owns the name.
        if "helpers" not in sys.modules:
            _helpers_shim = types.ModuleType("helpers")
            for _name in ("is_empty_multistring", "FLEX_EMPTY_PLACEHOLDER",
                          "find_writing_system", "list_writing_systems"):
                setattr(_helpers_shim, _name, module_namespace[_name])
            sys.modules["helpers"] = _helpers_shim

        # exclusive-access-gate: flexicon's peer schema guard. While FieldWorks
        # holds the project, writing-system wrapper writes raise
        # FP_ExclusiveAccessRequiredError before writing; a no-op Ensure()
        # still passes. "required" means the server let a conditional call
        # through on the guard's strength, so the run must not start without it.
        if WRITE_ENABLED and PEER_SCHEMA_GUARD in ("on", "required"):
            _guard_on = False
            try:
                import flexicon as _guard_pkg
                if ("peer-schema-guard" in getattr(_guard_pkg, "CAPABILITIES", frozenset())
                        and callable(getattr(project, "SetPeerSchemaGuard", None))):
                    project.SetPeerSchemaGuard(True)
                    _guard_on = True
            except Exception as _guard_exc:
                report.Warning("peer schema guard could not be enabled: {}".format(_guard_exc))
            result["peer_schema_guard"] = _guard_on
            if PEER_SCHEMA_GUARD == "required" and not _guard_on:
                raise RuntimeError(
                    "PeerSchemaGuardUnavailable: this run's flexicon cannot refuse "
                    "writing-system changes while FieldWorks holds the project, so "
                    "the script was not run."
                )

        # Execute the module code to define Main and FlexToolsModule, or run bare code
        # Issue #498: sys.exit() / sys.exit(0) is normal completion (SystemExit
        # is not an Exception, so it used to skip the result block and print
        # no marker); a nonzero code is a script error that names the code.
        _script_started = True
        try:
            exec(MODULE_CODE, module_namespace)

            # Find and call Main function, or accept bare code
            if "Main" in module_namespace:
                module_namespace["Main"](project, report, WRITE_ENABLED)
            elif "FlexToolsModule" in module_namespace:
                module_namespace["FlexToolsModule"].Run(project, report, WRITE_ENABLED)
            # else: bare code already executed during exec(MODULE_CODE, module_namespace)
        except SystemExit as _exit:
            if _exit.code is not None and _exit.code != 0:
                raise RuntimeError(
                    "Script called sys.exit({!r}); a nonzero exit code is "
                    "treated as a script error.".format(_exit.code)
                )

        # Issue #16: log LCM UndoableActionCount so callers can verify that
        # bulk-mutation loops committed the expected number of actions. If the
        # count is much lower than expected, the UoW likely hit an undocumented
        # cap and the caller should re-run on the residual set.
        if WRITE_ENABLED:
            try:
                ah = project.project.ActionHandlerAccessor
                lcm_action_count = getattr(ah, "UndoableActionCount", None)
                if lcm_action_count is not None:
                    result["lcm_undoable_action_count"] = int(lcm_action_count)
            except Exception:
                pass

        # Collect results
        result["messages"] = report.messages
        result["summary"] = {
            "info_count": report.messageCounts[SimpleReporter.INFO],
            "warning_count": report.messageCounts[SimpleReporter.WARNING],
            "error_count": report.messageCounts[SimpleReporter.ERROR],
            "total_messages": len(report.messages)
        }
        # Include buffer overflow warning if messages were dropped
        if report.dropped_message_count > 0:
            result["summary"]["dropped_messages"] = report.dropped_message_count
            result["summary"]["note"] = "Output exceeded maximum buffer size. Most recent {} messages retained.".format(report.max_messages)

        # CP1 (issue #92): reaching this line without an exception does NOT
        # mean the write happened -- code that catches its own exceptions and
        # reports via report.Error() previously still yielded
        # result["success"] = True unconditionally. Reflect reality: any
        # reported error demotes the run to a failure.
        if result["summary"]["error_count"] > 0:
            result["success"] = False
            result["error_type"] = "ReportedError"
            result["error"] = (
                "Operation reported {} error(s) via report.Error(); see "
                "messages for details.".format(result["summary"]["error_count"])
            )
        else:
            result["success"] = True

    except Exception as e:
        error_msg = str(e)
        if error_msg.startswith("RESULTS:"):
            result["success"] = True
            result["output"] = error_msg[8:].strip()
        else:
            result["error"] = "Execution error: {}\\n{}".format(error_msg, traceback.format_exc())
        # Issue #347: keep everything the script reported before it raised --
        # it is often exactly what the caller needs to diagnose the failure.
        # Mirrors run_scan's error path (and the success path's shape).
        try:
            result["messages"] = report.messages
            result["summary"] = {
                "info_count": report.messageCounts[SimpleReporter.INFO],
                "warning_count": report.messageCounts[SimpleReporter.WARNING],
                "error_count": report.messageCounts[SimpleReporter.ERROR],
                "total_messages": len(report.messages)
            }
            if report.dropped_message_count > 0:
                result["summary"]["dropped_messages"] = report.dropped_message_count
        except Exception:
            pass

    finally:
        # Issue #96 (A-7): CloseProject() is where the write actually commits
        # (EndNonUndoableTask() -> UnitOfWorkService.Save() -> Dispose()).
        # A bare `except: pass` here used to swallow a commit failure while
        # `result["success"]` had already been set True above -- silent
        # data loss reported as success. Capture the failure and demote the
        # run instead of discarding it. Preserve any prior error/messages
        # rather than clobbering them, since a teardown failure can follow
        # either a successful or an already-failed script body.
        if project:
            _close_started = False
            _undo_count = None
            try:
                if _rd_detached and not WRITE_ENABLED:
                    # T097: a detached read says if the project changed after it opened.
                    _rd_note_project_change(result, project)
                _maybe_refresh_from_disk(project)
                # Issue #498: read the count AFTER the refresh (a reconciling
                # refresh reverts unsaved units, which then leave the count)
                # and immediately before the commit.
                if WRITE_ENABLED:
                    _undo_count = _ro_read_undoable_count(project)
                _close_started = True
                if _rd_detached:
                    # Detached read: the close runs under a 60 s watchdog (#499).
                    _rd_close_with_watchdog(project, result, _ro_emit_result)
                else:
                    project.CloseProject()
            except Exception as e:
                _teardown_tb = traceback.format_exc()
                _td = classify_teardown_failure(
                    e, _teardown_tb, write_enabled=WRITE_ENABLED,
                    close_started=_close_started,
                    script_started=_script_started,
                )
                # Issue #498: report the commit status before anything else
                # can fail (retry, cleanup, final dump).
                if WRITE_ENABLED:
                    _ro_emit_commit_status(_td["writes_committed"])
                # Issue #302: AbandonedMutexException means this thread now
                # OWNS the writing-system mutex. Release it and retry the
                # dispose once; always release before exiting so this
                # process does not abandon it again for the next run.
                _td_recovery = None
                if _td["abandoned_mutex"]:
                    _td_recovery = retry_dispose_after_abandoned_mutex(project)
                else:
                    release_owned_ws_mutex()
                result["writes_committed"] = _td["writes_committed"]
                _td_record = {
                    "type": type(e).__name__,
                    "message": str(e),
                    "traceback": _teardown_tb,
                    "phase": _td["phase"],
                    "writes_committed": _td["writes_committed"],
                    "abandoned_mutex": _td["abandoned_mutex"],
                    "recovery": _td_recovery,
                }
                if (_td_recovery and _td_recovery.get("retry_ok")
                        and _td["phase"] == "dispose"):
                    # Data committed before the failure and the retried
                    # dispose succeeded: nothing is lost, so the run keeps
                    # its own success/failure. Surface it as a warning.
                    result["teardown_warning"] = _td_record
                else:
                    _teardown_msg = "{}: {}".format(type(e).__name__, str(e))
                    _status = teardown_error_message(_td, write_enabled=WRITE_ENABLED)
                    if result.get("error"):
                        result["error"] = (
                            "{}\\n\\nAdditionally, project teardown failed "
                            "({}): {}\\n{}"
                        ).format(result["error"], _status, _teardown_msg, _teardown_tb)
                    else:
                        result["error"] = (
                            "Project teardown failed after script execution "
                            "({}): {}\\n{}"
                        ).format(_status, _teardown_msg, _teardown_tb)
                    result["success"] = False
                    result["error_type"] = "TeardownError"
                    result["teardown_error"] = _td_record
            else:
                if WRITE_ENABLED:
                    _ro_emit_commit_status(
                        _ro_clean_close_status(_script_started, _ui_injected, _undo_count)
                    )
        elif WRITE_ENABLED:
            _ro_emit_commit_status(False)  # the project never opened
        try:
            FLExCleanup()
        except:
            pass

    return result


if __name__ == "__main__":
    # Issue #498: keep a private duplicate of fd 1 for the protocol lines, so a
    # script that closes or replaces sys.stdout cannot lose the status or result.
    _ro_init_private_stdout()
    try:
        result = run_module()
    except BaseException as _fatal:
        result = {
            "success": False,
            "error": "Runner failed: {}: {}".format(type(_fatal).__name__, _ro_safe_repr(_fatal)),
            "error_type": type(_fatal).__name__,
        }
    _ro_emit_result(result)
'''

    # #499 (D1): one string, `open_name`, for OpenProject and for LCM's mutex names.
    # Worked out once, BEFORE the runner script is written. The access probe, the
    # backup, the session and the write lock keep `project_name`.
    open_name, _open_name_warning = project_queue.on_disk_project_stem_checked(project_name)
    if _open_name_warning:
        warnings.append(_open_name_warning)

    # Escape the code for embedding in the script
    escaped_code = repr(code)

    # Note: API mode imports are now hardcoded in the template (flexicon)

    # Create the complete script with configuration
    full_script = '''# Configuration
PROJECT_NAME = {project_name}
WRITE_ENABLED = {write_enabled}
PEER_SCHEMA_GUARD = 'off'
MODULE_CODE = {code}

# --- issue #302 teardown recovery helpers (teardown_recovery.py) ---
{teardown_helpers}
# --- end teardown recovery helpers ---

# --- issue #498 runner output helpers (runner_output.py) ---
{output_helpers}
# --- end runner output helpers ---

# --- #499 detach helpers for read runners (runner_detach.py) ---
{detach_helpers}
# --- end detach helpers ---

{runner_script}
'''.format(
        project_name=repr(open_name),
        write_enabled=repr(write_enabled),
        code=escaped_code,
        teardown_helpers=TEARDOWN_HELPER_SOURCE,
        output_helpers=OUTPUT_HELPER_SOURCE,
        detach_helpers=runner_detach.build_detach_source(),
        runner_script=runner_script
    )

    # Write to temporary file
    try:
        with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False, encoding='utf-8') as f:
            f.write(full_script)
            temp_script_path = f.name
    except Exception as e:
        err_msg = "Failed to create temporary script: {}".format(str(e))
        _log_operation_failure(
            op_id=op_id, seq=seq, duration_s=time.monotonic() - t_start,
            error=err_msg, error_type=type(e).__name__,
        log_dir_fn=get_log_dir,
        )
        return json_response(_finalize_run_module_response({
            "success": False,
            "error": err_msg,
            "warnings": warnings,
            "op_id": op_id,
        }))

    _turn = None  # #499: this run's turn on the project (released in the outer finally)
    try:
        # Determine if we need the write lock. Issue #93 escalation: this
        # MUST call the same compute_is_mutating_script() that
        # build_writeability_payload() uses for the confirmation preview
        # (below) -- the two used to be independently (re)computed inline
        # here with a narrower formula, `(not cert['is_certified_readonly'])
        # or cud_info['is_cud']`, which is blind to GUARDED mutations found
        # only via the index (cert['protected_calls'] /
        # 'protected_liblcm_calls'), e.g. `if modifyAllowed:
        # project.CustomFields.CreateField(...)`. That gap let a live schema
        # mutation run with confirmed=False and no lock at all.
        # Exclusive-only schema writes (raw ws.* assignments, AddCustomField,
        # etc.) are detected here and in build_writeability_payload(); issue
        # #507 feeds the same list into compute_is_mutating_script() so the
        # confirmation gate cannot miss shapes certify_script_readonly() skips.
        _excl_cert: Dict[str, Any] = cert or {}
        _exclusive_matches: List[Any] = exclusive_access.detect_exclusive_only_operations(
            code, code_tree, _excl_cert
        )

        is_mutating_script = compute_is_mutating_script(
            cert, cud_info, _exclusive_matches
        )
        needs_lock = write_enabled and is_mutating_script

        # Exclusive-access gate (specs/_archive/exclusive-access-gate FR-003..FR-005):
        # writing-system and custom-field changes are not safe while
        # FieldWorks holds the project. Detect them before the probe so a
        # write-enabled run that certified read-only (needs_lock False) still
        # gets probed and gated. Uses the preflight report's cert, which
        # describes the FINAL code (an accepted typo fix can turn
        # `project.WritingSytems` into a real WS call; the module re-runs every
        # gate, certification included, on the patched code). Read-only runs are
        # not gated -- their guarded code never executes.

        # Issue #93 CP4 (T4.1): probe the project's real access state ONCE,
        # here, ahead of the confirmation gate. The probe is pure filesystem
        # (the .fwdata.lock JSON + SharedSettings\LexiconSettings.plsx) and
        # never opens a project, so it is safe this early -- and both the
        # confirmation preview's backup note (T4.2) and the lock gate below
        # need its verdict. Ordering is deliberate: an unconfirmed run against
        # an exclusively-held project still gets confirmation_required first,
        # exactly as before. Only computed under write intent; read-only runs
        # have never been gated and still are not (T4.3).
        # Parser-check CP4 (R-07): the probe AND the write decision it implies
        # (the project_locked refusal fields, the shared-mode advisory) come
        # from write_ladder.probe_write_access, the one implementation filing
        # shares. The refusal itself is still issued below, after the
        # confirmation gate -- the rung order is this handler's, not the
        # ladder's.
        # #499 (D3): take the project's turn, and wait out LCM's mutexes, BEFORE the
        # probe (so the verdicts below are fresh), the backup and the launch. An
        # unconfirmed mutating run always returns confirmation_required: it
        # executes nothing, so it must not wait. "Write" is write_enabled, not
        # needs_lock: a write-enabled script that certified read-only can still
        # commit (#99), so it keeps the turn for the whole run.
        if not (needs_lock and not args.get("confirmed", False)):
            try:
                _turn = await project_turn.acquire_project_turn(
                    project_name, open_name=open_name, kind="run_module", op_id=op_id,
                    write=write_enabled,
                    max_wait=project_turn.resolve_queue_timeout(
                        args.get("queue_timeout_seconds"), write_enabled),
                )
            except project_turn.ProjectBusy as _busy:
                queue_box["queue"] = project_turn.busy_queue_block(_busy)
                get_operations_logger().warning(
                    f"[QUEUE] '{project_name}' project_busy ({_busy.reason}) after "
                    f"{_busy.detail['waited_seconds']}s (op {op_id}); nothing was executed."
                )
                _log_preflight_reject(
                    op_id, seq, time.monotonic() - t_start, "project_busy",
                    f"reason={_busy.reason} waited={_busy.detail['waited_seconds']}s",
                    log_dir_fn=get_log_dir,
                )
                # Not _attach_assistance_if_loop (not a fault in the script) and never
                # writes_committed: nothing was launched or written.
                return project_turn.busy_response(
                    _busy, op_id=op_id,
                    warnings=[_open_name_warning] if _open_name_warning else None)
            queue_box["turn"] = _turn
            warnings.extend(_turn.warnings)

        _decision = None
        _probe_access = needs_lock or (not write_enabled) or bool(_exclusive_matches)
        if _probe_access:
            _decision = write_ladder.probe_write_access(project_name)
        _access = _decision.access if _decision is not None else None
        _live_fw_peer = _decision is not None and _decision.live_peer
        _shared_mode_read_back = None
        if (not write_enabled) and _access is not None and _access.verdict == "open_shared":
            _shared_mode_read_back = {
                "verdict": "open_shared",
                "sharing_enabled": True,
                "holder_pid": _access.holder.pid if _access.holder else None,
                "holder_process": _access.holder.process_name if _access.holder else None,
                "note": (
                    "This read was opened as a fresh non-master peer while FLEx is "
                    "the shared-mode master. A fresh session reads the .fwdata, which "
                    "only the master writes, when FLEx is idle. If FLEx has not "
                    "flushed yet, this read can show pre-write state even when a peer "
                    "write already committed to the shared commit log. Do not treat "
                    "this read-back as proof a write was lost, and do not retry a "
                    "write solely based on this result; check the FLEx window."
                ),
            }

        # Exclusive-access gate (FR-004, FR-006, FR-007): refuse BEFORE the
        # confirmation gate, the backup and the subprocess, so the user is
        # never asked to confirm a run that will be refused. Only
        # `open_shared` / `unknown`; `open_exclusive` / `held_by_other` fall
        # through to the project_locked refusal below untouched. This uses the
        # first probe decision -- the `_release_own_worker_or_refuse` re-probe
        # later only ever revisits a project_locked refusal.
        #
        # Conditional calls (WritingSystems.Ensure): when they are the ONLY
        # exclusive-only calls, a fresh read-only snapshot of the project's
        # writing systems decides literal calls now, and flexicon's peer
        # schema guard backs that up at run time (exclusive_access
        # plan_conditional). The guard is also switched on as a backstop for
        # every write-enabled run while FieldWorks holds the project.
        _gated = (
            write_enabled
            and _access is not None
            and _decision.verdict in exclusive_access.GATED_VERDICTS
        )
        _peer_guard_mode = exclusive_access.GUARD_ON if _gated else exclusive_access.GUARD_OFF
        _exclusive_access_result: Optional[Dict[str, Any]] = None
        _excl_refuse: List[Any] = list(_exclusive_matches)
        _excl_notes: List[str] = []
        if _gated and _exclusive_matches and all(m.conditional for m in _exclusive_matches):
            _plan = _plan_conditional_for(project_name, _exclusive_matches, code_tree)
            _excl_refuse = list(_plan.refuse)
            _excl_notes = list(_plan.notes)
            if _plan.allowed:
                _peer_guard_mode = exclusive_access.GUARD_REQUIRED
                _exclusive_access_result = {
                    "decision": "allowed_conditional",
                    "verdict": _decision.verdict,
                    "satisfied": [m.to_dict() for m in _plan.satisfied],
                    "deferred_to_runtime": [m.to_dict() for m in _plan.deferred],
                    "note": (
                        "WritingSystems.Ensure() was allowed while FieldWorks holds "
                        "the project: the project's active writing systems were read "
                        "from its .fwdata just before this run, and the run's flexicon "
                        "refuses any "
                        "Ensure() that would still need to write."
                    ),
                }
                for _late in exclusive_access.conditional_after_writes(_exclusive_matches, _excl_cert):
                    warnings.append(
                        f"{_late.call} (line {_late.line}) runs after other writes. If it "
                        "turns out to need a write it is refused at that point, and the "
                        "earlier writes have already been saved. Put Ensure() calls first."
                    )
                get_operations_logger().info(
                    f"[SHARED] '{project_name}' {_decision.verdict}: conditional "
                    f"Ensure() allowed (satisfied={len(_plan.satisfied)} "
                    f"deferred={len(_plan.deferred)}; op {op_id}); peer schema guard required."
                )
        if _gated and _excl_refuse:
            _holder = getattr(_access, "holder", None)
            _excl_msg, _excl_detail = exclusive_access.build_refusal(
                project_name,
                _decision.verdict,
                _excl_refuse,
                holder_pid=_holder.pid if _holder else None,
                holder_process=_holder.process_name if _holder else None,
                notes=_excl_notes,
            )
            _excl_calls = ",".join(m.call for m in _excl_refuse)
            get_operations_logger().warning(
                f"[SHARED] '{project_name}' {_decision.verdict}: refused "
                f"exclusive-only operation(s) {_excl_calls} (op {op_id}); "
                "requires_exclusive_access."
            )
            _log_preflight_reject(
                op_id, seq, time.monotonic() - t_start,
                "requires_exclusive_access",
                f"verdict={_decision.verdict} operations={_excl_calls}",
                log_dir_fn=get_log_dir,
            )
            return _attach_assistance_if_loop(
                error_response(
                    "requires_exclusive_access",
                    _excl_msg,
                    **_excl_detail,
                    op_id=op_id,
                ),
                error_code="requires_exclusive_access",
                code_size_bytes=_code_size_bytes,
            )

        # The runner was written before the probe; switch its guard line now.
        if _peer_guard_mode != exclusive_access.GUARD_OFF:
            _set_runner_peer_guard(temp_script_path, _peer_guard_mode)

        # Issue #55 (Rung 3): enforce `confirmed` on mutating writes. Runs
        # BEFORE the project-lock probe / subprocess launch below so an
        # unconfirmed mutating run executes NOTHING -- no lock taken, no
        # subprocess spawned. Reuses the SAME writeability builder as #49's
        # validate_only so the two payloads can never drift apart.
        if needs_lock:
            # S-P0-1 (#369 Phase 5): confirmation is UNCONDITIONAL for
            # run_module, exactly as for filing (R-08). The persisted
            # `require_write_confirmation` config key is never read here:
            # a value set through flextools_manage_config must not be able
            # to lower this rung.
            if not args.get("confirmed", False):
                _writeability = build_writeability_payload(
                    code, api_idx, code_tree, cud_info=cud_info, cert=cert
                )
                _backup_would_run = write_ladder.backup_intent(
                    project_name,
                    session_state=session_state,
                    # S-P0-1: resolved per-call/ON, never from persisted
                    # config (see _ladder_backup_before_write).
                    backup_before_write=_ladder_backup_before_write(args),
                    config_get=config_get,
                ).would_run
                _mutation_count = len(_writeability["mutations_detected"])
                if _mutation_count > 0:
                    # Normal case: mutations_detected enumerates the hit(s).
                    _confirm_msg = (
                        f"This run would mutate the database ({_mutation_count} "
                        "mutation(s) detected) but confirmed=False. Review "
                        "`mutations_detected`, then resubmit the SAME call with "
                        "confirmed=True to execute."
                    )
                else:
                    # Issue #93 findings (a)/(d): is_mutating_script can fire from
                    # detect_cud_operations()'s line-blind signal even when no
                    # line-aware detector (Flexicon-wrapper or raw-LibLCM) could
                    # pin down and enumerate the specific call -- never claim a
                    # count of "0 mutation(s) detected" while still refusing the
                    # run as mutating; that is self-contradictory and sends the
                    # user to review an empty list.
                    _confirm_msg = (
                        "This run was flagged as mutating the database, but the "
                        "specific call(s) could not be individually enumerated "
                        "(`mutations_detected` is empty), and confirmed=False. "
                        "Review the script for write operations, then resubmit "
                        "the SAME call with confirmed=True to execute."
                    )
                _log_preflight_reject(
                    op_id, seq, time.monotonic() - t_start,
                    "confirmation_required",
                    f"mutations={_mutation_count}",
                log_dir_fn=get_log_dir,
                )
                return _attach_assistance_if_loop(
                    error_response(
                        "confirmation_required",
                        _confirm_msg,
                        writeability=_writeability,
                        mutations_detected=_writeability["mutations_detected"],
                        backup={
                            "intent": bool(_backup_would_run),
                            "note": (
                                (
                                    "A pre-write backup will be taken on the CONFIRMED "
                                    "execution, not on this preview."
                                    if _backup_would_run else
                                    "No new backup will be taken (already backed up this "
                                    "session for this project, or backup_before_write=False)."
                                )
                                + (_PEER_BACKUP_CAVEAT if (_backup_would_run and _live_fw_peer) else "")
                            ),
                        },
                        op_id=op_id,
                    ),
                    error_code="confirmation_required",
                    code_size_bytes=_code_size_bytes,
                )

        # Issue #93 CP4 (T4.1): write gate, driven by the access probe rather
        # than by the bare existence of a .fwdata.lock file.
        #
        # Issue #33 originally refused any write whenever a lock file existed.
        # That was an over-correction: with projectSharing="true" in the
        # project's SharedSettings\LexiconSettings.plsx, LCM promotes the
        # backend to SharedXMLBackendProvider (LcmCache.cs:211-226) and our
        # process attaches as a non-master peer that reads and writes through
        # the shared commit log -- which is the whole point, since the change
        # then shows up live in the FLEx UI. Refuse only the two verdicts a
        # write genuinely cannot survive:
        #
        #   free           -> proceed (unchanged)
        #   open_shared    -> proceed, with a shared_mode advisory on the result
        #   stale_lock     -> proceed; the claimed PID is dead and LCM treats a
        #                     stale lock as acquirable
        #   open_exclusive -> refuse; the user can fix this in FLEx in seconds
        #   held_by_other  -> refuse; a live non-FieldWorks holder is a real
        #                     collision
        #
        # Read-only runs never reach here (needs_lock is False), so exploring a
        # project while FLEx has it open keeps working regardless of verdict.
        _shared_mode = None
        if needs_lock and _decision is not None and _access is not None:
            if _decision.refusal is not None:
                # Issue #223: this is the point where a refusal is actually
                # issued (after confirmation, never at the earlier preview
                # probe), so releasing our own idle worker here cannot tear
                # one down under an unconfirmed call. Any holder left in the
                # re-probed decision below is genuine.
                _own_worker_refusal, _decision = await _release_own_worker_or_refuse(
                    project_name, _decision, op_id=op_id
                )
                if _own_worker_refusal is not None:
                    _refusal = _decision.refusal
                    _log_preflight_reject(
                        op_id, seq, time.monotonic() - t_start, "project_locked",
                        f"verdict={_decision.verdict} own_worker=busy "
                        f"holder_pid={_refusal.get('holder_pid')}",
                    log_dir_fn=get_log_dir,
                    )
                    return _attach_assistance_if_loop(
                        _own_worker_refusal,
                        error_code="project_locked",
                        code_size_bytes=_code_size_bytes,
                    )
            if _decision.refusal is not None:
                _refusal = _decision.refusal
                _lock_msg = (
                    f"Project '{project_name}' is held for exclusive access "
                    f"(verdict: {_decision.verdict}) and this script requests "
                    f"write access."
                )
                _log_preflight_reject(
                    op_id, seq, time.monotonic() - t_start, "project_locked",
                    f"verdict={_decision.verdict} sharing_enabled={_refusal['sharing_enabled']} "
                    f"holder_pid={_refusal['holder_pid']} "
                    f"holder_process={_refusal['holder_process']}",
                log_dir_fn=get_log_dir,
                )
                return _attach_assistance_if_loop(
                    error_response(
                        "project_locked",
                        _lock_msg,
                        **_refusal,
                        op_id=op_id,
                    ),
                    error_code="project_locked",
                    code_size_bytes=_code_size_bytes,
                )

            _shared_mode = _decision.advisory
            if _decision.verdict == "open_shared":
                get_operations_logger().info(
                    f"[SHARED] '{project_name}' open_shared (holder PID "
                    f"{_shared_mode['holder_pid']}); proceeding with the write "
                    "as a non-master peer."
                )
            elif _decision.verdict == "stale_lock":
                get_operations_logger().warning(
                    f"[SHARED] '{project_name}' stale_lock (dead PID "
                    f"{_shared_mode['holder_pid']}); proceeding with the write."
                )

        # Issue #55 (Rung 2): automatic pre-write backup, once per (session,
        # project). Runs AFTER the lock probe (so we don't back up a project
        # FieldWorks currently has locked) and BEFORE the subprocess launch.
        #
        # Issue #99: gate on write_enabled, not needs_lock. Preflight can miss
        # a mutating script (needs_lock=False) while write_enabled=True still
        # executes code that commits LCM actions -- the documented safety net
        # must not depend on static analysis being complete.
        #
        # The rung itself is write_ladder.take_backup (CP4, R-07), which applies
        # the once-per-(session, project) rule; this module's
        # perform_pre_write_backup is passed in so the name the ladder tests
        # patch is the one that runs.
        _backup_result: Optional[Dict[str, Any]] = None
        if write_enabled:
            _backup_result = write_ladder.take_backup(
                project_name,
                session_state=session_state,
                # S-P0-1: resolved per-call/ON, never from persisted
                # config (see _ladder_backup_before_write).
                backup_before_write=_ladder_backup_before_write(args),
                live_peer=_live_fw_peer,
                perform=perform_pre_write_backup,
            )
        _runner_may_have_launched = True
        if _backup_result is not None:
            _bk_logger = get_operations_logger()
            if _backup_result.get("created"):
                _bk_logger.info(f"[BACKUP] '{project_name}' -> {_backup_result['path']}")
            elif _backup_result.get("skipped_reason") == "insufficient_disk_space":
                _bk_logger.warning(
                    f"[BACKUP] SKIPPED for '{project_name}': insufficient free disk space "
                    "(need >= 2x project size). Proceeding with the write WITHOUT a backup."
                )
            elif _backup_result.get("skipped_reason") not in (None, "backup_before_write=false"):
                _bk_logger.warning(
                    f"[BACKUP] SKIPPED for '{project_name}': {_backup_result.get('skipped_reason')}"
                )

        # ONE launch per turn (#499): run_script_async releases the turn when it
        # returns, and a second call in this scope would run a write without it
        # (project_turn refuses that). Only one of the two branches below runs.
        with (_turn.launch_scope() if _turn is not None else contextlib.nullcontext()):
            if needs_lock:
                # Serialize CUD operations on same project to prevent database corruption
                write_lock = get_project_write_lock(project_name)
                async with write_lock:
                    async with progress_heartbeat("run_module"):
                        result = await run_script_async(
                            temp_script_path,
                            timeout_seconds=timeout_seconds
                        )
            else:
                # No lock needed: read-only or metadata-only operations
                async with progress_heartbeat("run_module"):
                    result = await run_script_async(
                        temp_script_path,
                        timeout_seconds=timeout_seconds
                    )
        if _turn is not None:
            _turn.release()  # the run is over; writes give the turn up right here

        stdout = result["stdout"]
        stderr = result["stderr"]

        # Handle timeout case
        if result["timeout"]:
            err_msg = f"Execution timeout: script exceeded {timeout_seconds} seconds"
            _log_operation_failure(
                op_id=op_id, seq=seq, duration_s=time.monotonic() - t_start,
                error=err_msg, error_type="Timeout", stderr=stderr,
            log_dir_fn=get_log_dir,
                assistance_error_code="Timeout",
                assistance_code_size_bytes=_code_size_bytes,
            )
            _timeout_payload = {
                "success": False,
                "error": err_msg,
                "error_type": "Timeout",
                "warnings": warnings,
                "op_id": op_id,
            }
            # The output of a timed-out run is discarded: whether it wrote is unknown.
            apply_write_status(
                _timeout_payload, write_enabled, None, next_steps_key=KEY_NEXT_STEPS
            )
            return _attach_assistance_if_loop(
                json_response(_finalize_run_module_response(_timeout_payload)),
                error_code="Timeout",
                code_size_bytes=_code_size_bytes,
            )

        # Issue #498: the commit status is parsed before anything else can fail.
        _commit_line_found, _runner_commit_status = parse_commit_status(stdout)

        # Issue #35 + #498: extract the user result payload (report.Result, last
        # call wins) and the runner's result dict. Markers count only at the
        # start of a line; text after the JSON is ignored.
        _user_result_found, _user_result_data = parse_user_result(stdout)

        execution_result = parse_runner_result(stdout)
        if execution_result is None:
            if has_result_marker(stdout):
                execution_result = {
                    "success": False,
                    "error": "Failed to parse result JSON: no valid result block follows the result marker",
                    "error_type": "JSONDecodeError",
                    "raw_output": stdout
                }
            else:
                execution_result = {
                    "success": False,
                    "error": "No result marker found in output",
                    "error_type": "NoResultMarker",
                    "raw_output": stdout,
                    "stderr": stderr
                }
        # Hold the runner's result before anything can fail (see the generic except).
        _execution_result_ref = execution_result

        # Issue #35: attach user-returned structured payload if present.
        if _user_result_found and _user_result_data is not None:
            execution_result["result_data"] = _user_result_data

        # Add warnings, metadata, and optionally the full module code for learning
        execution_result["warnings"] = warnings
        # T097: the detached read's "the project changed since it opened" text
        # becomes a warning (the field itself stays on the result).
        _changed_text = execution_result.pop("project_changed_warning", None)
        if _changed_text and _changed_text not in warnings:
            warnings.append(_changed_text)
        execution_result["exit_code"] = result["returncode"]
        if stderr and not execution_result.get("error"):
            execution_result["stderr"] = stderr
        if args.get("show_code", True):
            execution_result["code"] = code
        # Issue #498: cap nesting, NaN/Inf and lone surrogates ONCE, now, so the
        # diagnosis, logging, pattern tracking and recipe capture below never
        # see a payload that cannot be serialized or written.
        execution_result = normalise_execution_result(execution_result)
        _execution_result_ref = execution_result
        # Issue #55 (Rung 2) + #99: surface backup outcome on every write_enabled
        # execution so a silent skip is visible in the tool response.
        if write_enabled:
            if _backup_result is not None:
                execution_result["backup"] = _backup_result
            elif session_state.was_backed_up(project_name):
                execution_result["backup"] = {
                    "created": False,
                    "path": None,
                    "skipped_reason": "already_backed_up_this_session",
                }
            else:
                execution_result["backup"] = {
                    "created": False,
                    "path": None,
                    "skipped_reason": "backup_not_attempted",
                }
        # Issue #93 CP4 (T4.1): tell the caller the write went through a live
        # FLEx peer / over a stale lock rather than against an idle project.
        if _shared_mode is not None:
            execution_result["shared_mode"] = _shared_mode
        if _shared_mode_read_back is not None:
            execution_result["shared_mode_read_back"] = _shared_mode_read_back
        if _exclusive_access_result is not None:
            execution_result["exclusive_access"] = _exclusive_access_result

        # CP5 FR-026: a write-enabled run that completed without error may have
        # changed the grammar, so the project's sandbox config cache is
        # invalidated. Trigger = write_enabled AND an error-free completion
        # (success True, no error). A read-only run never invalidates. A run
        # that errored (or timed out, which returned above) does not either:
        # the cache key includes the .fwdata mtime, so any partial write that
        # was saved still misses the cache on the next lookup. The helper is
        # lazy and guarded -- a sandbox failure can never break run_module.
        if write_enabled and execution_result.get("success") is True                 and not execution_result.get("error"):
            _invalidate_sandbox_cache_after_write(project_name)

        # Include write certification result (issue #131: surface guarded hits too)
        execution_result["write_certification"] = build_write_certification_payload(
            cert,
            cud_info,
            _exclusive_matches,
            code=code,
            tree=code_tree,
        )

        # Issues #23 + #27: when the subprocess failed inside OpenProject
        # (path missing, share offline, project locked), enrich the response
        # with a structured diagnostic that points at the actual fix instead
        # of the bare .NET exception string.
        if execution_result.get("error"):
            open_diag = _diagnose_project_open_error(execution_result, project_name)
            if open_diag is None:
                # exclusive-access-gate: the peer schema guard refused at run time.
                # The conditional matches the preflight plan let through (and the
                # probe verdict/holder behind them) travel into the diagnosis so
                # the runtime refusal carries the documented operations/verdict
                # detail, not just the error code.
                _holder = _access.holder if _access is not None else None
                open_diag = _diagnose_exclusive_access_runtime_error(
                    execution_result, project_name,
                    operations=[
                        m.to_dict() for m in _exclusive_matches
                        if getattr(m, "conditional", False)
                    ],
                    verdict=_decision.verdict if _decision is not None else None,
                    holder_pid=_holder.pid if _holder is not None else None,
                    holder_process=(
                        _holder.process_name if _holder is not None else None
                    ),
                )
            if open_diag is None:
                # Issue #310: raw LCM write with no unit of work open.
                open_diag = _diagnose_no_unit_of_work_error(
                    execution_result, write_enabled
                )
            if open_diag is not None:
                execution_result["error_code"] = open_diag["error_code"]
                execution_result["help"] = open_diag.get("hint")
                if open_diag["error_code"] == "requires_exclusive_access":
                    # Dual error envelope, mirroring error_response() for the
                    # preflight refusal: the flat `message` plus the nested
                    # `error` object ({code, message, ...detail}), with the
                    # diagnosis detail (guidance, verdict, holder, operations,
                    # remedy, stage) at the top level. The raw .NET text moves
                    # to raw_error; the script's messages and backup status
                    # already on the payload are untouched.
                    execution_result["raw_error"] = execution_result["error"]
                    execution_result["message"] = open_diag["message"]
                    nested: Dict[str, Any] = {
                        "code": open_diag["error_code"],
                        "message": open_diag["message"],
                    }
                    for key, value in open_diag.items():
                        if key in ("error_code", "message"):
                            continue
                        execution_result[key] = value
                        nested[key] = value
                    execution_result["error"] = nested
                else:
                    # Promote the diagnosis fields (message override, attempted_path,
                    # discovered_at, hint) onto the response payload.
                    for key, value in open_diag.items():
                        if key == "error_code":
                            continue
                        if key == "message":
                            # Replace the raw .NET-exception "error" string with the
                            # human-readable diagnosis. Keep the original under
                            # raw_error so debugging info isn't lost.
                            execution_result["raw_error"] = execution_result["error"]
                            execution_result["error"] = value
                            continue
                        execution_result[key] = value

        # Issue #305: an ImportError on a flexicon name/module (one the static
        # gate could not see -- e.g. a dynamic import) gets the same
        # did-you-mean candidates instead of a bare traceback.
        _import_diag = (
            detect_unknown_import_error(execution_result["error"], api_idx)
            if execution_result.get("error") and (
                "cannot import name" in execution_result["error"]
                or "No module named" in execution_result["error"]
            ) else {"is_unknown_import": False}
        )
        if _import_diag.get("is_unknown_import"):
            execution_result["error_type"] = "UnknownImportError"
            execution_result["did_you_mean"] = _import_diag.get("did_you_mean") or []
            execution_result["help"] = _import_diag.get("suggestion")
            if _import_diag.get("access_path"):
                execution_result["access_path"] = _import_diag["access_path"]

        # Detect polymorphic attribute errors and suggest resolve_property
        if execution_result.get("error") and "has no attribute" in execution_result.get("error", ""):
            _rt_casting_index = api_idx.casting_index if api_idx else None
            # Issue #12 (seth-logs sub-gap): a kclsid* class-id constant access is
            # a distinct, unrecoverable-by-rename failure -- pythonnet never
            # projects those constants. Check it first so we emit the ClassName/
            # ClassID guidance instead of a generic "no attribute" resolve hint
            # that can't actually fix it.
            class_id_info = detect_class_id_constant_error(execution_result["error"])
            if class_id_info.get("is_class_id_error"):
                execution_result["class_id_constant_detected"] = True
                execution_result["error_type"] = "ClassIdConstantError"
                execution_result["object_type"] = class_id_info["object_type"]
                execution_result["constant_name"] = class_id_info["constant_name"]
                execution_result["help"] = class_id_info["suggestion"]
                # Fall through skipped: the polymorphic/name-suggestion paths below
                # have nothing useful to add for a constant that doesn't exist.
                _skip_generic_attr_paths = True
            else:
                _skip_generic_attr_paths = False
            wrapper_internal = detect_flexicon_internal_attribute_error(
                execution_result["error"]
            )
            if wrapper_internal.get("is_wrapper_internal"):
                execution_result["wrapper_internal_error_detected"] = True
                execution_result["error_type"] = "WrapperInternalError"
                execution_result["object_type"] = wrapper_internal["object_type"]
                execution_result["property_name"] = wrapper_internal["property_name"]
                execution_result["help"] = wrapper_internal["suggestion"]
                execution_result["raising_frame"] = wrapper_internal.get("raising_frame")
                _skip_generic_attr_paths = True
            polymorphic_info = detect_polymorphic_error(execution_result["error"], _rt_casting_index)
            # Issue #39: Python's own "Did you mean: 'X'?" suffix is authoritative
            # about what exists on the live object, so for a typo it beats any
            # statically-guessed cast. Only trust the polymorphic (cast) path when
            # it produced a CONCRETE rewrite -- otherwise prefer the name
            # suggestion so the LLM self-corrects in one round-trip instead of
            # being told to "resubmit" for a preflight that can't catch a raw-LCM
            # attribute typo.
            native_did_you_mean = extract_python_did_you_mean(execution_result["error"])
            # Issue #307: receivers no cast can fix (str, wrappers, service
            # locators / factories / repositories) never get the cast hint;
            # detect_polymorphic_error already declines them.
            non_castable = detect_non_castable_attribute_error(execution_result["error"])
            if _skip_generic_attr_paths:
                pass  # kclsid class-id constant handled above; nothing to add.
            elif non_castable.get("is_service_lookup"):
                # GetInstance<T>() & co.: the index-based name suggester would
                # only offer a near-miss spelling of a lookup that can't work.
                execution_result["error_type"] = "ServiceLookupAttributeError"
                execution_result["object_type"] = non_castable["object_type"]
                execution_result["property_name"] = non_castable["property_name"]
                execution_result["help"] = non_castable["suggestion"]
            elif polymorphic_info["is_polymorphic_error"] and polymorphic_info.get("rewrite"):
                execution_result["polymorphic_error_detected"] = True
                execution_result["error_type"] = "PolymorphicAttributeError"
                execution_result["object_type"] = polymorphic_info["object_type"]
                execution_result["property_name"] = polymorphic_info["property_name"]
                execution_result["help"] = polymorphic_info["suggestion"]
                # Issue #36: attach rewrite + imports so runtime errors carry the
                # same self-healing payload as pre-flight casting rejections.
                execution_result["rewrite"] = polymorphic_info["rewrite"]
                execution_result["imports_needed"] = polymorphic_info["imports_needed"]
            else:
                # Try wrapper-API name suggestions (project.LexEntries -> project.LexEntry,
                # GetPOS -> GetPartOfSpeech, etc.)
                hint = detect_unknown_attribute_error(execution_result["error"], get_api_index())
                if hint.get("has_suggestion"):
                    execution_result["did_you_mean"] = hint["did_you_mean"]
                    execution_result["help"] = hint["suggestion"]
                elif native_did_you_mean:
                    # Issue #39: surface Python's native suggestion for typos on
                    # any object type (e.g. ILexDb.EntriesOC -> Entries) that our
                    # index-based suggester doesn't cover.
                    execution_result["did_you_mean"] = [native_did_you_mean]
                    execution_result["help"] = (
                        f"'{polymorphic_info.get('property_name')}' does not exist on "
                        f"'{polymorphic_info.get('object_type')}'. Python suggests "
                        f"'{native_did_you_mean}'. Replace it and re-run."
                    )
                elif non_castable.get("is_non_castable"):
                    execution_result["object_type"] = non_castable["object_type"]
                    execution_result["property_name"] = non_castable["property_name"]
                    execution_result["help"] = non_castable["suggestion"]
                elif polymorphic_info["is_polymorphic_error"]:
                    # No concrete rewrite and no name suggestion: hand the model the
                    # fix directly (#122) rather than deferring to a stateless resubmit.
                    execution_result["polymorphic_error_detected"] = True
                    execution_result["error_type"] = "PolymorphicAttributeError"
                    execution_result["object_type"] = polymorphic_info["object_type"]
                    execution_result["property_name"] = polymorphic_info["property_name"]
                    execution_result["help"] = polymorphic_info["suggestion"]
                    if polymorphic_info.get("cast_candidates"):
                        execution_result["cast_candidates"] = polymorphic_info["cast_candidates"]

        # Issue #75: detect pythonnet overload-resolution failures ("No method
        # matches given arguments"). Distinct failure class from the
        # PolymorphicAttributeError gate above (#39/#48) -- this fires when the
        # method genuinely exists but pythonnet can't match the call's
        # argument shape to any of its overloads, not when an attribute is
        # missing. Observed at IFwMetaDataCache.GetFields and
        # IPartOfSpeechFactory.Create.
        elif execution_result.get("error") and "No method matches given arguments" in execution_result.get("error", ""):
            overload_info = detect_overload_resolution_error(execution_result["error"], api_idx)
            if overload_info.get("is_overload_error"):
                execution_result["overload_error_detected"] = True
                execution_result["error_type"] = "OverloadResolutionError"
                execution_result["method_name"] = overload_info.get("method_name")
                execution_result["given_arg_types"] = overload_info.get("given_arg_types")
                execution_result["candidate_overloads"] = overload_info.get("candidates")
                execution_result["help"] = overload_info.get("suggestion")

        # Issue #313: "'IMoForm' object is not iterable" -- almost always a
        # loop over an *OA/*RA single-object property. `code`/`code_tree`
        # here are the EXECUTED (possibly auto-patched) source.
        elif execution_result.get("error") and "object is not iterable" in execution_result.get("error", ""):
            not_iterable_info = detect_not_iterable_error(execution_result["error"], code, code_tree)
            if not_iterable_info.get("is_not_iterable_error"):
                execution_result["error_type"] = (
                    "AtomicPropertyIterationError"
                    if not_iterable_info["is_atomic_iteration_error"]
                    else "NotIterableError"
                )
                execution_result["object_type"] = not_iterable_info["object_type"]
                if not_iterable_info.get("property"):
                    execution_result["property_name"] = not_iterable_info["property"]
                execution_result["help"] = not_iterable_info["suggestion"]

        # Record API usage patterns for learning
        from ..kernel import get_pattern_tracker
        tracker = get_pattern_tracker()
        if tracker:
            error_msg = _error_message_text(execution_result.get("error"))
            error_type = execution_result.get("error_type")
            tracker.record_operation(code, execution_result.get("success", False), error_msg, error_type)

        # Extract message counts from execution result
        summary = execution_result.get("summary", {})
        info_count = summary.get("info_count", 0)
        warning_count = summary.get("warning_count", 0)
        error_count = summary.get("error_count", 0)

        # Attach op_id so the LLM can echo it back in a bug report; the
        # matching block in the .log file is keyed off the same id.
        execution_result["op_id"] = op_id

        # Extract structured failure detail before logging so the .log block
        # has full reconstruction info: traceback, report messages, hint.
        # NOTE: report_messages is the FULL list (no cap) so .log post-mortems
        # can replay every Info message; the cap below only trims the response
        # payload returned to the LLM.
        report_messages = execution_result.get("messages") or []

        # Cap report.Info messages in the LLM-facing response (issue #25).
        # Errors/warnings always survive intact -- this only trims info noise.
        capped_messages, info_stats = _cap_info_messages(
            report_messages, max_info_messages
        )
        execution_result["messages"] = capped_messages
        # Surface the cap state on the operation block so post-mortems can
        # see what the LLM actually saw vs. what the runner produced.
        _logger_for_cap = get_operations_logger()
        if info_stats["truncated"] and _logger_for_cap:
            _logger_for_cap.info(
                f"Info-cap:        {info_stats['cap']} "
                f"(truncated from {info_stats['original_info_count']} "
                f"to {info_stats['kept_info_count']})"
            )
        elif _logger_for_cap and info_stats["original_info_count"] > 0:
            _logger_for_cap.info(
                f"Info-cap:        {info_stats['cap']} "
                f"(no truncation; {info_stats['original_info_count']} info messages)"
            )
        if info_stats["truncated"]:
            # Surface the truncation in the response summary so the LLM knows
            # not all info messages were returned.
            summary = execution_result.setdefault("summary", {})
            summary["info_truncated"] = True
            summary["info_returned"] = info_stats["kept_info_count"]
            summary["info_original"] = info_stats["original_info_count"]
            summary["info_cap"] = info_stats["cap"]
        # The runner stuffs `traceback.format_exc()` into the `error` field
        # using a "Execution error: <msg>\n<traceback>" shape. Split it back
        # out so the .log can show the traceback as DEBUG without polluting
        # the single-line INFO summary.
        raw_error = execution_result.get("error") or ""
        traceback_text: Optional[str] = None
        if isinstance(raw_error, str) and "\n" in raw_error:
            first_nl = raw_error.find("\n")
            traceback_text = raw_error[first_nl + 1 :].strip() or None

        polymorphic_hint = None
        if execution_result.get("polymorphic_error_detected"):
            polymorphic_hint = {
                "is_polymorphic_error": True,
                "object_type": execution_result.get("object_type"),
                "property_name": execution_result.get("property_name"),
                # Issue #36: include cast rewrite so runtime errors are self-healing
                "rewrite": execution_result.get("rewrite"),
                "imports_needed": execution_result.get("imports_needed") or [],
                "help": execution_result.get("help"),
                "suggestion": execution_result.get("help"),
                "cast_candidates": execution_result.get("cast_candidates") or [],
            }

        duration_s = time.monotonic() - t_start

        # Log operation completion with rich formatting
        code_size_bytes = len(code.encode("utf-8", errors="replace"))
        if execution_result.get("success"):
            _log_operation_end_success(
                op_id=op_id, seq=seq, duration_s=duration_s,
                info_count=info_count,
                warning_count=warning_count,
                error_count=error_count,
                messages=report_messages,
            log_dir_fn=get_log_dir,
            )
            # Issue #28: a successful op resets the retry-loop detector --
            # by definition we've broken whatever loop we were stuck in.
            session_state.reset_op_signals()
            # US2: capture the whole snippet as one local recipe.
            # Best-effort; failures here MUST NOT fail the op.
            _capture_skeletons_after_success(
                code, op_id, duration_s,
                user_intent=user_intent,
                project_name=project_name,
                is_mutating_script=is_mutating_script,
                execution_result=execution_result,
                write_enabled=write_enabled,
                messages=report_messages,
            )
            # Issue #46: attach auto-fix metadata when rewrites were applied.
            # Both fields are written atomically via this helper so neither can
            # be committed to the response without the other being set.
            def _commit_auto_fix_to_result(fixes: List[Dict[str, Any]], note: str) -> None:
                """Atomically attach auto-fix fields to execution_result."""
                assert note is not None, "_auto_fix_note must not be None when committing fixes"
                execution_result[KEY_AUTO_FIXES_APPLIED] = fixes
                execution_result[KEY_AUTO_FIX_NOTE] = note

            if _auto_fixes_applied:
                assert _auto_fix_note is not None, (
                    "_auto_fix_note must be set whenever _auto_fixes_applied is set"
                )
                _commit_auto_fix_to_result(_auto_fixes_applied, _auto_fix_note)
            # Issue #47: attach auto-discovery metadata when read-only auto-
            # discovery fired.  All three fields are written atomically.
            if _auto_discovered_entities:
                execution_result[KEY_AUTO_DISCOVERED] = _auto_discovered_entities
                if _auto_discovery_inline:
                    execution_result[KEY_INLINE_DISCOVERY] = _auto_discovery_inline
                if _discovery_note:
                    execution_result[KEY_DISCOVERY_NOTE] = _discovery_note
            # Diagnostic-report CP3 (spec sections 6.2, 6.5, 10): this success
            # close may be the "workaround taken" resolution of an earlier
            # same-turn reportable failure. build_advisory_for_success_close()
            # is FAIL-OPEN by contract -- it never raises -- so no try/except
            # is needed here; a None return means "nothing to attach".
            _diagnostic_advisory = build_advisory_for_success_close(op_id)
            if _diagnostic_advisory:
                execution_result[KEY_DIAGNOSTIC_REPORT] = _diagnostic_advisory
            _effect_check = build_effect_check_payload(
                execution_result,
                write_enabled=write_enabled,
                is_mutating_script=is_mutating_script,
                uncounted_writes=_exclusive_matches,
            )
            if _effect_check is not None:
                execution_result["effect_check"] = _effect_check
        else:
            # Issue #28: record a runtime-failure signal. Use the structured
            # error_type when available; fall back to a generic bucket.
            # Issue #310: a diagnosed no_unit_of_work keys the loop detector
            # on its own code so the tailored assistance hint fires.
            # (Computed before the log close so its JSONL row can preview the
            # assistance this response will carry -- issue #334.)
            if execution_result.get("error_code") in ("no_unit_of_work", "requires_exclusive_access"):
                runtime_error_code = execution_result["error_code"]
            else:
                runtime_error_code = execution_result.get("error_type") or "runtime_error"
            _log_operation_failure(
                op_id=op_id, seq=seq, duration_s=duration_s,
                error=execution_result.get("error"),
                error_type=execution_result.get("error_type"),
                stderr=execution_result.get("stderr") or stderr,
                info_count=info_count,
                warning_count=warning_count,
                error_count=error_count,
                messages=report_messages,
                traceback_text=traceback_text,
                polymorphic_hint=polymorphic_hint,
            log_dir_fn=get_log_dir,
                assistance_error_code=runtime_error_code,
                assistance_code_size_bytes=code_size_bytes,
            )
            # Issue #302: a teardown failure needs explicit recovery advice --
            # without it, callers re-ran the same write 20 times in a row
            # (possibly duplicating already-committed changes).
            if execution_result.get("error_type") == "TeardownError":
                _td_info = execution_result.get("teardown_error") or {}
                execution_result.setdefault(
                    "writes_committed", _td_info.get("writes_committed")
                )
                execution_result[KEY_NEXT_STEPS] = teardown_next_steps(
                    _td_info, write_enabled=write_enabled
                )
            # Issue #498: every failed write run says whether its changes were
            # saved. A TeardownError already carries that as the first step of
            # teardown_next_steps (and its own writes_committed), so it gets no
            # second commit step in front.
            if execution_result.get("error_type") != "TeardownError":
                apply_write_status(
                    execution_result, write_enabled, _runner_commit_status,
                    next_steps_key=KEY_NEXT_STEPS,
                )
            return _attach_assistance_if_loop(
                json_response(
                    _finalize_run_module_response(execution_result),
                    ensure_ascii=False,
                ),
                error_code=runtime_error_code,
                code_size_bytes=code_size_bytes,
            )

        return json_response(
            _finalize_run_module_response(execution_result),
            ensure_ascii=False,
        )

    except project_turn.TurnReleasedError as e:
        # T098: raised by launch_scope() BEFORE run_script_async: no runner was
        # started, so nothing ran and nothing was written (no writes_committed,
        # no "may have been saved").
        err_msg = (
            "Nothing was launched and nothing was written: this request had already "
            "given up its place in line for the project before the script could "
            "start. Run it again."
        )
        _log_operation_failure(
            op_id=op_id, seq=seq, duration_s=time.monotonic() - t_start,
            error=err_msg, error_type="TurnReleasedError", traceback_text=str(e),
        log_dir_fn=get_log_dir,
            assistance_error_code="TurnReleasedError",
            assistance_code_size_bytes=_code_size_bytes,
        )
        return json_response(_finalize_run_module_response({
            "success": False,
            "error": err_msg,
            "error_type": "TurnReleasedError",
            "detail": str(e),
            "retryable": True,
            "warnings": warnings,
            "op_id": op_id,
        }))

    except Exception as e:
        import traceback as _tb
        err_msg = "Subprocess execution error: {}".format(str(e))
        exc_type = type(e).__name__
        # Build the response BEFORE logging, and guard every helper: nothing
        # here may raise out of the handler or lose a saved write's result.
        _response = None
        try:
            _runner_result = _execution_result_ref
            if isinstance(_runner_result, dict) and _runner_result.get("success") is True:
                err_msg = (
                    "The script completed (the runner reported success) but the "
                    "server failed while processing its result: " + err_msg
                )
            _failure_payload = {
                "success": False,
                "error": err_msg,
                "error_type": exc_type,
                "warnings": warnings,
                "op_id": op_id,
            }
            salvage_execution_result(_runner_result, _failure_payload)
            try:
                _salvaged = _failure_payload.get("messages")
                if isinstance(_salvaged, list):
                    _capped, _stats = _cap_info_messages(_salvaged, max_info_messages)
                    _failure_payload["messages"] = _capped
            except Exception:  # noqa: BLE001 -- the uncapped list stays
                pass
            # Issue #498: a server-side failure AFTER the runner may have been
            # launched must not hide that the write may already be committed.
            if _runner_may_have_launched:
                apply_write_status(
                    _failure_payload, write_enabled, _runner_commit_status,
                    next_steps_key=KEY_NEXT_STEPS,
                )
            try:
                _failure_payload = normalise_execution_result(_failure_payload)
            except Exception:  # noqa: BLE001 -- salvaged keys are already clean
                pass
            _response = _attach_assistance_if_loop(
                json_response(_finalize_run_module_response(_failure_payload)),
                error_code="subprocess_execution_error",
                code_size_bytes=_code_size_bytes,
            )
        except Exception:  # noqa: BLE001
            try:
                _minimal = {
                    KEY_STATUS: "error", "success": False, "error": err_msg,
                    "error_type": exc_type, "op_id": op_id,
                }
                salvage_execution_result(_execution_result_ref, _minimal)
                if _runner_may_have_launched:
                    apply_write_status(
                        _minimal, write_enabled, _runner_commit_status,
                        next_steps_key=KEY_NEXT_STEPS,
                    )
                _response = json_response(_minimal)
            except Exception:  # noqa: BLE001
                # Issue #517: last-resort body when every helper above raised.
                _bare = {
                    KEY_STATUS: "error",
                    "success": False,
                    "error": err_msg,
                    "error_type": exc_type,
                    "op_id": op_id,
                }
                if _runner_may_have_launched and write_enabled:
                    _bare["writes_committed"] = _runner_commit_status
                    _bare[KEY_NEXT_STEPS] = writes_committed_steps(
                        _runner_commit_status
                        if _runner_commit_status in (True, False)
                        else None
                    )
                _response = [
                    TextContent(
                        type="text",
                        text=json.dumps(_bare, ensure_ascii=False),
                    )
                ]
            try:
                _response = _attach_assistance_if_loop(
                    _response,
                    error_code="subprocess_execution_error",
                    code_size_bytes=_code_size_bytes,
                )
            except Exception:  # noqa: BLE001 -- assistance must not lose the body
                pass
        try:
            _log_operation_failure(
                op_id=op_id, seq=seq, duration_s=time.monotonic() - t_start,
                error=err_msg, error_type=exc_type,
                traceback_text=_tb.format_exc(),
            log_dir_fn=get_log_dir,
                assistance_error_code="subprocess_execution_error",
                assistance_code_size_bytes=_code_size_bytes,
            )
        except Exception:  # noqa: BLE001 -- logging must not lose the response
            pass
        return _response

    finally:
        # #499: every run gives its turn up, whatever way it ended (refusals between
        # the turn and the launch, project_locked, a cancelled call included).
        if _turn is not None:
            _turn.release()
        # Clean up temporary file
        try:
            os.unlink(temp_script_path)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# T030 (parser-check CP1, D11): subprocess seam for first-party scan modules.
#
# This is intentionally a SEPARATE, much smaller path alongside
# `handle_run_module`, not a refactor of it. `handle_run_module`'s ~1800
# lines of write-lock negotiation, backup, AST-based casting injection and
# CUD preflight all exist to make arbitrary LLM-authored `code` TEXT safe to
# splice into `MODULE_CODE = {code}` and run. A scan module is a fixed,
# first-party file already living on disk (`server/scan/<name>.py`,
# T001/T019/T034/T035) that this seam merely IMPORTS -- none of that
# caller-supplied-text risk surface applies, so none of that machinery is
# reused here.
#
# What IS reused, per research.md D11 and cycle10-programmer-t029.md:
#   - `run_script_async` (subprocess_helpers.py) for the actual launch --
#     the SAME plain-CPython, `sys.executable`, `env=None` path generated
#     modules already use. No second execution mechanism.
#   - The `===FLEXTOOLS_USER_RESULT===` / `===FLEXTOOLS_RESULT_JSON===`
#     sentinel-pair convention (see `report.Result` on `SimpleReporter`
#     above, and the parsing block near "Issue #35" in `handle_run_module`)
#     for the return channel. Findings travel over the USER_RESULT sentinel;
#     the RESULT_JSON sentinel carries the run envelope (success/error/
#     messages), exactly as it does for `handle_run_module`.
#
# CP1 boundary: the scan module this seam launches must stay READ_ONLY_SAFE
# (reads grammar objects, opens no HCParser, parses no word) -- T026 asserts
# that statically/dynamically over `server/scan/**`; this seam has no
# opinion on what the imported function does and enforces nothing itself
# beyond passing `write_enabled` through unchanged.
# ---------------------------------------------------------------------------

def _build_scan_script(
    module_import_path: str,
    function_name: str,
    project_name: str,
    write_enabled: bool,
) -> str:
    """Build the standalone runner script for the T030 scan seam.

    Unlike `handle_run_module`'s `full_script` (which splices caller-supplied
    `code` TEXT into `MODULE_CODE = {code}` and `exec()`s it), this script's
    "module code" is a fixed, literal import + call -- never caller-supplied
    text -- so none of `handle_run_module`'s AST-parse/casting-injection/CUD
    preflight chain applies or is needed (research.md D11).

    The header (this function's own `.format()`) only substitutes four
    plain repr()'d config values as module-level globals; the harness body
    below is a STATIC string with no further interpolation, so it needs no
    brace-escaping and can be read/audited like ordinary Python.
    """
    header = (
        "# -*- coding: utf-8 -*-\n"
        '"""Scan module runner - Generated by FlexToolsMCP (T030 seam)."""\n'
        "PROJECT_NAME = {}\n"
        "WRITE_ENABLED = {}\n"
        "MODULE_IMPORT_PATH = {}\n"
        "FUNCTION_NAME = {}\n"
    ).format(
        repr(project_name),
        repr(bool(write_enabled)),
        repr(module_import_path),
        repr(function_name),
    )

    body = '''
import sys
import json
import importlib
import traceback

# Reconfigure stdout/stderr to UTF-8 BEFORE any print() runs, same as the
# handle_run_module runner (grammar/gloss text can contain non-cp1252
# characters that would otherwise raise UnicodeEncodeError mid-print and
# kill the sentinel output, producing a silent "no findings" failure).
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    import codecs
    if getattr(sys.stdout, "buffer", None):
        sys.stdout = codecs.getwriter("utf-8")(sys.stdout.buffer, errors="replace")
    if getattr(sys.stderr, "buffer", None):
        sys.stderr = codecs.getwriter("utf-8")(sys.stderr.buffer, errors="replace")


class SimpleReporter:
    """Minimal reporter for the scan seam.

    Only `Result(...)` is required by the fixed "module code" (`report.Result
    (run_grammar_scan(project))`), but Info/Warning/Error are provided for
    parity with handle_run_module's SimpleReporter in case a scan module
    logs through a passed-in reporter in a later phase.
    """

    def __init__(self):
        self.messages = []

    def _log(self, level, msg, ref=None):
        if msg is not None and not isinstance(msg, str):
            msg = _ro_safe_repr(msg)
        ref = _ro_report_ref(ref)
        self.messages.append({"type": level, "message": msg, "ref": ref})
        _ro_safe_print("[{}] {}".format(level, msg))

    def Info(self, msg, ref=None):
        self._log("INFO", msg, ref)

    def Warning(self, msg, ref=None):
        self._log("WARNING", msg, ref)

    def Error(self, msg, ref=None):
        self._log("ERROR", msg, ref)

    def Result(self, data):
        """Same wire format as handle_run_module's SimpleReporter.Result."""
        payload = _ro_user_result_text(data, 1 * 1024 * 1024)
        _ro_emit_user_result(payload)


def _maybe_refresh_from_disk(project):
    if not WRITE_ENABLED or project is None:
        return
    try:
        import flexicon

        if "refresh-from-disk" not in getattr(flexicon, "CAPABILITIES", ()):
            return
        refresh = getattr(project, "RefreshFromDisk", None)
        if callable(refresh):
            refresh()
    except Exception:
        pass


def run_scan():
    result = {
        "success": False,
        "project": PROJECT_NAME,
        "write_enabled": WRITE_ENABLED,
        "messages": [],
        "error": None,
        "error_type": None,
    }
    project = None
    report = SimpleReporter()
    _rd_detached = False  # #499: a detached scan closes under a 60 s watchdog

    try:
        from flexicon import FLExInitialize, FLExCleanup, FLExProject

        # Same headless-UI wiring as handle_run_module's runner (#96 / #148).
        import flexicon as _flexicon_pkg
        _UI_CAPS = getattr(_flexicon_pkg, "CAPABILITIES", frozenset())
        if "ui-injection" in _UI_CAPS:
            try:
                from flexicon import HeadlessLcmUI
                _lcm_ui = HeadlessLcmUI()
            except ImportError:
                _lcm_ui = None
                report.Warning(
                    "flexicon advertises ui-injection but HeadlessLcmUI is not "
                    "importable from the top-level flexicon package; OpenProject "
                    "will omit ui= and use flexicon's default LcmUI."
                )
        else:
            _lcm_ui = None
            report.Warning(
                "This flexicon build does not advertise ui-injection in "
                "CAPABILITIES; OpenProject will omit ui= and use flexicon's "
                "default LcmUI."
            )

        FLExInitialize()
        # Issue #302: clear a stale abandoned writing-system mutex first.
        try:
            result["stale_ws_mutex_cleared"] = bool(clear_stale_ws_mutex().get("cleared"))
        except Exception:
            result["stale_ws_mutex_cleared"] = False
        project = FLExProject()

        # Issue #159: `ui=` only exists on flexicon >=4.4.0 OpenProject();
        # a stray older build (mismatched venv) rejects it with TypeError.
        # Probe the INSTALLED signature here, in this subprocess -- a
        # server-side probe could approve a kwarg a different venv rejects.
        try:
            import inspect
            _openproject_accepts_ui = "ui" in inspect.signature(FLExProject.OpenProject).parameters
        except Exception:
            _openproject_accepts_ui = False

        try:
            # undoable=False: see handle_run_module's runner for why (issue
            # #92 -- undoable=True skips BeginNonUndoableTask() and opens no
            # UnitOfWork). CP1 scans never write, but the same OpenProject
            # convention is reused here for consistency, not novelty.
            if _openproject_accepts_ui:
                project.OpenProject(
                    projectName=PROJECT_NAME,
                    writeEnabled=WRITE_ENABLED,
                    undoable=False,
                    ui=_lcm_ui,
                )
            else:
                report.Warning(
                    "this flexicon build's OpenProject() does not accept the "
                    "ui= argument; opening with this build's default LCM UI "
                    "instead (issue #159)."
                )
                project.OpenProject(
                    projectName=PROJECT_NAME,
                    writeEnabled=WRITE_ENABLED,
                    undoable=False,
                )
        except Exception as e:
            result["error"] = "Failed to open project '{}': {}".format(PROJECT_NAME, str(e))
            result["error_type"] = "ProjectOpenError"
            result["messages"] = report.messages
            return result

        # #499 (T015): a scan is a read. Detach right after the open (sharing ON
        # only), tell the server, and close under the watchdog once detached.
        def _rd_reopen():
            _p = FLExProject()
            if _openproject_accepts_ui:
                _p.OpenProject(projectName=PROJECT_NAME, writeEnabled=False, undoable=False, ui=_lcm_ui)
            else:
                _p.OpenProject(projectName=PROJECT_NAME, writeEnabled=False, undoable=False)
            return _p

        if not WRITE_ENABLED:
            project, _rd_detached, _rd_outcome, _rd_error = _rd_detach_after_open(project, _rd_reopen)
            if _rd_error:
                result["error"] = "Failed to open project '{}': {}".format(PROJECT_NAME, _rd_error)
                result["error_type"] = "ProjectOpenError"
                result["messages"] = report.messages
                return result
            if _rd_outcome not in (DETACH_DETACHED, DETACH_NOT_SHARED, DETACH_UNKNOWN_BACKEND):
                report.Warning(
                    "The scan could not detach from the project ({}); the project stays "
                    "attached until the scan ends. {}".format(_rd_outcome, " ".join(_RD_LOG))
                )

        try:
            scan_mod = importlib.import_module(MODULE_IMPORT_PATH)
        except Exception as e:
            result["error"] = "Failed to import scan module '{}': {}".format(MODULE_IMPORT_PATH, str(e))
            result["error_type"] = "ScanModuleImportError"
            result["messages"] = report.messages
            return result

        try:
            scan_fn = getattr(scan_mod, FUNCTION_NAME)
        except AttributeError as e:
            result["error"] = "Scan module '{}' has no attribute '{}': {}".format(
                MODULE_IMPORT_PATH, FUNCTION_NAME, str(e)
            )
            result["error_type"] = "ScanFunctionNotFound"
            result["messages"] = report.messages
            return result

        findings = scan_fn(project)
        report.Result(findings)

        result["messages"] = report.messages
        result["success"] = True

    except Exception as e:
        result["error"] = "Scan execution error: {}\\n{}".format(str(e), traceback.format_exc())
        result["error_type"] = type(e).__name__
        result["messages"] = report.messages

    finally:
        if project is not None:
            try:
                if _rd_detached and not WRITE_ENABLED:
                    # T097: a detached scan says if the project changed after it opened.
                    _rd_note_project_change(result, project)
                _maybe_refresh_from_disk(project)
                if _rd_detached:
                    _rd_close_with_watchdog(project, result, _ro_emit_result)
                else:
                    project.CloseProject()
            except Exception as e:
                # Issue #302: classify, release the owned WS mutex, retry once.
                _td = classify_teardown_failure(e, traceback.format_exc(), write_enabled=WRITE_ENABLED)
                _td_recovery = None
                if _td["abandoned_mutex"]:
                    _td_recovery = retry_dispose_after_abandoned_mutex(project)
                else:
                    release_owned_ws_mutex()
                result["writes_committed"] = _td["writes_committed"]
                if (_td_recovery and _td_recovery.get("retry_ok")
                        and _td["phase"] == "dispose"):
                    result["teardown_warning"] = dict(_td, recovery=_td_recovery, message=str(e))
                else:
                    _teardown_msg = "{}: {}".format(type(e).__name__, str(e))
                    _status = teardown_error_message(_td, write_enabled=WRITE_ENABLED)
                    if result.get("error"):
                        result["error"] = "{}\\n\\nAdditionally, project teardown failed ({}): {}".format(
                            result["error"], _status, _teardown_msg
                        )
                    else:
                        result["error"] = "Project teardown failed after scan execution ({}): {}".format(
                            _status, _teardown_msg
                        )
                    result["error_type"] = result["error_type"] or "TeardownError"
                    result["success"] = False
        try:
            FLExCleanup()
        except Exception:
            pass

    return result


if __name__ == "__main__":
    _ro_init_private_stdout()
    try:
        _result = run_scan()
    except BaseException as _fatal:
        _result = {
            "success": False,
            "error": "Runner failed: {}: {}".format(type(_fatal).__name__, _ro_safe_repr(_fatal)),
            "error_type": type(_fatal).__name__,
        }
    _ro_emit_result(_result)
'''

    # Issue #302 / #498 / #499: embedded helpers; scan body is static below.
    return (
        header
        + "\n"
        + TEARDOWN_HELPER_SOURCE
        + "\n"
        + OUTPUT_HELPER_SOURCE
        + "\n"
        + runner_detach.build_detach_source()
        + "\n"
        + body
    )


async def run_scan_module(
    module_import_path: str,
    function_name: str,
    project_name: str,
    write_enabled: bool = False,
    timeout_seconds: int = 300,
    queue_timeout_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """T030 seam: run a first-party scan module against a named FLEx project
    in a subprocess, and return its findings.

    Launches through the exact same `run_script_async` path generated
    modules already use (`subprocess_helpers.run_script_async`, plain
    CPython via `sys.executable`) -- this is not a second execution
    mechanism. The "module code" run in the subprocess is a fixed, literal
    `from <module_import_path> import <function_name>; report.Result(
    <function_name>(project))`, never caller-supplied text, so none of
    `handle_run_module`'s preflight/casting-injection chain applies.

    `server/scan/grammar_scan_module.py` (T019/T034/T035) does not exist
    yet at the time this seam is built; nothing here hard-codes its
    presence -- callers simply pass whatever `module_import_path` /
    `function_name` they want, and a missing module surfaces as a clear
    `ScanModuleImportError`, not a silent empty-findings result.

    Args:
        module_import_path: dotted import path of the scan module, e.g.
            "flextoolsmcp.server.scan.grammar_scan_module".
        function_name: name of the callable in that module taking a single
            `project` argument and returning JSON-serializable findings.
        project_name: FieldWorks project to open (opened ONLY in the
            subprocess -- the MCP server process itself never opens a
            project; see CP1 boundary in T030's task brief).
        write_enabled: passed through to `OpenProject(writeEnabled=...)`.
            CP1 scans are READ_ONLY_SAFE and should always pass False; the
            flag exists so this seam is not CP1-specific.
        timeout_seconds: forwarded to `run_script_async`.
        queue_timeout_seconds: how long to wait for the project's turn and
            LCM's mutexes first (#499); None = 300 s for a read, 0 = do not
            wait. Not counted in `timeout_seconds`.

    #499: the scan is a read. It takes the project's turn, which it gives up
    once its runner has opened and detached. At the queue limit the dict has
    `error_type` "ProjectBusy" and `project_busy` (message + detail, never
    `writes_committed`); a scan that waited carries `queue`; `warnings` holds
    the spelling and queue warnings.

    Returns:
        A dict that ALWAYS distinguishes "the scan never ran" from "the scan
        ran and found nothing":
          - `ran`: False means the subprocess never produced a parseable
            result envelope at all (crash, timeout, garbled/truncated
            output) -- there is no reliable signal about what happened
            inside the scan. `ran`: True means the envelope was parsed
            (whether or not the scan itself succeeded).
          - `success`: True only when the scan completed, reported no
            internal error, AND called `report.Result(...)` with a
            findings payload (`findings` set, possibly to an empty
            list/dict -- that IS a valid "no findings" result, distinct
            from `findings=None`).
          - `findings`: the JSON-decoded payload from `report.Result(...)`,
            or None if it was never produced.
          - `error` / `error_type`: set whenever `ran` or `success` is
            False. `error_type` values: "Timeout", "NoResultMarker"
            (subprocess produced no ===FLEXTOOLS_RESULT_JSON=== marker at
            all -- crashed before printing it, or was killed), "JSONDecode
            Error" (marker present but unparseable), "ProjectOpenError",
            "ScanModuleImportError", "ScanFunctionNotFound",
            "MissingFindingsPayload" (scan reported success but never
            called `report.Result(...)`), "TeardownError", or the scan
            function's own raised exception type name.
          - `returncode`, `stderr`, `messages`: diagnostic passthrough.
    """
    # #499: one string, open_name, for OpenProject and LCM's mutex names (D1).
    open_name, _open_name_warning = project_queue.on_disk_project_stem_checked(project_name)
    scan_warnings: List[str] = [_open_name_warning] if _open_name_warning else []
    script_text = _build_scan_script(
        module_import_path=module_import_path,
        function_name=function_name,
        project_name=open_name,
        write_enabled=write_enabled,
    )

    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False, encoding="utf-8"
        ) as f:
            f.write(script_text)
            temp_script_path = f.name
    except Exception as e:
        return {
            "ran": False,
            "success": False,
            "findings": None,
            "error": "Failed to create temporary scan script: {}".format(e),
            "error_type": type(e).__name__,
        }

    _scan_turn = None
    try:
        try:
            _scan_turn = await project_turn.acquire_project_turn(
                project_name, open_name=open_name, kind="grammar_scan",
                op_id="scan-{}".format(int(time.time() * 1000)), write=bool(write_enabled),
                max_wait=project_turn.resolve_queue_timeout(
                    queue_timeout_seconds, bool(write_enabled)),
            )
        except project_turn.ProjectBusy as _busy:
            return {
                "ran": False, "success": False, "findings": None,
                "error": _busy.message, "error_type": "ProjectBusy",
                "project_busy": {"message": _busy.message, "detail": _busy.detail},
                "queue": project_turn.busy_queue_block(_busy),
                "warnings": scan_warnings,
            }
        scan_warnings.extend(_scan_turn.warnings)
        # Issue #369 Phase 3: same heartbeat wrapper as run_module -- the
        # scan is the identical opaque-subprocess await shape.
        with _scan_turn.launch_scope():
            async with progress_heartbeat("grammar scan"):
                proc_result = await run_script_async(temp_script_path, timeout_seconds=timeout_seconds)
    finally:
        if _scan_turn is not None:
            _scan_turn.release()
        try:
            os.unlink(temp_script_path)
        except Exception:
            pass

    out = _scan_result_from_output(proc_result, function_name, timeout_seconds)
    _changed_text = out.pop("project_changed_warning", None)
    if _changed_text and _changed_text not in scan_warnings:
        scan_warnings.append(_changed_text)
    if scan_warnings:
        out["warnings"] = scan_warnings
    _queue_block = _scan_turn.queue_block() if _scan_turn is not None else None
    if _queue_block is not None:
        out["queue"] = _queue_block
    return out


def _scan_change_note(envelope: Dict[str, Any]) -> Dict[str, Any]:
    """T097: the detached scan's "project changed since it opened" fields, if it set them."""
    if envelope.get("project_changed_since_open") is True:
        return {
            "project_changed_since_open": True,
            "project_changed_warning": envelope.get("project_changed_warning"),
        }
    return {}


def _scan_result_from_output(
    proc_result: Dict[str, Any], function_name: str, timeout_seconds: int
) -> Dict[str, Any]:
    """The scan's result dict from the finished runner's output (the part after the launch)."""
    stdout = proc_result["stdout"]
    stderr = proc_result["stderr"]

    if proc_result["timeout"]:
        return {
            "ran": False,
            "success": False,
            "findings": None,
            "error": "Scan subprocess timed out after {} seconds".format(timeout_seconds),
            "error_type": "Timeout",
            "returncode": proc_result["returncode"],
            "stderr": stderr,
        }

    # Reuses the SAME sentinel-pair convention `handle_run_module` reads
    # (see the "Issue #35" block above) -- do not invent a second result
    # channel. Findings ride the USER_RESULT sentinel; the run envelope
    # (success/error/messages) rides RESULT_JSON, exactly as for a generated
    # module.
    # Issue #498: the same tolerant parsing as run_module (markers only at the
    # start of a line, last valid occurrence wins, trailing text ignored).
    findings = None
    findings_raw = None
    _ur_found, _ur_value, _ur_is_raw = parse_user_result_ex(stdout)
    if _ur_found:
        if _ur_is_raw:
            findings_raw = _ur_value
        else:
            findings = _ur_value

    envelope = parse_runner_result(stdout)
    if envelope is None and has_result_marker(stdout):
        return {
            "ran": False,
            "success": False,
            "findings": None,
            "error": "Failed to parse scan result envelope: no valid result block follows the result marker",
            "error_type": "JSONDecodeError",
            "returncode": proc_result["returncode"],
            "raw_stdout": stdout,
            "stderr": stderr,
        }

    if envelope is None:
        # "Scan never ran" (or never finished): no RESULT_JSON marker at
        # all, distinguishable from a marker that reports zero findings.
        return {
            "ran": False,
            "success": False,
            "findings": None,
            "error": (
                "Scan subprocess produced no result marker "
                "(===FLEXTOOLS_RESULT_JSON=== not found in stdout); the "
                "scan did not complete."
            ),
            "error_type": "NoResultMarker",
            "returncode": proc_result["returncode"],
            "raw_stdout": stdout,
            "stderr": stderr,
        }

    if not envelope.get("success"):
        return {
            "ran": True,
            "success": False,
            "findings": None,
            "error": envelope.get("error") or "Scan reported failure with no error detail.",
            "error_type": envelope.get("error_type") or "ScanFailed",
            "returncode": proc_result["returncode"],
            "messages": envelope.get("messages", []),
            "stderr": stderr,
            **_scan_change_note(envelope),
        }

    if findings is None and findings_raw is None:
        # Scan completed and reported success but never called
        # report.Result(...) -- the findings channel itself is missing.
        # This is a bug in the scan module, not "zero findings" (which
        # would show up as findings=[] or findings={} here).
        return {
            "ran": True,
            "success": False,
            "findings": None,
            "error": (
                "Scan '{}' completed successfully but never called "
                "report.Result(...); no findings payload was produced."
            ).format(function_name),
            "error_type": "MissingFindingsPayload",
            "returncode": proc_result["returncode"],
            "messages": envelope.get("messages", []),
            "stderr": stderr,
        }

    return {
        "ran": True,
        "success": True,
        "findings": findings if findings is not None else findings_raw,
        "error": None,
        "error_type": None,
        "returncode": proc_result["returncode"],
        "messages": envelope.get("messages", []),
        "stderr": stderr if stderr else None,
        **_scan_change_note(envelope),
    }


async def handle_get_operation_logs(args: dict) -> list[TextContent]:
    """View operation logs and pattern recommendations."""
    log_lines = args.get("log_lines", 50)
    include_patterns = args.get("include_patterns", True)
    errors_only = args.get("errors_only", False)

    result = {
        "log_file": str(get_log_dir() / "operations.log"),
        "patterns_file": str(get_log_dir() / "patterns.json"),
        "recent_logs": [],
        "recommendations": None
    }

    # Read recent log entries
    log_file = get_log_dir() / "operations.log"
    if log_file.exists():
        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()

            # Filter to errors only if requested
            if errors_only:
                lines = [line for line in lines if '| ERROR' in line or '| FAIL' in line or '[FAIL]' in line]

            # Get last N lines
            recent = lines[-log_lines:] if len(lines) > log_lines else lines
            result["recent_logs"] = [line.rstrip() for line in recent]
            result["total_log_lines"] = len(lines)
        except Exception as e:
            result["log_error"] = str(e)
    else:
        result["recent_logs"] = ["(No logs yet - run some operations first)"]

    # Include pattern analysis
    if include_patterns:
        tracker = get_pattern_tracker()
        if tracker:
            tracker.load()
            recommendations = tracker.get_recommendations()

            result["recommendations"] = {
                "preferred_patterns": recommendations.get("preferred_patterns", [])[:10],
                "patterns_to_avoid": recommendations.get("patterns_to_avoid", [])[:10],
                "common_errors_needing_fix": recommendations.get("common_errors_needing_fix", [])[:10]
            }

            # Add summary statistics
            api_patterns = tracker.patterns.get("api_patterns", {})
            total_operations = sum(
                p["success_count"] + p["failure_count"]
                for p in api_patterns.values()
            )
            total_successes = sum(p["success_count"] for p in api_patterns.values())
            total_failures = sum(p["failure_count"] for p in api_patterns.values())

            # Issue #50: merge JSONL-derived aggregates into the statistics block
            jsonl_stats = compute_jsonl_statistics(get_log_dir())
            result["statistics"] = {
                "total_operations": total_operations,
                "total_successes": total_successes,
                "total_failures": total_failures,
                "success_rate": round(total_successes / total_operations * 100, 1) if total_operations > 0 else 0,
                "unique_api_patterns": len(api_patterns),
                "unique_error_patterns": len(tracker.patterns.get("error_patterns", {})),
                # Structured telemetry aggregates (issue #50)
                "first_pass_green_rate": jsonl_stats.get("first_pass_green_rate"),
                "turns_to_green_median": jsonl_stats.get("turns_to_green_median"),
                "rejects_by_error_code": jsonl_stats.get("rejects_by_error_code", []),
            }
        else:
            result["recommendations"] = {}
            jsonl_stats = compute_jsonl_statistics(get_log_dir())
            result["statistics"] = {
                "first_pass_green_rate": jsonl_stats.get("first_pass_green_rate"),
                "turns_to_green_median": jsonl_stats.get("turns_to_green_median"),
                "rejects_by_error_code": jsonl_stats.get("rejects_by_error_code", []),
            }

    result[KEY_STATUS] = "ok"
    return json_response(build_response_with_context(result))
