#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Shared kernel state for FlexToolsMCP.

Manages:
- APIIndex (loaded API documentation)
- SessionState (session configuration and history)
- PatternTracker (API usage patterns)
- Logging configuration
- Lazy module loading for optional dependencies (Feature 4)
"""

import json
import logging
import os
import logging.handlers
import re
import time
import asyncio
from pathlib import Path
from datetime import datetime
from typing import Optional, Tuple, Dict, List, TYPE_CHECKING
from dataclasses import dataclass, field

# Import local modules
from .session import SessionState

if TYPE_CHECKING:
    # APIIndex lives in src/flextoolsmcp/server.py (sibling of this package),
    # re-exported lazily via flextoolsmcp.server.__getattr__. Type-only import
    # so the runtime stays cycle-free (server.py imports this kernel module).
    from flextoolsmcp.server import APIIndex

# Import PatternTracker (will be defined in patterns.py later, for now import from server.py)
# This is imported at module level after everything is set up

# ===== Feature 4: Lazy Module Loading =====

# Track MCP import errors
_mcp_error: Optional[str] = None
try:
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, TextContent, CallToolResult
except ImportError as exc:
    _mcp_error = str(exc)
    Server = None  # type: ignore
    stdio_server = None  # type: ignore
    Tool = None  # type: ignore
    TextContent = None  # type: ignore
    CallToolResult = None  # type: ignore


def check_mcp_available() -> Tuple[bool, Optional[str]]:
    """Check if MCP library is available.

    Returns:
        Tuple of (is_available, error_message)
    """
    if _mcp_error:
        return False, _mcp_error
    return True, None


def _ensure_flexicon() -> Tuple[Optional[object], Optional[str]]:
    """Ensure Flexicon is available and can be imported.

    Follows the pattern from liblcm_extractor.init_pythonnet().

    Returns:
        Tuple of (module, error_message) where module is None if import failed
    """
    try:
        # Flexicon is now a PyPI package (pip install pyflexicon, imported as
        # `flexicon`), so a plain import works in both installed and source runs.
        import flexicon  # type: ignore
        return flexicon, None
    except ImportError as e:
        error_msg = f"Flexicon not available: {e}"
        return None, error_msg
    except Exception as e:
        error_msg = f"Error loading Flexicon: {e}"
        return None, error_msg


# ===== Logging Setup =====

_ENV_LOG_DIR = "FLEXTOOLSMCP_LOG_DIR"
_ENV_STATELESS_CLIENT = "FLEXTOOLS_STATELESS"


def is_stateless_client_mode() -> bool:
    """True when the MCP runs for ephemeral clients (issue #142).

    Hermes/OpenClaw-style hosts start a fresh process per turn, so in-memory
    discovery state cannot survive. When enabled, API discovery gates are skipped
    (same effect as ``source='existing'``); write-safety and casting are unchanged.
    """
    val = os.environ.get(_ENV_STATELESS_CLIENT, "").strip().lower()
    return val in ("1", "true", "yes", "on")


def should_skip_discovery_gates(
    *,
    skip_api_check: bool = False,
    provenance_existing: bool = False,
    stateless: Optional[bool] = None,
) -> bool:
    """Whether api_discovery_required and undiscovered_entity gates are bypassed.

    `stateless` is the stateless-client reading; None reads the environment.
    The shared preflight module passes its HostProbe's answer.
    """
    if stateless is None:
        stateless = is_stateless_client_mode()
    return skip_api_check or provenance_existing or stateless


def discovery_gate_skip_note(
    *,
    skip_api_check: bool = False,
    provenance_existing: bool = False,
    stateless: Optional[bool] = None,
) -> str:
    """Human-readable reason string for skipped discovery gates (checks[] note)."""
    if stateless is None:
        stateless = is_stateless_client_mode()
    if skip_api_check:
        return "skipped (skip_api_check)"
    if provenance_existing:
        return "skipped (source=existing)"
    if stateless:
        return "skipped (FLEXTOOLS_STATELESS=1)"
    return "skipped"


def get_log_dir() -> Path:
    """Get the log directory path (~/.flextoolsmcp/logs/ by default).

    Override with the ``FLEXTOOLSMCP_LOG_DIR`` environment variable (absolute
    path). Pytest sets this for the whole suite so test runs do not write into
    the user's real log tree (issue #173).
    """
    override = os.environ.get(_ENV_LOG_DIR)
    if override:
        log_dir = Path(override)
    else:
        log_dir = Path.home() / ".flextoolsmcp" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir


# Custom attribute marker for the cross-session handler. Set on
# RotatingFileHandler instances that target the always-on operations.log
# (NOT per-session files). rotate_logging_to_session() refuses to remove
# any handler bearing this flag, so [TOOL CALL] / [FAIL] markers always
# land in the durable cross-session log regardless of session rotation.
_CROSS_SESSION_HANDLER_FLAG = "_flextoolsmcp_cross_session"


# Cross-session operations.log retention (issue #110). Size-based rotation with a
# small backupCount silently discards multi-day spans: jsonl + per-session logs
# kept the data, but logscan byte cursors on operations.log saw a hole. Session
# logs rotate more often and need fewer backups; the durable rollup keeps more.
_OPERATIONS_LOG_MAX_BYTES = 5 * 1024 * 1024
_OPERATIONS_LOG_BACKUP_COUNT = 12
_SESSION_LOG_BACKUP_COUNT = 3


def _make_file_handler(
    log_file: Path,
    *,
    max_bytes: int = _OPERATIONS_LOG_MAX_BYTES,
    backup_count: int = _SESSION_LOG_BACKUP_COUNT,
):
    """Build the standard rotating file handler with our format. Helper to
    avoid drift between setup_logging and rotate_logging_to_session."""
    from logging.handlers import RotatingFileHandler
    handler = RotatingFileHandler(
        log_file,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding='utf-8'
    )
    handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter(
        '%(asctime)s | %(levelname)-7s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    handler.setFormatter(formatter)
    return handler


def _sanitize_session_id(session_id: str) -> str:
    """Make a session_id safe to embed in a filename.

    Since issue #42 the session_id is a semantic anchor (e.g.
    ``auto-<project name>``) that can contain spaces or path separators.
    Collapse anything outside [A-Za-z0-9._-] to an underscore so the log
    filename is always well-formed on every platform.
    """
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", session_id).strip("_")
    return cleaned or "session"


def _build_session_log_path(session_id: str) -> Path:
    """Return the on-disk path for a per-session log file.

    The dated folder and time component are taken from the WALL CLOCK, not
    from ``session_id``. Before issue #42 the session_id was itself a
    ``YYYYMMDD-HHMMSS`` timestamp, so this code sliced ``session_id[:8]`` to
    build the ``logs/YYYY-MM-DD/`` folder. Issue #42 changed session_id into a
    semantic identity anchor (``auto-<project>`` / uuid4 hex), which made that
    slice produce junk ``auto*`` folders and dropped the date/time stamp from
    the filename. Deriving date and time from the clock restores the stamped
    layout while keeping the semantic id as a human-readable label:

        logs/YYYY-MM-DD/session_HHMMSS_<session_id>.log
    """
    now = time.localtime()
    dated_dir = get_log_dir() / time.strftime("%Y-%m-%d", now)
    dated_dir.mkdir(parents=True, exist_ok=True)
    time_part = time.strftime("%H%M%S", now)
    return dated_dir / f"session_{time_part}_{_sanitize_session_id(session_id)}.log"


# --- Legacy log-folder migration -------------------------------------------

# A well-formed dated folder is exactly YYYY-MM-DD. Anything else at the log
# root (e.g. the pre-fix 'auto--M-yP' junk folders) is a migration candidate.
_DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Matches 'session_<id>.log' plus optional rotating-backup suffix '.1'/'.2'/...
_LEGACY_LOG_RE = re.compile(r"^session_(?P<id>.+?)\.log(?:\.(?P<backup>\d+))?$")


def _infer_log_datetime(path: Path) -> Tuple[str, str]:
    """Best-effort ``(YYYY-MM-DD, HHMMSS)`` for a legacy session log file.

    Prefer the first line's timestamp (our formatter writes
    ``%Y-%m-%d %H:%M:%S | ...``); fall back to the file's mtime, then to the
    current wall clock so the file always lands in a sane dated folder.
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            first = fh.readline()
        m = re.match(r"(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})", first)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}", f"{m.group(4)}{m.group(5)}{m.group(6)}"
    except OSError:
        pass
    try:
        lt = time.localtime(path.stat().st_mtime)
        return time.strftime("%Y-%m-%d", lt), time.strftime("%H%M%S", lt)
    except OSError:
        lt = time.localtime()
        return time.strftime("%Y-%m-%d", lt), time.strftime("%H%M%S", lt)


def _unique_migration_target(target: Path) -> Path:
    """Return ``target`` or, if it exists, a ``..._dupN`` variant so migration
    never overwrites an already-present log (preserving any '.N' backup suffix)."""
    if not target.exists():
        return target
    m = re.match(r"^(?P<head>.+?\.log)(?P<suffix>\.\d+)?$", target.name)
    head = m.group("head") if m else target.name
    suffix = (m.group("suffix") if m else None) or ""
    stem = head[:-4] if head.endswith(".log") else head
    n = 1
    while True:
        cand = target.with_name(f"{stem}_dup{n}.log{suffix}")
        if not cand.exists():
            return cand
        n += 1


def migrate_legacy_session_logs(log_dir: Optional[Path] = None) -> List[Tuple[Path, Path]]:
    """Relocate pre-fix per-session logs into proper dated folders.

    The pre-#42-aware logging code sliced a semantic session_id as if it were a
    timestamp, creating malformed folders like ``auto--M-yP`` with stamp-less
    ``session_<id>.log`` files inside. This walks the log root and, for every
    ``session_*.log[.N]`` file living OUTSIDE a real ``YYYY-MM-DD`` folder,
    moves it into ``logs/<inferred-date>/`` with the corrected
    ``session_HHMMSS_<id>.log`` name (date/time inferred via
    ``_infer_log_datetime``). Emptied malformed folders are removed.

    Best-effort and idempotent: never raises, never overwrites, and skips the
    always-on ``operations.log`` family. Returns the ``(src, dest)`` pairs moved.
    """
    root = log_dir or get_log_dir()
    moved: List[Tuple[Path, Path]] = []
    try:
        entries = list(root.iterdir())
    except OSError:
        return moved

    for entry in entries:
        # Real dated folders are already correct.
        if entry.is_dir() and _DATE_DIR_RE.match(entry.name):
            continue

        if entry.is_dir():
            try:
                candidates = [f for f in entry.iterdir() if f.is_file()]
            except OSError:
                continue
        elif entry.is_file() and not entry.name.startswith("operations.log"):
            candidates = [entry]  # a stray session log loose at the root
        else:
            continue

        for src in candidates:
            m = _LEGACY_LOG_RE.match(src.name)
            if not m:
                continue
            date_str, time_str = _infer_log_datetime(src)
            dest_dir = root / date_str
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue
            name = f"session_{time_str}_{_sanitize_session_id(m.group('id'))}.log"
            if m.group("backup"):
                name = f"{name}.{m.group('backup')}"
            target = _unique_migration_target(dest_dir / name)
            try:
                src.replace(target)  # atomic within the same filesystem
                moved.append((src, target))
            except OSError:
                continue

        # Drop the malformed folder if migration emptied it.
        if entry.is_dir():
            try:
                next(entry.iterdir())
            except StopIteration:
                try:
                    entry.rmdir()
                except OSError:
                    pass
            except OSError:
                pass

    return moved


def setup_logging(session_id: str = ""):
    """Configure file and console logging for operations.

    Args:
        session_id: Optional session identity anchor (since issue #42 this is a
                   semantic id such as ``auto-<project>`` or a uuid4 hex, NOT a
                   timestamp). If provided, logs are stored in
                   logs/YYYY-MM-DD/session_HHMMSS_<session_id>.log where the
                   date and time come from the wall clock at attach time.
                   If not provided, logs go to logs/operations.log for backward compatibility

    The cross-session handler (operations.log) is always attached and marked
    with `_CROSS_SESSION_HANDLER_FLAG=True` so that rotate_logging_to_session
    never removes it. This guarantees [TOOL CALL] and other operation markers
    survive rotation and reach the durable log (issue #19).
    """
    log_dir = get_log_dir()

    # Always-on cross-session log file
    cross_session_log = log_dir / "operations.log"

    # Create a logger for operations
    logger = logging.getLogger("flextoolsmcp.operations")
    logger.setLevel(logging.DEBUG)

    # Avoid adding duplicate handlers
    if not logger.handlers:
        # Cross-session handler -- attached for the lifetime of the process
        cross_handler = _make_file_handler(
            cross_session_log,
            max_bytes=_OPERATIONS_LOG_MAX_BYTES,
            backup_count=_OPERATIONS_LOG_BACKUP_COUNT,
        )
        setattr(cross_handler, _CROSS_SESSION_HANDLER_FLAG, True)
        logger.addHandler(cross_handler)

        # One-time heal of pre-fix malformed 'auto*' log folders left by builds
        # that sliced the session_id as a timestamp. Best-effort; startup must
        # never fail because a log file couldn't be moved.
        try:
            healed = migrate_legacy_session_logs(log_dir)
            if healed:
                logger.info(
                    f"Migrated {len(healed)} legacy session log file(s) into dated folders."
                )
        except Exception:
            pass

        # If a session_id was provided at startup, also attach the per-session
        # handler immediately. (Normal flow: setup_logging() is called without
        # session_id at process start; rotate_logging_to_session() adds the
        # per-session handler later when flextools_start fires.)
        if session_id:
            session_log = _build_session_log_path(session_id)
            logger.addHandler(_make_file_handler(session_log))

    return logger


def rotate_logging_to_session(session_id: str) -> None:
    """Add a per-session log handler without disturbing the cross-session one.

    Called by the start handler when flextools_start fires. Previously this
    function removed ALL RotatingFileHandlers (including operations.log),
    which is why ~74 [TOOL CALL] records vanished across 13 sessions in the
    shipped logs (issue #19). It now:

      1. Removes ONLY the previous per-session handler (the one without the
         `_CROSS_SESSION_HANDLER_FLAG` marker), so consecutive starts don't
         keep stacking session files.
      2. Adds a new per-session handler for the incoming session_id.
      3. Leaves the cross-session operations.log handler alone -- every
         record continues to fan out to BOTH the durable cross-session log
         AND the new per-session log.

    Args:
        session_id: Session identity anchor (since issue #42 a semantic id such
            as ``auto-<project>`` or a uuid4 hex, NOT a timestamp). The dated
            folder and time stamp in the filename come from the wall clock.
    """
    global operations_logger

    if not operations_logger:
        return

    # Remove ONLY the previous per-session handler (NOT the cross-session one)
    for handler in operations_logger.handlers[:]:
        if isinstance(handler, logging.handlers.RotatingFileHandler):
            if getattr(handler, _CROSS_SESSION_HANDLER_FLAG, False):
                continue  # keep the cross-session handler attached
            operations_logger.removeHandler(handler)
            handler.close()

    # Build the dated/timestamped path from the wall clock (NOT from
    # session_id -- see _build_session_log_path for why).
    log_file = _build_session_log_path(session_id)

    # Add new file handler for the session
    operations_logger.addHandler(_make_file_handler(log_file))
    operations_logger.info(f"Switched to session log: {log_file.name}")
    _emit_session_header(session_id)


def get_current_session_log_path() -> Optional[Path]:
    """Return the Path of the currently active PER-SESSION log file (NOT the
    always-on cross-session ``operations.log``), by inspecting the live
    ``operations_logger``'s handlers -- the same mechanism
    `rotate_logging_to_session()` uses to decide which handler to keep/remove.

    Diagnostic-report feature (CP3, spec sections 5/10): the
    `flextools_prepare_report` tool and the run_module success-close
    auto-offer both need the real on-disk session log path to reconstruct a
    report slice from. Reading it off the live handler's `baseFilename`
    avoids re-deriving the (possibly non-date-shaped) session_id -> directory
    mapping that `rotate_logging_to_session()` computes internally.

    Returns None if no per-session handler is attached yet (e.g.
    `flextools_start` has not been called this process) -- callers must
    fail open on None, never crash.
    """
    global operations_logger
    if not operations_logger:
        return None
    for handler in operations_logger.handlers:
        if isinstance(handler, logging.handlers.RotatingFileHandler):
            if getattr(handler, _CROSS_SESSION_HANDLER_FLAG, False):
                continue
            base = getattr(handler, "baseFilename", None)
            if base:
                return Path(base)
    return None


def _emit_session_header(session_id: str) -> None:
    """Write a one-time environment block to the session log.

    Captures versions / OS / python so a .log pasted into a bug report
    is enough to identify the build that produced it -- without requiring
    the user to dig up an MCP startup banner.
    """
    if not operations_logger:
        return

    import platform
    try:
        from .versioning import (
            detect_installed_library_version,
            detect_liblcm_version_from_disk,
        )
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from server.versioning import (  # type: ignore
                detect_installed_library_version,
                detect_liblcm_version_from_disk,
            )
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc

    def _safe(label: str, fn) -> str:
        try:
            return fn() or "(unknown)"
        except Exception as exc:
            return f"(error: {exc})"

    flexicon_ver = _safe("flexicon", lambda: detect_installed_library_version(
        "Flexicon", import_path="flexicon", package_name="pyflexicon"
    ))
    # LibLCM: read from the DLL on disk because the assembly isn't loaded into
    # the CLR yet at session-header time (no project open). Fall back to the
    # assembly-reflection path in case the DLL happens to already be loaded.
    liblcm_ver = _safe("liblcm", lambda: (
        detect_liblcm_version_from_disk()
        or detect_installed_library_version("LibLCM", assembly_name="SIL.LCModel")
    ))

    # Server version: prefer installed package metadata (the common case once
    # distributed via pip/uvx). Fall back to a VERSION file found by walking up
    # from this module, which covers running from a source checkout.
    server_ver = "(unknown)"
    try:
        from importlib.metadata import version as _pkg_version
        server_ver = _pkg_version("flextools-mcp")
    except Exception:
        pass
    if server_ver == "(unknown)":
        try:
            here = Path(__file__).resolve()
            for parent in here.parents:
                version_file = parent / "VERSION"
                if version_file.exists():
                    text = version_file.read_text(encoding="utf-8").strip()
                    if text:
                        server_ver = text
                    break
        except Exception:
            pass

    log = operations_logger
    log.info("=== Session Environment ===")
    log.info(f"Session ID:      {session_id}")
    log.info(f"FlexToolsMCP:    {server_ver}")
    log.info(f"Flexicon:    {flexicon_ver}")
    log.info(f"LibLCM:          {liblcm_ver}")
    log.info(f"Python:          {platform.python_implementation()} {platform.python_version()}")
    log.info(f"OS:              {platform.system()} {platform.release()} ({platform.machine()})")
    log.info("=== End Session Environment ===")


# Lazy-initialized: operations logger is set up in initialize_kernel()
operations_logger: Optional[logging.Logger] = None


# ===== Pattern Tracking =====

# Pattern dict schema constants (avoid stringly-typed keys)
_PATTERN_KEY_API = "api_patterns"
_PATTERN_KEY_ERROR = "error_patterns"
_PATTERN_KEY_SUCCESS = "success_count"
_PATTERN_KEY_FAILURE = "failure_count"

@dataclass
class PatternTracker:
    """Tracks API patterns with success/failure counts for learning.

    Maintains bounded cache (max 1000 API patterns, max 500 error patterns)
    to prevent unbounded memory growth in long-running sessions.
    """
    patterns_file: Optional[Path] = None
    patterns: Dict = field(default_factory=dict)
    _MAX_API_PATTERNS = 1000
    _MAX_ERROR_PATTERNS = 500

    def __post_init__(self):
        if self.patterns_file is None:
            self.patterns_file = get_log_dir() / "patterns.json"
        # Only load if patterns dict is empty (avoid reinitializing)
        if not self.patterns:
            self.load()

    def load(self):
        """Load patterns from disk."""
        if self.patterns_file.exists():
            try:
                with open(self.patterns_file, 'r', encoding='utf-8') as f:
                    self.patterns = json.load(f)
            except Exception as e:
                if operations_logger:
                    operations_logger.warning(f"Failed to load patterns: {e}")
                self.patterns = {_PATTERN_KEY_API: {}, _PATTERN_KEY_ERROR: {}}
        else:
            self.patterns = {_PATTERN_KEY_API: {}, _PATTERN_KEY_ERROR: {}}

    def _evict_stale_patterns(self):
        """Enforce bounded cache size by evicting least recently used patterns."""
        api_patterns = self.patterns.get(_PATTERN_KEY_API, {})
        if len(api_patterns) > self._MAX_API_PATTERNS:
            # Sort by last_used, evict oldest 20%
            sorted_patterns = sorted(
                api_patterns.items(),
                key=lambda x: x[1].get("last_used") or ""
            )
            num_to_remove = len(api_patterns) // 5
            for api_call, _ in sorted_patterns[:num_to_remove]:
                del api_patterns[api_call]

        error_patterns = self.patterns.get(_PATTERN_KEY_ERROR, {})
        if len(error_patterns) > self._MAX_ERROR_PATTERNS:
            sorted_errors = sorted(
                error_patterns.items(),
                key=lambda x: x[1].get("first_seen") or ""
            )
            num_to_remove = len(error_patterns) // 5
            for error_key, _ in sorted_errors[:num_to_remove]:
                del error_patterns[error_key]

    def save(self):
        """Save patterns to disk."""
        try:
            self._evict_stale_patterns()
            # Import here to avoid circular dependency
            from ..json_utils import sort_json_arrays
            patterns_to_save = sort_json_arrays(self.patterns)
            with open(self.patterns_file, 'w', encoding='utf-8') as f:
                json.dump(patterns_to_save, f, indent=2, ensure_ascii=False, sort_keys=True)
        except Exception as e:
            operations_logger.warning(f"Failed to save patterns: {e}")

    def extract_api_calls(self, code: str) -> List[str]:
        """Extract API method calls from code."""
        patterns = []
        # Match patterns like: ClassName(project).Method() or ops.Method()
        method_pattern = r'(\w+Operations)\s*\(\s*\w+\s*\)\s*\.\s*(\w+)'
        for match in re.finditer(method_pattern, code):
            patterns.append(f"{match.group(1)}.{match.group(2)}")

        # Match patterns like: project.MethodName()
        project_pattern = r'project\s*\.\s*(\w+)\s*\('
        for match in re.finditer(project_pattern, code):
            patterns.append(f"project.{match.group(1)}")

        # Match attribute access like: entry.SensesOS, sense.Gloss
        attr_pattern = r'(\w+)\s*\.\s*((?:[A-Z]\w*OS|[A-Z]\w*OC|[A-Z]\w*RS|[A-Z]\w*RC|Gloss\w*|Definition\w*|Headword|Form\w*))'
        for match in re.finditer(attr_pattern, code):
            patterns.append(f"*.{match.group(2)}")

        return list(set(patterns))  # Deduplicate

    def record_operation(self, code: str, success: bool, error_msg: str | None = None, error_type: str | None = None):
        """Record an operation's success or failure for pattern learning."""
        api_calls = self.extract_api_calls(code)

        for api_call in api_calls:
            if api_call not in self.patterns[_PATTERN_KEY_API]:
                self.patterns[_PATTERN_KEY_API][api_call] = {
                    _PATTERN_KEY_SUCCESS: 0,
                    _PATTERN_KEY_FAILURE: 0,
                    "last_used": None,
                    "common_errors": {}
                }

            pattern_data = self.patterns[_PATTERN_KEY_API][api_call]
            pattern_data["last_used"] = datetime.now().isoformat()

            if success:
                pattern_data[_PATTERN_KEY_SUCCESS] += 1
            else:
                pattern_data[_PATTERN_KEY_FAILURE] += 1
                if error_type:
                    if error_type not in pattern_data["common_errors"]:
                        pattern_data["common_errors"][error_type] = {"count": 0, "example": ""}
                    pattern_data["common_errors"][error_type]["count"] += 1
                    if error_msg:
                        pattern_data["common_errors"][error_type]["example"] = error_msg[:200]

        # Track error patterns for FlexLibs bug identification
        if not success and error_msg:
            error_key = self._normalize_error(error_msg)
            if error_key not in self.patterns[_PATTERN_KEY_ERROR]:
                self.patterns[_PATTERN_KEY_ERROR][error_key] = {
                    "count": 0,
                    "examples": [],
                    "api_calls": [],
                    "first_seen": datetime.now().isoformat(),
                    "potential_fix": None
                }

            err_pattern = self.patterns[_PATTERN_KEY_ERROR][error_key]
            err_pattern["count"] += 1
            if len(err_pattern["examples"]) < 3:
                err_pattern["examples"].append({
                    "code": code[:500],
                    "error": error_msg[:500],
                    "timestamp": datetime.now().isoformat()
                })
            for api_call in api_calls:
                if api_call not in err_pattern["api_calls"]:
                    err_pattern["api_calls"].append(api_call)

        self.save()

    def _normalize_error(self, error_msg: str) -> str:
        """Normalize error message to group similar errors."""
        # Remove specific values, keep the pattern
        normalized = error_msg
        # Remove hex addresses
        normalized = re.sub(r'0x[0-9a-fA-F]+', '0x...', normalized)
        # Remove line numbers
        normalized = re.sub(r'line \d+', 'line N', normalized)
        # Remove specific object names in quotes
        normalized = re.sub(r"'[^']{20,}'", "'...'", normalized)
        # Take first 100 chars as key
        return normalized[:100]

    def get_recommendations(self) -> Dict:
        """Get pattern-based recommendations for API usage."""
        recommendations = {
            "preferred_patterns": [],
            "patterns_to_avoid": [],
            "common_errors_needing_fix": []
        }

        # Find high-success patterns
        for api_call, data in self.patterns.get("api_patterns", {}).items():
            total = data["success_count"] + data["failure_count"]
            if total >= 3:  # Need at least 3 uses to make a recommendation
                success_rate = data["success_count"] / total
                if success_rate >= 0.8:
                    recommendations["preferred_patterns"].append({
                        "pattern": api_call,
                        "success_rate": round(success_rate * 100, 1),
                        "uses": total
                    })
                elif success_rate <= 0.3:
                    recommendations["patterns_to_avoid"].append({
                        "pattern": api_call,
                        "success_rate": round(success_rate * 100, 1),
                        "uses": total,
                        "common_errors": list(data.get("common_errors", {}).keys())[:3]
                    })

        # Find recurring errors that need FlexLibs fixes
        for error_key, data in self.patterns.get("error_patterns", {}).items():
            if data["count"] >= 2:  # Recurring error
                recommendations["common_errors_needing_fix"].append({
                    "error_pattern": error_key,
                    "count": data["count"],
                    "affected_apis": data["api_calls"][:5],
                    "potential_fix": data.get("potential_fix")
                })

        # Sort by relevance
        recommendations["preferred_patterns"].sort(key=lambda x: -x["uses"])
        recommendations["patterns_to_avoid"].sort(key=lambda x: x["success_rate"])
        recommendations["common_errors_needing_fix"].sort(key=lambda x: -x["count"])

        return recommendations


# ===== Shared Kernel State =====

# Global session state (shared across all tool handlers)
session_state: SessionState = SessionState()

# Global API index (loaded during server startup)
api_index: Optional["APIIndex"] = None

# Global pattern tracker (lazy-initialized in initialize_kernel() to avoid disk I/O on import)
pattern_tracker: Optional[PatternTracker] = None

# MCP Server instance (lazy loaded in main())
mcp_server: Optional[object] = None

# ===== Write Operation Serialization =====
# Per-project write locks to prevent concurrent CUD operations on same database
# Key: project_name, Value: asyncio.Lock
# Only locked when: write_enabled=True AND is_cud=True
project_write_locks: Dict[str, asyncio.Lock] = {}


def get_project_write_lock(project_name: str) -> asyncio.Lock:
    """Get or create the write lock for a project.

    Write locks serialize CUD (Create/Update/Delete) operations on the same
    FieldWorks project to prevent database corruption from concurrent writes.

    Args:
        project_name: Name of the FieldWorks project

    Returns:
        asyncio.Lock for this project (creates if doesn't exist)
    """
    if project_name not in project_write_locks:
        project_write_locks[project_name] = asyncio.Lock()
    return project_write_locks[project_name]


def get_index_dir() -> Path:
    """Get the working index directory.

    Delegates to file_utils, which returns the in-tree index for source
    checkouts and a user-writable overlay (~/.flextoolsmcp/index, seeded from
    the bundled index) for installed wheels.
    """
    try:
        from ..file_utils import get_index_dir as _impl
    except (ImportError, ValueError) as _index_dir_first_exc:
        try:
            from file_utils import get_index_dir as _impl
        except (ImportError, ValueError) as _index_dir_second_exc:
            raise _index_dir_second_exc from _index_dir_first_exc
    return _impl()


def initialize_kernel() -> Tuple[bool, Optional[str]]:
    """Initialize the kernel state for server startup.

    Checks for required dependencies and sets up shared state.

    Returns:
        Tuple of (success, error_message)
    """
    global api_index, mcp_server, operations_logger, pattern_tracker

    # Initialize logging (moved from module-level to avoid blocking I/O on import)
    operations_logger = setup_logging()

    # Lazy-initialize pattern tracker (moved from module-level to avoid disk I/O on import)
    pattern_tracker = PatternTracker()

    # Check MCP availability
    mcp_available, mcp_error = check_mcp_available()
    if not mcp_available:
        return False, f"MCP library not available: {mcp_error}\nInstall with: pip install mcp"

    # Initialize MCP server
    try:
        mcp_server = Server("flextools-mcp")
        operations_logger.info("MCP server initialized")
    except Exception as e:
        return False, f"Failed to initialize MCP server: {e}"

    # Load API indexes (non-blocking - will load what's available)
    try:
        # APIIndex is defined in src/flextoolsmcp/server.py, which imports this
        # kernel module -- so it can only be imported lazily here (a top-level
        # import would be circular). Dual-path like get_index_dir(): packaged
        # runs go through flextoolsmcp.server (lazy __getattr__ re-export),
        # script-mode runs use the top-level `server` name.
        try:
            from flextoolsmcp.server import APIIndex
        except (ImportError, ValueError) as _api_index_first_exc:
            try:
                from server import APIIndex  # type: ignore[no-redef]
            except (ImportError, ValueError) as _api_index_second_exc:
                raise _api_index_second_exc from _api_index_first_exc
        api_index = APIIndex.load(get_index_dir())
        operations_logger.info("API indexes loaded successfully")
    except (ImportError, ValueError):
        raise
    except Exception as e:
        operations_logger.warning(f"Warning: Could not load API indexes: {e}")
        # Non-fatal error - server can still run with limited functionality

    operations_logger.info("Kernel initialization complete")
    return True, None


def reset_session() -> None:
    """Reset session state for tests and tooling.

    Mutates the existing ``SessionState`` in place so every module that
    imported ``session_state`` at load time observes the reset. Production
    session boundaries go through ``SessionState.configure()``, not this
    function (see issue #171).
    """
    global session_state
    if session_state is None:
        session_state = SessionState()
    else:
        session_state.reset()
    if operations_logger:
        operations_logger.info("Session state reset")


def get_session_state() -> SessionState:
    """Get the current session state."""
    global session_state
    if session_state is None:
        session_state = SessionState()
    return session_state


def set_api_index(index: "APIIndex") -> None:
    """Set the global API index (called by server.py after loading).

    Args:
        index: The APIIndex instance loaded by server.py
    """
    global api_index
    api_index = index


def get_api_index() -> Optional["APIIndex"]:
    """Get the current API index.

    Returns the APIIndex instance, or None if not yet loaded.
    Use this function instead of importing api_index directly to ensure
    you always get the most recent version (especially important after
    set_api_index() is called during server startup).

    Returns:
        The current APIIndex instance, or None
    """
    global api_index
    return api_index


def init_operations_logger() -> logging.Logger:
    """Initialize and return the operations logger.

    Called by server.py at startup to set up logging before handlers are used.

    Returns:
        The initialized logger instance
    """
    global operations_logger
    operations_logger = setup_logging()
    return operations_logger


def get_operations_logger() -> Optional[logging.Logger]:
    """Get the current operations logger.

    Returns the logger instance, or None if not yet initialized.
    Use this function instead of importing operations_logger directly.

    Returns:
        The operations logger instance, or None
    """
    global operations_logger
    return operations_logger


def get_pattern_tracker() -> Optional[PatternTracker]:
    """Get the current pattern tracker.

    Returns the pattern tracker instance, or None if not yet initialized.
    Use this function instead of importing pattern_tracker directly to ensure
    you always get the most recent version (especially important after
    initialize_kernel() is called during server startup).

    Returns:
        The current PatternTracker instance, or None
    """
    global pattern_tracker
    return pattern_tracker


def _register_kernel_module_aliases() -> None:
    """Collapse dual import spellings for kernel and its SessionState module."""
    try:
        from ._dual_path import alias_dual_path_modules
    except (ImportError, ValueError) as _dual_first_exc:
        try:
            from server._dual_path import alias_dual_path_modules
        except (ImportError, ValueError) as _dual_second_exc:
            raise _dual_second_exc from _dual_first_exc

    alias_dual_path_modules(
        ("flextoolsmcp.server.kernel", "server.kernel"),
        ("flextoolsmcp.server.session", "server.session"),
        ("flextoolsmcp.server._dual_path", "server._dual_path"),
    )


_register_kernel_module_aliases()
