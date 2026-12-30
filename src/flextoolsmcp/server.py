#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FLExTools MCP Server

An MCP server that provides AI assistants with searchable documentation
of the LibLCM and FlexLibs APIs for generating FLExTools scripts.
"""

import time as _time_module
_startup_begin = _time_module.time()

import json
import asyncio
import sys
import os
import traceback
import warnings
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, List, Dict, TYPE_CHECKING
from dataclasses import dataclass, field
import io
from contextlib import redirect_stdout, redirect_stderr

_imports_std_done = _time_module.time()

# Suppress noisy third-party warnings and output
os.environ['TRANSFORMERS_VERBOSITY'] = 'error'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
# Cache HuggingFace models under the single user-state root (persistent across
# runs and package upgrades). Only set if the user hasn't chosen their own.
os.environ.setdefault('HF_HOME', str(Path.home() / '.flextoolsmcp' / 'hf'))
warnings.filterwarnings('ignore', message='.*position_ids.*')

# Capture HF Hub unauthenticated warning to log it properly
import warnings as _warnings_module
_hf_warned = False
# Forward non-HF warnings to the hook that was installed BEFORE ours. Calling
# _warnings_module.showwarning from inside the handler would call the handler
# itself and recurse until RecursionError (issue #286). If this module body
# runs a second time (server/__init__.py lazy-loads it via exec_module),
# unwrap our earlier hook instead of stacking another one on top of it.
_original_showwarning = getattr(
    _warnings_module.showwarning, '_flextools_original', _warnings_module.showwarning
)

def _warning_handler(message, category, filename, lineno, file=None, line=None):
    """Custom warning handler to capture and log HF Hub warnings."""
    global _hf_warned
    msg_str = str(message)
    if 'unauthenticated' in msg_str.lower() and not _hf_warned:
        _hf_warned = True
        _log_warning(f"HuggingFace Hub: {msg_str}")
    elif 'unauthenticated' not in msg_str.lower():
        # Show other warnings normally
        _original_showwarning(message, category, filename, lineno, file, line)

_warning_handler._flextools_original = _original_showwarning
_warnings_module.showwarning = _warning_handler

# Ensure src is in sys.path when running as a script
if __package__ is None:
    _src_path = str(Path(__file__).parent)
    if _src_path not in sys.path:
        sys.path.insert(0, _src_path)

_mcp_import_begin = _time_module.time()
from mcp.server import Server  # noqa: F401 -- re-exported via the server package
# lazy loader (`from flextoolsmcp.server import Server`); handler registration
# is inlined at the bottom of this module (issue #369: mcp 2.x-only).
_mcp_import_done = _time_module.time()

_local_imports_begin = _time_module.time()
try:
    from .server.kernel import (
        get_operations_logger,
        session_state,
    )
    from .server.progress import (
        build_progress_reporter,
        get_progress_reporter,
        reset_progress_reporter,
        set_progress_reporter,
    )
    from .server.tool_definitions import TOOLS as TOOL_DEFINITIONS
    from .server.tool_definitions import COLD_START_SAFE_TOOLS, SERVER_INSTRUCTIONS
    from .server.dispatch import get_tool_handler
    from .server.versioning import (
        detect_installed_library_version,
        find_versioned_api_file,
        find_latest_versioned_api_file,
        clear_file_discovery_cache,
    )
    from .server.startup_notices import record_index_refresh_failure
    from .response_utils import error_response
    from . import curated_deprecations
except (ImportError, ValueError) as _local_imports_first_exc:
    try:
        from server.kernel import (
            get_operations_logger,
            session_state,
        )
        from server.progress import (
            build_progress_reporter,
            get_progress_reporter,
            reset_progress_reporter,
            set_progress_reporter,
        )
        from server.tool_definitions import TOOLS as TOOL_DEFINITIONS
        from server.tool_definitions import COLD_START_SAFE_TOOLS, SERVER_INSTRUCTIONS
        from server.dispatch import get_tool_handler
        from server.versioning import (
            detect_installed_library_version,
            find_versioned_api_file,
            find_latest_versioned_api_file,
            clear_file_discovery_cache,
        )
        from server.startup_notices import record_index_refresh_failure
        try:
            from response_utils import error_response
        except (ImportError, ValueError) as _script_bare_exc:
            try:
                from server.response_utils import error_response
            except (ImportError, ValueError) as _script_server_exc:
                _script_bare_exc.__cause__ = _local_imports_first_exc  # preserve first tier in chain
                raise _script_server_exc from _script_bare_exc
        import curated_deprecations
    except (ImportError, ValueError) as _local_imports_second_exc:
        raise _local_imports_second_exc from _local_imports_first_exc
_local_imports_done = _time_module.time()

# Safe logging helper that works even before initialization
def _log_info(msg: str) -> None:
    """Log info message, safely handling None logger during early init."""
    operations_logger = get_operations_logger()
    if operations_logger:
        operations_logger.info(msg)

def _log_error(msg: str) -> None:
    """Log error message, safely handling None logger during early init."""
    operations_logger = get_operations_logger()
    if operations_logger:
        operations_logger.error(msg)

def _log_warning(msg: str) -> None:
    """Log warning message, safely handling None logger during early init."""
    operations_logger = get_operations_logger()
    if operations_logger:
        operations_logger.warning(msg)

# ============================================================
# Flexicon Operations Contract
# ============================================================
# These constants are imported from server.constants
# and are required by pre-commit hooks to verify runtime consistency

# Exception classes used in flexicon namespace
KNOWN_EXCEPTIONS = {
    # Standard exceptions
    "FP_AccessViolationException",
    "FP_ArgumentException",
    "FP_IndexOutOfRangeException",
    "FP_InvalidOperationException",
    "FP_InvalidCastException",
    "FP_KeyNotFoundException",
    "FP_NullReferenceException",
    "FP_OperationCanceledException",
    "FP_TimeoutException",
    # FlexLibs-specific exceptions
    "FP_FileLockedError",
    "FP_FileNotFoundError",
    "FP_MigrationRequired",
    "FP_NullParameterError",
    "FP_ParameterError",
    "FP_ProjectError",
    "FP_ReadOnlyError",
    "FP_RuntimeError",
    "FP_WritingSystemError",
}

# Logging and kernel state are now imported from server.kernel
# See imports at top (from .server.kernel import ...)

# Session state is now imported from server.kernel (initialized there)
# See imports at top (from .server.kernel import session_state)

# Helper validation functions were extracted to validators module
# Import them at the top if needed for use in server.py
import contextlib
from mcp.server.stdio import stdio_server
from mcp.types import (
    Tool,
    TextContent,
)

# Optional imports for semantic search - DEFERRED to on-demand loading
# These imports are intentionally NOT done at module level to avoid 14+ second
# startup penalty. They are imported lazily when semantic search is actually used.
if TYPE_CHECKING:
    pass

SEMANTIC_SEARCH_AVAILABLE = False  # Will be determined at runtime

@dataclass
class SemanticSearch:
    """Handles semantic search using sentence-transformers and FAISS."""
    model: Any = None
    index: Any = None
    items: List[Dict] = field(default_factory=list)
    enabled: bool = False
    model_name: str = "all-MiniLM-L6-v2"  # Lazy-loaded on first search

    @classmethod
    def load(cls, index_dir: Path) -> "SemanticSearch":
        """Load semantic search index from disk."""
        search = cls()

        embeddings_dir = index_dir / "embeddings"
        embeddings_path = embeddings_dir / "embeddings.npy"
        metadata_path = embeddings_dir / "metadata.json"
        faiss_path = embeddings_dir / "faiss.index"

        if not all(p.exists() for p in [embeddings_path, metadata_path, faiss_path]):
            return search

        try:
            # Lazy-import faiss only if embeddings exist (avoids 14+ second startup cost)
            import faiss

            # Load metadata
            with open(metadata_path, "r", encoding="utf-8") as f:
                metadata = json.load(f)
            search.items = metadata.get("items", [])

            # Load FAISS index
            _log_info("Loading semantic search index...")
            # Issue #369 Phase 3: progress milestones mirror the _log_info
            # narration on a 0..3 ladder (total=3). No-op outside a request
            # that supplied a progressToken.
            get_progress_reporter().report_nowait(
                0, total=3, message="Loading semantic search index..."
            )
            search.index = faiss.read_index(str(faiss_path))

            # Store model name for lazy loading (model loads on first search, not at startup)
            search.model_name = metadata.get("_model", "all-MiniLM-L6-v2")
            search.enabled = True
            _log_info("Semantic search ready (model loads on first search)")
            get_progress_reporter().report_nowait(
                1, total=3, message="Semantic search ready (model loads on first search)"
            )
        except ImportError:
            _log_warning("faiss not installed, semantic search disabled")
        except Exception as e:
            _log_warning(f"Failed to load semantic search: {e}")

        return search

    def search(self, query: str, max_results: int = 10, source_filter: str = "all") -> List[Dict]:
        """Perform semantic search on the query."""
        if not self.enabled or not self.index:
            return []

        # Lazy-load model on first search
        if not self.model:
            try:
                # Import SentenceTransformer only on first search (not at startup)
                from sentence_transformers import SentenceTransformer

                cache_dir = Path.home() / '.cache' / 'flextoolsmcp' / 'hf'
                cache_dir.mkdir(parents=True, exist_ok=True)
                model_cache = cache_dir / 'hub' / f'models--sentence-transformers--{self.model_name.replace("/", "--")}'

                if model_cache.exists():
                    _model_msg = f"Loading embedding model '{self.model_name}' from cache..."
                else:
                    _model_msg = f"Downloading embedding model '{self.model_name}' (~50MB, cached for future runs)..."
                _log_info(_model_msg)
                # Issue #369 Phase 3: the load below blocks the event
                # loop, so these are boundary notifications -- queued via
                # report_nowait and flushed when the loop next turns.
                get_progress_reporter().report_nowait(
                    2, total=3, message=_model_msg
                )

                with warnings.catch_warnings(), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    warnings.filterwarnings('ignore')
                    self.model = SentenceTransformer(self.model_name)

                _log_info("Model ready, search in progress...")
                get_progress_reporter().report_nowait(
                    3, total=3, message="Model ready, search in progress..."
                )
            except Exception as e:
                _log_error(f"Failed to load embedding model: {e}")
                return []

        # Encode query
        try:
            import faiss
        except ImportError:
            _log_error("faiss not available for semantic search")
            return []

        query_embedding = self.model.encode([query], convert_to_numpy=True)
        faiss.normalize_L2(query_embedding)

        # Search
        k = min(max_results * 3, len(self.items))  # Get more results for filtering
        scores, indices = self.index.search(query_embedding, k)

        results = []
        # scores[0]/indices[0] are the two parallel outputs of the same faiss
        # search() call, so they are always equal length -- strict=True makes
        # that invariant explicit rather than silently tolerating a mismatch.
        for score, idx in zip(scores[0], indices[0], strict=True):
            if idx < 0 or idx >= len(self.items):
                continue

            item = self.items[idx]

            # Filter by source
            if source_filter != "all" and item.get("source") != source_filter:
                continue

            results.append({
                "score": float(score),
                "source": item.get("source"),
                "entity": item.get("entity"),
                "name": item.get("name"),
                "type": item.get("type"),
                "description": item.get("description", "")[:150],
                "category": item.get("category"),
                "signature": item.get("signature", ""),
            })

            if len(results) >= max_results:
                break

        return results

# Libraries we've already tried to auto-refresh in this process. Refresh shells
# out to refresh.py (seconds, and it needs the extraction source -- pyflexicon,
# FieldWorks DLLs, or flexlibs -- which may be absent), so we attempt it at most
# once per library per process to keep startup and repeated loads fast.
_REFRESH_ATTEMPTED: set = set()


def _library_key_for_prefix(api_prefix: str) -> str:
    """Map an API file prefix to the refresh CLI library key."""
    if api_prefix == "liblcm_api":
        return "liblcm"
    if api_prefix == "flexicon_api":
        return "flexicon"
    return "flexlibs"


def _extract_file_version(api_path: Path) -> str | None:
    """Extract the version from a versioned API filename.

    Handles both naming patterns: ``prefix_vX.Y.Z.json`` and
    ``prefix-vX.Y.Z.json``. Returns None if no version segment is present.
    """
    stem = api_path.stem
    for sep in ("_v", "-v"):
        if sep in stem:
            return stem.split(sep)[-1]
    return None


def _version_tuple(version: str | None) -> tuple:
    """Best-effort numeric key for older/newer comparison.

    Splits on ``.`` and reads the leading digits of each component, so
    ``11.0.0`` -> ``(11, 0, 0)``. Non-numeric or malformed components read as 0
    rather than raising -- version comparison must never crash startup.
    """
    if not version:
        return ()
    parts = []
    for chunk in str(version).split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _mismatch_direction(shipped_version: str | None, installed_version: str | None) -> str:
    """Describe how the served index version relates to the installed library."""
    shipped, installed = _version_tuple(shipped_version), _version_tuple(installed_version)
    if shipped and installed:
        if shipped < installed:
            return "older than your installed library"
        if shipped > installed:
            return "newer than your installed library"
    return "a different version than your installed library"


def _try_refresh_once(library_key: str, api_prefix: str, lib_dir: Path) -> bool:
    """Auto-refresh a library at most once per process.

    Returns True only if a refresh actually ran and reported success -- in which
    case the file-discovery cache is cleared so files written by the refresh are
    visible to the subsequent lookup (the cache stores negative results too).
    """
    if __package__:
        try:
            from .file_utils import auto_refresh_on_load_enabled
        except (ImportError, ValueError) as _refresh_enabled_first:
            try:
                from file_utils import auto_refresh_on_load_enabled
            except (ImportError, ValueError) as _refresh_enabled_second:
                raise _refresh_enabled_second from _refresh_enabled_first
    else:
        from file_utils import auto_refresh_on_load_enabled
    if not auto_refresh_on_load_enabled():
        return False
    if library_key in _REFRESH_ATTEMPTED:
        return False
    _REFRESH_ATTEMPTED.add(library_key)
    if auto_refresh_missing_api_file(library_key, api_prefix, lib_dir):
        clear_file_discovery_cache()
        return True
    return False


def _load_library_api_index(
    index: "APIIndex",
    index_dir: Path,
    library_name: str,
    api_prefix: str,
    version_detector: callable,
    attr_name: str,
    version_attr: str,
) -> None:
    """Load a single library's API index with version fallback logic.

    Consolidates the repetitive pattern of:
    1. Detect installed version
    2. Try exact version match
    3. Fall back to latest version
    4. Auto-refresh if still missing
    5. Load JSON and store version

    Args:
        index: APIIndex instance to populate
        index_dir: Parent index directory
        library_name: Display name ('LibLCM', 'Flexicon', etc.)
        api_prefix: API file prefix ('liblcm_api', 'flexicon_api', etc.)
        version_detector: Callable that returns installed version
        attr_name: APIIndex attribute name ('liblcm', 'flexicon', etc.)
        version_attr: APIIndex version attribute name ('liblcm_version', etc.)
    """
    lib_dir = index_dir / "liblcm" if api_prefix == "liblcm_api" else index_dir / "python"
    installed_version = version_detector()
    library_key = _library_key_for_prefix(api_prefix)

    # 1. Exact match for the installed library version.
    api_path = None
    if installed_version:
        _log_info(f"Detected installed {library_name}: {installed_version}")
        api_path = find_versioned_api_file(lib_dir, api_prefix, installed_version)

    # 2. No exact match, but we know the installed version (it may be newer OR
    #    older than anything shipped). Try to regenerate an index that matches
    #    the installed library before serving a non-matching shipped one.
    #    Refresh is attempted at most once per process and needs the extraction
    #    source (pyflexicon / FieldWorks DLLs / flexlibs), so it may not succeed
    #    on every machine.
    if not api_path and installed_version and library_key not in _REFRESH_ATTEMPTED:
        _log_info(
            f"No {library_name} index matching installed v{installed_version}; "
            f"attempting refresh to regenerate it..."
        )
        if _try_refresh_once(library_key, api_prefix, lib_dir):
            api_path = find_versioned_api_file(lib_dir, api_prefix, installed_version)

    # 3. Still no exact match: serve the nearest (latest) shipped index and warn
    #    loudly that the documented API surface may not match the installed
    #    library -- in either direction (missing new APIs, or showing APIs the
    #    installed version lacks).
    if not api_path:
        api_path = find_latest_versioned_api_file(lib_dir, api_prefix)
        if api_path and installed_version:
            shipped_version = _extract_file_version(api_path)
            _log_warning(
                f"{library_name}: no index for installed v{installed_version}; "
                f"serving v{shipped_version or '?'}, which is "
                f"{_mismatch_direction(shipped_version, installed_version)}. "
                f"Documented APIs may not match -- some methods may be missing, or "
                f"shown but absent in your version. Regenerate a matching index with "
                f"'python -m flextoolsmcp.refresh'."
            )
            # The library IS installed but auto-refresh (step 2) could not
            # produce a matching index, so we are serving a ballpark shipped
            # index. Stash a notice so flextools_start can offer the user a
            # prefilled bug report (refresh is not yet 100% bulletproof).
            record_index_refresh_failure(
                library_name=library_name,
                library_key=library_key,
                installed_version=installed_version,
                served_version=shipped_version,
            )

    # 4. Nothing shipped at all: last-ditch refresh (skipped if step 2 already
    #    tried this library).
    if not api_path and library_key not in _REFRESH_ATTEMPTED:
        _log_info(f"No {library_name} API file found, attempting auto-refresh...")
        if _try_refresh_once(library_key, api_prefix, lib_dir):
            if installed_version:
                api_path = find_versioned_api_file(lib_dir, api_prefix, installed_version)
            if not api_path:
                api_path = find_latest_versioned_api_file(lib_dir, api_prefix)

    # 5. Load JSON and record the version actually served.
    if api_path:
        try:
            with open(api_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            # Curated deprecations are re-applied on load, so an index
            # generated before an entry was added (a local refresh, or the
            # per-user overlay copy a wheel seeds) still carries it.
            curated_deprecations.apply_to_api_index(loaded, attr_name)
            setattr(index, attr_name, loaded)
            if attr_name == "liblcm":
                index.liblcm_entities_epoch += 1
                try:
                    from flextoolsmcp.server.handlers.api import clear_inherited_members_cache
                except (ImportError, ValueError) as _dual_first_exc:
                    try:
                        from server.handlers.api import clear_inherited_members_cache
                    except (ImportError, ValueError) as _dual_second_exc:
                        raise _dual_second_exc from _dual_first_exc
                clear_inherited_members_cache()
            extracted_version = _extract_file_version(api_path)
            setattr(index, version_attr, extracted_version)
            if installed_version:
                _log_info(f"Loaded {library_name} {installed_version} from {api_path.name}")
            else:
                _log_info(f"Loaded {library_name} from {api_path.name}")
        except Exception as e:
            _log_error(f"Failed to load {library_name}: {e}")

def _load_json_with_fallback(index_dir: Path, versioned_prefix: str, unversioned_name: str) -> dict | None:
    """Load JSON file with versioned name fallback to unversioned name (DRY consolidation).

    Tries to load {versioned_prefix}_vX.Y.Z.json, falls back to {unversioned_name}.json.
    This pattern was duplicated for navigation_graph and casting_index (DRY violation).

    Args:
        index_dir: Parent index directory
        versioned_prefix: Prefix for versioned file search (e.g., 'navigation_graph_liblcm')
        unversioned_name: Unversioned fallback filename (e.g., 'navigation_graph.json')

    Returns:
        Loaded JSON dict or None if not found
    """
    # Try versioned first
    versioned_path = find_latest_versioned_api_file(index_dir, versioned_prefix)
    if versioned_path and versioned_path.exists():
        try:
            with open(versioned_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    # Fall back to unversioned
    unversioned_path = index_dir / unversioned_name
    if unversioned_path.exists():
        try:
            with open(unversioned_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    return None

@dataclass
class APIIndex:
    """Holds the loaded API documentation indexes."""
    liblcm: dict | None = None
    flexicon: dict | None = None
    flexlibs_stable: dict | None = None
    navigation_graph: dict | None = None
    casting_index: dict | None = None
    semantic_search: SemanticSearch | None = None
    flexicon_lcm_bridge: dict | None = None
    flexlibs_stable_lcm_bridge: dict | None = None
    reverse_mapping: dict | None = None

    # Track loaded API versions for session logging
    liblcm_version: str | None = None
    flexicon_version: str | None = None
    flexlibs_stable_version: str | None = None
    # Bumped on each LibLCM index load/reload (issue #150): invalidates the
    # inherited-members memo keyed on entities mappings.
    liblcm_entities_epoch: int = 0

    @classmethod
    def load(cls, index_dir: Path) -> "APIIndex":
        """Load API indexes at startup.

        Parallelizes library loading for 60% faster startup (~0.3s vs ~0.9s).
        - Flexicon, LibLCM, FlexLibs stable loaded concurrently
        - Navigation/casting/semantic search loaded on-demand
        """
        from concurrent.futures import ThreadPoolExecutor

        index = cls()

        # Parallelize three independent API loads (file I/O bound)
        # ThreadPoolExecutor reduces startup from ~0.9s to ~0.3s
        with ThreadPoolExecutor(max_workers=3) as executor:
            executor.submit(
                _load_library_api_index,
                index,
                index_dir,
                "Flexicon",
                "flexicon_api",
                get_installed_flexicon_version,
                "flexicon",
                "flexicon_version",
            )

            executor.submit(
                _load_library_api_index,
                index,
                index_dir,
                "LibLCM",
                "liblcm_api",
                get_installed_liblcm_version,
                "liblcm",
                "liblcm_version",
            )

            executor.submit(
                _load_library_api_index,
                index,
                index_dir,
                "FlexLibs stable",
                "flexlibs_api",
                get_installed_flexlibs_version,
                "flexlibs_stable",
                "flexlibs_stable_version",
            )
            # Context manager waits for all tasks to complete

        # Load navigation and casting at startup (small files, commonly needed)
        index.ensure_navigation_graph_loaded()
        index.ensure_casting_index_loaded()

        # Semantic search remains lazy-loaded (expensive, rarely used)
        return index

    def ensure_liblcm_loaded(self) -> None:
        """Lazy-load LibLCM if not already loaded. Called by tools that need it."""
        if self.liblcm is not None:
            return  # Already loaded

        _lib_start = _time_module.time()
        _load_library_api_index(
            self,
            get_index_dir(),
            "LibLCM",
            "liblcm_api",
            get_installed_liblcm_version,
            "liblcm",
            "liblcm_version",
        )
        _lib_done = _time_module.time()

    def ensure_flexlibs_stable_loaded(self) -> None:
        """Lazy-load FlexLibs stable if not already loaded. Called by tools that need it."""
        if self.flexlibs_stable is not None:
            return  # Already loaded

        _lib_start = _time_module.time()
        _load_library_api_index(
            self,
            get_index_dir(),
            "FlexLibs stable",
            "flexlibs_api",
            get_installed_flexlibs_version,
            "flexlibs_stable",
            "flexlibs_stable_version",
        )
        _lib_done = _time_module.time()

    def ensure_navigation_graph_loaded(self) -> None:
        """Lazy-load navigation graph if not already loaded."""
        if self.navigation_graph is not None:
            return  # Already loaded

        _nav_start = _time_module.time()
        self.navigation_graph = _load_json_with_fallback(
            get_index_dir(),
            "navigation_graph_liblcm",
            "navigation_graph.json"
        )
        _nav_done = _time_module.time()

    def ensure_casting_index_loaded(self) -> None:
        """Lazy-load casting index if not already loaded."""
        if self.casting_index is not None:
            return  # Already loaded

        _cast_start = _time_module.time()
        self.casting_index = _load_json_with_fallback(
            get_index_dir(),
            "casting_index_liblcm",
            "casting_index.json"
        )
        curated_deprecations.apply_to_casting_index(self.casting_index)
        _cast_done = _time_module.time()

    def ensure_semantic_search_loaded(self) -> None:
        """Lazy-load semantic search if not already loaded."""
        if self.semantic_search is not None:
            return  # Already loaded

        _search_start = _time_module.time()
        self.semantic_search = SemanticSearch.load(get_index_dir())
        _search_done = _time_module.time()

    def _load_lcm_bridge(self, library_label: str, prefix: str, version: str | None) -> dict | None:
        """Load an LCM bridge JSON file by library prefix, with version fallback."""
        bridge_dir = get_index_dir() / "python"

        bridge_path = None
        if version:
            bridge_path = find_versioned_api_file(bridge_dir, prefix, version)
        if not bridge_path:
            bridge_path = find_latest_versioned_api_file(bridge_dir, prefix)

        if not bridge_path:
            _log_warning(f"No {library_label} LCM bridge file found in {bridge_dir}")
            return None

        try:
            with open(bridge_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            curated_deprecations.apply_to_bridge(
                data, "flexlibs_stable" if prefix.startswith("flexlibs") else "flexicon"
            )
            _log_info(f"Loaded {library_label} LCM bridge from {bridge_path.name}")
            return data
        except Exception as e:
            _log_error(f"Failed to load {library_label} LCM bridge: {e}")
            return None

    def ensure_flexicon_bridge_loaded(self) -> None:
        """Lazy-load Flexicon LCM bridge if not already loaded."""
        if self.flexicon_lcm_bridge is not None:
            return
        self.flexicon_lcm_bridge = self._load_lcm_bridge(
            "Flexicon", "flexicon_lcm_bridge", self.flexicon_version
        )

    def ensure_flexlibs_stable_bridge_loaded(self) -> None:
        """Lazy-load FlexLibs stable LCM bridge if not already loaded."""
        if self.flexlibs_stable_lcm_bridge is not None:
            return
        self.flexlibs_stable_lcm_bridge = self._load_lcm_bridge(
            "FlexLibs stable", "flexlibs_lcm_bridge", self.flexlibs_stable_version
        )

    def ensure_reverse_mapping_loaded(self) -> None:
        """Lazy-load LibLCM reverse mapping (LCM -> wrapper coverage) if not already loaded."""
        if self.reverse_mapping is not None:
            return
        self.reverse_mapping = _load_json_with_fallback(
            get_index_dir(),
            "reverse_mapping_liblcm",
            "reverse_mapping.json"
        )

# The MCP server itself is constructed AFTER the list_tools()/call_tool()
# definitions below, via the inlined mcp 2.x adapters in this module
# (issue #369). Registration takes the plain functions -- they are NOT
# decorated. `server` is assigned there; main() uses it at run time.

# Global index (loaded on startup)
api_index: Optional[APIIndex] = None

def get_index_dir() -> Path:
    """Get the working index directory.

    Delegates to file_utils, which returns the in-tree index for source
    checkouts and a user-writable overlay (~/.flextoolsmcp/index, seeded from
    the bundled index) for installed wheels.
    """
    try:
        from .file_utils import get_index_dir as _impl
    except (ImportError, ValueError) as _index_dir_first_exc:
        try:
            from file_utils import get_index_dir as _impl
        except (ImportError, ValueError) as _index_dir_second_exc:
            raise _index_dir_second_exc from _index_dir_first_exc
    return _impl()

def get_installed_liblcm_version() -> Optional[str]:
    """Detect the version of LibLCM currently installed.

    Returns:
        Version string (e.g., '11.0.0') or None if not detected
    """
    return detect_installed_library_version(
        "LibLCM",
        assembly_name="SIL.LCModel"
    )

def get_installed_flexicon_version() -> Optional[str]:
    """Detect the version of Flexicon currently installed.

    Returns:
        Version string (e.g., '2.1.0') or None if not detected
    """
    return detect_installed_library_version(
        "Flexicon",
        import_path="flexicon",
        package_name="pyflexicon"
    )

def get_installed_flexlibs_version() -> Optional[str]:
    """Detect the version of stable FlexLibs currently installed.

    Returns:
        Version string (e.g., '1.2.8') or None if not detected
    """
    return detect_installed_library_version(
        "FlexLibs stable",
        import_path="flexlibs",
        package_name="flexlibs"
    )

# find_latest_versioned_api_file and find_versioned_api_file are now imported from .server.versioning
# (See imports at top of file)

def auto_refresh_missing_api_file(library_name: str, prefix: str, index_dir: Path) -> bool:
    """Auto-refresh a missing API file by running the analyzer.

    Args:
        library_name: Name of library ('flexlibs', 'flexicon', 'liblcm')
        prefix: File prefix for versioned files
        index_dir: Parent directory

    Returns:
        True if refresh was attempted/successful, False otherwise
    """
    try:
        # Import refresh functions
        import sys

        refresh_script = Path(__file__).parent / "refresh.py"
        if not refresh_script.exists():
            _log_error(f"Refresh script not found: {refresh_script}")
            return False

        import subprocess
        # Run from the package directory so refresh.py's absolute-path script
        # invocations resolve in both source and installed (wheel) layouts.
        project_root = Path(__file__).parent

        if library_name not in ('flexlibs', 'flexicon', 'liblcm'):
            return False

        # refresh.py always scans every available API (the scans are
        # cross-linked, so a per-library refresh would leave the others'
        # cross-references stale). library_name is advisory here -- it only
        # names which missing file triggered the self-heal for the log line.
        cmd = [sys.executable, str(refresh_script)]

        _log_info(
            f"Auto-refreshing API indexes (triggered by missing {library_name})..."
        )
        # Explicit codec on both ends (CP5 pattern audit, sweep 4).
        result = subprocess.run(
            cmd,
            cwd=project_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            timeout=300
        )

        if result.returncode == 0:
            _log_info(
                f"Successfully refreshed all available API indexes "
                f"(triggered by missing {library_name})"
            )
            return True
        else:
            _log_warning(
                f"Failed to refresh API indexes (triggered by missing "
                f"{library_name}): {result.stderr[:500]}"
            )
            return False

    except Exception as e:
        _log_warning(f"Could not auto-refresh {library_name}: {e}")
        return False

# Phase 2 (#369, ruling R2): the batch-1 structured-output tools. ONLY
# these tools advertise outputSchema and return structuredContent. The
# gate is this explicit set AND output_model presence -- never
# output_model presence alone -- so a future tool that gains a model does
# not silently start advertising (a spec-compliant client hard-fails any
# response whose structuredContent is missing or off-schema).
STRUCTURED_OUTPUT_TOOLS = frozenset({
    "flextools_run_module",
    "flextools_search_by_capability",
    "flextools_get_object_api",
})


def derive_structured_content(name: str, content: Any) -> Optional[Dict[str, Any]]:
    """Derive the structuredContent dict for a batch-1 tool result.

    Parses the FINAL text payload (the content list ``call_tool`` returns,
    i.e. after the ``_session_note`` rewrite) -- never ``model_dump()`` of
    an envelope (the Success models are ``extra="ignore"``, so a dump
    would drop the real payload keys). The text content itself is never
    modified here; it stays byte-identical.

    Returns None (attach nothing) for non-batch-1 tools, non-JSON or
    non-dict payloads, and error payloads (``status == "error"`` or an
    ``error_code`` key): the advertised Success schemas describe success
    payloads only, and an error payload validated against one is the
    Phase-2 trap ruling R2 calls out. The call adapter turns a None for a
    batch-1 tool into ``is_error=True`` (issue #498): clients skip the
    output-schema check on error results, whereas a non-error result
    without structuredContent is discarded, body and all.

    Cycle-2 QC P0 (#369): the derived dict is validated against the tool's
    advertised outputSchema (the output_model's ``model_json_schema``, the
    same schema ``list_tools`` advertises) before it is attached, using
    the same validator construction a spec-compliant client uses
    (``ClientSession.validate_tool_result``). A payload that fails attaches
    NOTHING, and the mismatch is logged at WARNING: it is a model/handler
    drift bug, not a normal path.

    Fully exception-safe: derivation must never fail a tool call, so any
    surprise (malformed content objects, schema/validator errors) returns
    None instead of propagating.
    """
    try:
        if name not in STRUCTURED_OUTPUT_TOOLS or not content:
            return None
        text = getattr(content[0], "text", None)
        if not isinstance(text, str):
            return None
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            return None
        if not isinstance(parsed, dict):
            return None
        if parsed.get("status") == "error" or "error_code" in parsed:
            return None
        tool_def = TOOL_DEFINITIONS.get(name)
        if tool_def is None or tool_def.output_model is None:
            return None
        schema = tool_def.output_model.model_json_schema(by_alias=True)
        try:
            from jsonschema.validators import validator_for
            from referencing import Registry

            validator_cls = validator_for(schema)
            validator_cls.check_schema(schema)
            validator = validator_cls(schema, registry=Registry())
            mismatch = next(validator.iter_errors(parsed), None)
            if mismatch is not None:
                operations_logger = get_operations_logger()
                if operations_logger:
                    operations_logger.warning(
                        f"[OFF-SCHEMA] {name}: success payload does not match "
                        f"the advertised outputSchema at "
                        f"{list(mismatch.absolute_path)}: {mismatch.message[:300]}"
                    )
                return None
        except Exception as exc:
            # The adapter flags this result is_error, so never do it silently.
            operations_logger = get_operations_logger()
            if operations_logger:
                operations_logger.warning(
                    f"[SCHEMA-CHECK FAILED] {name}: {type(exc).__name__}: {exc}"
                )
            return None
        return parsed
    except Exception:
        return None


# Registered on the MCP server via the inlined adapters below (issue #369)
# -- NOT decorated.
async def list_tools() -> list[Tool]:
    """List all MCP tools, generated from Pydantic models in tool_definitions.py.

    Each tool is auto-generated from its corresponding Pydantic input model,
    which provides automatic validation and type coercion.
    Schemas are cached to avoid regeneration on each list_tools() call.
    """
    tools: list[Tool] = []
    for tool_def in TOOL_DEFINITIONS.values():
        schema = tool_def.get_schema()  # Uses cached schema if available
        kwargs: Dict[str, Any] = {
            "name": tool_def.name,
            "description": tool_def.description,
            "annotations": tool_def.annotations,
            "inputSchema": schema,
        }
        # Phase 2 (#369, ruling R2): advertise outputSchema ONLY for the
        # batch-1 set (STRUCTURED_OUTPUT_TOOLS) that also carries an
        # output_model, and only together with returning structuredContent
        # (see derive_structured_content + the call adapter below) --
        # per MCP spec, a tool that advertises outputSchema MUST return
        # matching structuredContent, and spec-compliant clients validate
        # it (mcp 2.x's client hard-fails on mismatch). Handler dicts for
        # these tools validate against the *Success models via real-payload
        # fixtures (see flextoolsmcp.tool_output_validation).
        if (
            tool_def.name in STRUCTURED_OUTPUT_TOOLS
            and tool_def.output_model is not None
        ):
            kwargs["outputSchema"] = tool_def.output_model.model_json_schema(
                by_alias=True
            )
        tools.append(Tool(**kwargs))

    return tools

# Tools that may run before flextools_start() -- they touch neither the session
# state nor the LCM cache. flextools_start initializes the session; list_projects
# is a read-only directory scan the user typically runs first to pick a project.
_SESSION_INDEPENDENT_TOOLS = frozenset({
    "flextools_start",
    "flextools_list_projects",
    # Issue #56: flextools_health is a pure-read diagnostic composed from
    # existing detectors -- it must be callable even when the session isn't
    # initialized yet (that's precisely the "user is stuck, nothing else
    # works" case it exists to help with).
    "flextools_health",
})


# Registered on the MCP server via the inlined adapters below (issue #369)
# -- NOT decorated.
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    """Handle tool calls."""
    # Issue #167 (parser-check CP6): wall-clock timer for the parse-path
    # telemetry hook near the end of this function. Started unconditionally
    # (cheap) rather than gated on `name` so the hook always has a real
    # duration to report instead of guessing one.
    _call_start_time = _time_module.time()
    operations_logger = get_operations_logger()
    # Log tool invocation (with safety check for early init).
    # [TOOL CALL] and [TOOL ARGS] are both INFO so they survive the default
    # log-level cutoff and reach operations.log across sessions (issue #19).
    # Args truncated to 500 chars to keep the record bounded.
    if operations_logger:
        operations_logger.info(f"[TOOL CALL] {name}")
        operations_logger.info(f"[TOOL ARGS] {name}: {json.dumps(arguments, default=str)[:500]}")

    # api_index is pre-loaded in main() at startup, no lazy loading needed
    # Session initialization gate. Exempt tools that need neither the session
    # nor the LCM cache: flextools_start (the initializer itself) and
    # flextools_list_projects (a read-only directory scan -- see
    # handle_list_projects). Listing projects BEFORE start() is the natural
    # first step when the user hasn't named a project yet, so forcing a session
    # (and API discovery) ahead of it is backwards. The discovery gate that
    # matters -- api_discovery_required in run_module -- is unaffected.
    #
    # Issue #53 (cold-start tolerance): a cold-start-safe tool (see
    # tool_definitions.COLD_START_SAFE_TOOLS) never touches a project, so a missing
    # session is pure ceremony -- auto-initialize read-only instead of
    # rejecting. flextools_run_module is a special case: it genuinely needs a
    # project, but if the caller already named one in this very call there's
    # no reason to bounce -- initialize the session from it (read-only unless
    # write_enabled was explicitly passed) and let the normal run proceed. If
    # run_module is cold AND has no project_name, it still gets auto-initialized
    # (read-only, no project) so its OWN project_name_required rejection can
    # attach available_projects (see handlers/execution.py) instead of dying
    # here with the old generic message.
    #
    # This must NEVER auto-select a project, and must NEVER set
    # write_enabled=True unless the caller passed it explicitly in THIS call.
    _pending_session_note: Optional[str] = None
    if name not in _SESSION_INDEPENDENT_TOOLS and not session_state.initialized:
        # Cycle-2 QC P1 (#369): eligibility comes from the explicit
        # COLD_START_SAFE_TOOLS set, NOT from the tool's annotations.
        # Annotations are client-facing UX hints, not this server's
        # security/policy boundary -- Phase 5's honest reclassification of
        # flextools_parse_sandbox (readOnlyHint=False) must not change its
        # cold-start behaviour.
        is_read_only_safe = name in COLD_START_SAFE_TOOLS
        is_run_module = (name == "flextools_run_module")

        if is_read_only_safe or is_run_module:
            cold_project_name = arguments.get("project_name") if is_run_module else None
            # Issue #311: never seed the session with a non-name such as
            # "``" -- normalize the same way the handlers do.
            if cold_project_name:
                try:
                    from .server.project_discovery import normalize_project_name
                except (ImportError, ValueError) as _normalize_first:
                    try:
                        from server.project_discovery import normalize_project_name
                    except (ImportError, ValueError) as _normalize_second:
                        raise _normalize_second from _normalize_first
                cold_project_name = normalize_project_name(cold_project_name)
            # Only ever honor write_enabled if the CALLER explicitly passed it
            # on this cold run_module call -- never default to True.
            cold_write_enabled = bool(arguments.get("write_enabled")) if (
                is_run_module and arguments.get("write_enabled") is not None
            ) else False

            session_state.configure(
                api_mode="flexicon",
                write_enabled=cold_write_enabled,
                project_name=cold_project_name or "",
            )
            auto_init_count = session_state.record_auto_init()
            if operations_logger:
                operations_logger.info(
                    f"[AUTO-INIT] {name}: cold session auto-initialized "
                    f"(project={cold_project_name or '(none)'}, "
                    f"write_enabled={cold_write_enabled}, count={auto_init_count})"
                )
            if is_read_only_safe:
                _pending_session_note = (
                    "Session auto-initialized (flexicon, read-only). Call "
                    "flextools_start to set a project or change api_mode."
                )
            # Fall through to normal dispatch below -- do NOT return here.
        else:
            # Diagnostic context for #10 (Session-not-initialized between consecutive
            # run_module calls). Static analysis found no code path that resets
            # `initialized` to False, so we log identity info every time this gate
            # fires to catch the live cause next time it happens.
            diag = {
                "session_state_id": id(session_state),
                "session_id": getattr(session_state, "session_id", None),
                "project_name": getattr(session_state, "project_name", None),
                "api_mode": getattr(session_state, "api_mode", None),
                "write_enabled": getattr(session_state, "write_enabled", None),
            }
            err_msg = "Session not initialized. Call flextools_start() first."
            if operations_logger:
                operations_logger.warning(f"[BLOCKED] {name}: {err_msg}")
                operations_logger.warning(f"[BLOCKED-DIAG] {name}: {json.dumps(diag, default=str)}")
            return error_response(
                "session_not_initialized",
                "You must call flextools_start() first to initialize the session and set the API mode.",
                hint=(
                    "Call flextools_start(task='your task description') to begin. "
                    "This will discover relevant APIs and configure the session."
                ),
                tool=name,
                _diagnostic=diag,  # See #10 -- helps trace stale-ref / restart cases
                available_task_examples=[
                    "Add gloss to sense definitions",
                    "Delete senses with test in gloss",
                    "Count entries by part of speech",
                    "Create new lexical entries",
                ],
            )

    # Look up handler and input model from dispatch router
    route = get_tool_handler(name)
    if route is None:
        if operations_logger:
            operations_logger.error(f"[ERROR] Unknown tool: {name}")
        return error_response(
            "unknown_tool",
            f"Unknown tool: {name}",
            tool=name,
        )

    handler, input_model = route

    # Validate and parse arguments using Pydantic model
    try:
        validated_args = input_model(**arguments)
    except Exception as e:
        if operations_logger:
            operations_logger.error(f"[VALIDATION ERROR] {name}: {str(e)}")
        return error_response(
            "invalid_input",
            str(e),
            tool=name,
            received_arguments=arguments,
        )

    # Dispatch to handler with validated input (convert to dict for backward compatibility)
    if operations_logger:
        operations_logger.debug(f"[DISPATCHING] {name}")
    dumped = validated_args.model_dump()
    if name == "flextools_start":
        # Let handle_start distinguish user-provided fields from defaults so it
        # can inherit prior session state (e.g. write_enabled) on re-init.
        # Pydantic v2's `model_fields_set` is exactly this set, no re-dump needed.
        dumped["_user_provided_keys"] = validated_args.model_fields_set
    # Issue #369 Phase 3: bracket dispatch with the progress reporter's
    # ContextVar. The on_call_tool adapter installs the request's reporter
    # (bound to the session when a progressToken was supplied) before
    # delegating here; re-setting the current value and resetting in
    # `finally` keeps the reporter scoped to this dispatch even for direct
    # callers, so it can never leak into a later call's context.
    _progress_token = set_progress_reporter(get_progress_reporter())
    try:
        result = await handler(dumped)
    except Exception as exc:
        tb = traceback.format_exc()
        if operations_logger:
            operations_logger.error(
                f"[HANDLER EXCEPTION] {name}: {type(exc).__name__}: {exc}\n{tb}"
            )
        return error_response(
            "internal_error",
            f"Unhandled error in tool {name}: {exc}",
            error_type=type(exc).__name__,
            traceback=tb,
            tool=name,
        )
    finally:
        reset_progress_reporter(_progress_token)

    # Issue #53: attach the cold-start auto-init note to the response body
    # (rather than returning it as a separate signal) so it survives whatever
    # transport/serialization the client applies to the tool result.
    if _pending_session_note and result:
        try:
            _parsed = json.loads(result[0].text)
            if isinstance(_parsed, dict):
                _parsed["_session_note"] = _pending_session_note
                result = [TextContent(type="text", text=json.dumps(_parsed, indent=2, ensure_ascii=False))]
        except (ValueError, TypeError):
            pass  # Non-JSON response body (shouldn't happen) -- leave untouched.

    if operations_logger:
        result_text = result[0].text if result else ""
        # Log the OUTCOME at a level that survives the default cutoff, so every
        # tool leaves a visible trace -- and failures especially are never
        # silent. A handler signals a tool-level failure by returning a JSON
        # payload with a top-level "error" key (e.g. template_not_found); those
        # go to WARNING, successes to INFO. The verbose body stays at DEBUG.
        err_code = None
        if result_text:
            try:
                parsed = json.loads(result_text)
                if isinstance(parsed, dict):
                    err_code = parsed.get("error_code")
                    if not err_code:
                        nested = parsed.get("error")
                        if isinstance(nested, dict):
                            err_code = nested.get("code")
                        else:
                            err_code = nested
            except (ValueError, TypeError):
                err_code = None
        if err_code:
            operations_logger.warning(f"[TOOL ERROR] {name}: {err_code}")
        else:
            operations_logger.info(f"[TOOL OK] {name}")
        # Full result body for reproducibility (first 1000 chars), DEBUG only.
        result_preview = result_text[:1000] if result_text else "(empty)"
        operations_logger.debug(f"[OUT] {name}: {result_preview}")

    # Issue #167 (parser-check CP6): operation logging for the parse path.
    # A no-op for every non-parse tool name (checked inside log_parse_op);
    # wrapped in its own try/except so a bug in telemetry can never surface
    # as a tool-call failure.
    try:
        try:
            from .server.handlers.parse_telemetry import log_parse_op
        except (ImportError, ValueError) as _parse_telemetry_first:
            try:
                from server.handlers.parse_telemetry import log_parse_op
            except (ImportError, ValueError) as _parse_telemetry_second:
                raise _parse_telemetry_second from _parse_telemetry_first
        log_parse_op(name, arguments, result, _time_module.time() - _call_start_time)
    except Exception:
        pass

    return result


# ============================================================
# MCP 2.x server wiring (issue #369 -- inlined from the retired
# compat shim, whose 2.x branch this is verbatim in substance)
# ============================================================
# list_tools() and call_tool(name, arguments) above keep their signatures;
# the adapters below bridge them to the low-level Server's constructor-
# injected on_list_tools=/on_call_tool= handlers. dispatch.py and
# handlers/*.py keep returning bare list[TextContent]; the call adapter
# wraps them in CallToolResult at this single seam.
#
# Deliberately preserved: input pre-validation. A raw 2.x on_call_tool
# handler does not validate arguments against the tool's inputSchema
# (2.3.0's get_tool_input_schema= is HTTP-transport-only; the stdio runner
# never validates per-tool inputSchema). The adapter closes that gap with
# jsonschema (a hard mcp 2.x dependency) because the divergence is
# behavioral, not cosmetic: the cold-session gate in call_tool() above
# configures session state *before* its own Pydantic re-validation, so
# without pre-validation a rejected first call would initialize the
# session. Pre-validation therefore runs BEFORE call_tool_fn is invoked.


def resolve_server_version() -> str:
    """Best-effort flextools-mcp version string for ``serverInfo.version``.

    Prefers installed package metadata, falls back to a ``VERSION`` file found
    by walking up from this module (covers source checkouts), then to the dev
    placeholder. Mirrors the logic in ``server/kernel.py``'s session header.
    Passed explicitly at Server construction because mcp 2.x defaults
    ``version`` to ``""``.
    """
    try:
        from importlib.metadata import version as _pkg_version

        return _pkg_version("flextools-mcp")
    except Exception:
        pass
    try:
        here = Path(__file__).resolve()
        for parent in here.parents:
            version_file = parent / "VERSION"
            if version_file.exists():
                text = version_file.read_text(encoding="utf-8").strip()
                if text:
                    return text
                break
    except Exception:
        pass
    return "0.0.0.dev0"


def annotation_is_read_only(annotations: Any) -> bool:
    """True when a tool annotations object marks the tool read-only-safe.

    mcp 2.x spells the field ``read_only_hint`` (construction accepts the
    camelCase alias, but attribute reads expose only the snake_case name).
    A dict-shaped fallback covers dict annotations.
    """
    if annotations is None:
        return False
    if isinstance(annotations, dict):
        return bool(annotations.get("read_only_hint", False))
    return bool(getattr(annotations, "read_only_hint", False))


def make_list_tools_handler(
    list_tools_fn: Callable[[], Awaitable[list]],
) -> Callable[[Any, Any], Awaitable[Any]]:
    """Adapt ``async () -> list[Tool]`` to mcp 2.x's ``on_list_tools`` handler.

    Factored to module level so tests can drive it directly with a stub
    ``params`` object.
    """
    from mcp.types import ListToolsResult

    async def _on_list_tools(ctx: Any, params: Any) -> Any:
        return ListToolsResult(tools=await list_tools_fn())

    return _on_list_tools


def _tool_input_schema(tool: Any) -> Any:
    """A Tool's input schema (mcp 2.x field spelling: ``input_schema``)."""
    try:
        return getattr(tool, "input_schema", None) or None
    except Exception:
        return None


def make_schema_provider(
    list_tools_fn: Callable[[], Awaitable[list]],
) -> Callable[[], Awaitable[dict]]:
    """Build the ``{tool_name: inputSchema}`` provider for pre-validation.

    Factored out so tests can wire the real tool list to the real adapter
    and prove rejected calls never reach the dispatcher. Tools without a
    readable schema are skipped (fail-open per tool).
    """

    async def _provider() -> dict:
        schemas: dict = {}
        for tool in await list_tools_fn():
            schema = _tool_input_schema(tool)
            if schema:
                schemas[tool.name] = schema
        return schemas

    return _provider


def make_call_tool_handler(
    call_tool_fn: Callable[[str, dict], Awaitable[list]],
    schema_provider: Optional[Callable[[], Awaitable[dict]]] = None,
) -> Callable[[Any, Any], Awaitable[Any]]:
    """Adapt ``async (name, arguments) -> list[TextContent]`` to ``on_call_tool``.

    Wraps the bare content list in ``CallToolResult`` and maps a raising
    handler to an ``isError`` result.

    When ``schema_provider`` is given (``async () -> {tool_name: inputSchema}``,
    wired below from the same tool list), arguments are pre-validated with
    ``jsonschema`` before delegating -- without this a rejected first call
    would initialize the cold session. A validation failure returns the
    ``isError`` shape ``Input validation error: ...``. Unknown tools (no
    schema), a failing provider, or a missing ``jsonschema`` all fail open
    to plain delegation.

    Backstop (#498 follow-up): the finished result is serialized the way the
    SDK does it before it is returned. If that fails (over-deep structured
    content, text with a lone surrogate), the text goes out alone with
    ``is_error=True`` -- clients keep the body of an error result -- and the
    failure is logged. Text bytes never change, except that text which cannot
    be UTF-8 encoded gets its lone surrogates replaced.
    """
    from mcp.types import CallToolResult, TextContent

    def _wire_safe(name: str, result: Any, content: Any) -> Any:
        try:
            dumped = result.model_dump(by_alias=True, mode="json", exclude_none=True)
            json.dumps(dumped, ensure_ascii=False).encode("utf-8")
            return result
        except Exception as exc:
            operations_logger = get_operations_logger()
            if operations_logger:
                operations_logger.warning(
                    f"[UNSERIALIZABLE] {name}: result cannot be serialized "
                    f"({type(exc).__name__}: {str(exc)[:200]}); sending text only, is_error=True"
                )
        items = []
        for item in content:
            text = getattr(item, "text", None)
            if isinstance(text, str):
                try:
                    text.encode("utf-8")
                except UnicodeEncodeError:
                    item = item.model_copy(update={
                        "text": text.encode("utf-8", "replace").decode("utf-8")
                    })
            items.append(item)
        return CallToolResult(content=items, is_error=True)

    try:
        from jsonschema import ValidationError as _ValidationError
        from jsonschema import validate as _validate_jsonschema
    except Exception:  # jsonschema absent -- pre-validation skipped (fail-open)
        _ValidationError = None  # type: ignore[assignment]
        _validate_jsonschema = None  # type: ignore[assignment]

    _schema_cache: Optional[dict] = None

    async def _schemas() -> dict:
        nonlocal _schema_cache
        if _schema_cache is None and schema_provider is not None:
            try:
                _schema_cache = await schema_provider()
            except Exception:
                _schema_cache = {}
        return _schema_cache or {}

    async def _on_call_tool(ctx: Any, params: Any) -> Any:
        name = params.name
        arguments = params.arguments or {}
        if _validate_jsonschema is not None and schema_provider is not None:
            schema = (await _schemas()).get(name)
            if schema:
                try:
                    _validate_jsonschema(instance=arguments, schema=schema)
                except _ValidationError as exc:
                    return CallToolResult(
                        content=[
                            TextContent(
                                type="text",
                                text=f"Input validation error: {exc.message}",
                            )
                        ],
                        is_error=True,
                    )
        # Issue #369 Phase 3: install this request's ProgressReporter for
        # the duration of the call. Built from ctx + params meta: bound to
        # ctx.session.report_progress when a progressToken was supplied,
        # the no-op reporter otherwise (no token => byte-identical
        # behavior for every handler and direct-call test).
        _reporter_token = set_progress_reporter(
            build_progress_reporter(ctx, params)
        )
        try:
            content = await call_tool_fn(name, arguments)
        except Exception as exc:
            return CallToolResult(
                content=[TextContent(type="text", text=f"Error: {exc}")],
                is_error=True,
            )
        finally:
            reset_progress_reporter(_reporter_token)
        # Phase 2 (#369, ruling R2): attach structuredContent for batch-1
        # tools, derived by parsing the final text payload (post
        # _session_note rewrite inside call_tool). The content list is
        # passed through untouched -- text bytes are byte-identical to the
        # pre-Phase-2 wire shape. Error payloads attach nothing.
        # Issue #498: a batch-1 tool advertises outputSchema, so a result
        # without structuredContent MUST be flagged is_error -- otherwise
        # clients replace the whole body with "has an output schema but did
        # not return structured content", hiding the real error. The same
        # flag is the safety net for an off-schema success payload.
        structured = derive_structured_content(name, content)
        if structured is not None:
            return _wire_safe(name, CallToolResult(
                content=list(content), structuredContent=structured
            ), content)
        return _wire_safe(name, CallToolResult(
            content=list(content), is_error=name in STRUCTURED_OUTPUT_TOOLS
        ), content)

    return _on_call_tool


# Initialize the MCP server (issue #369: mcp 2.x-only, low-level Server
# with constructor-injected on_list_tools=/on_call_tool= adapters above).
# Must follow the definitions above; version= is passed explicitly for
# serverInfo parity (2.x defaults it to ""). instructions= carries the
# unified-recipes server instructions (FR-027).
_server_init_begin = _time_module.time()
server = Server(
    "flextools-mcp",
    version=resolve_server_version(),
    instructions=SERVER_INSTRUCTIONS,
    on_list_tools=make_list_tools_handler(list_tools),
    on_call_tool=make_call_tool_handler(call_tool, make_schema_provider(list_tools)),
)
_server_init_done = _time_module.time()

async def main():
    """Run the MCP server."""
    global api_index

    _main_start = _time_module.time()
    _module_init_elapsed = _main_start - _startup_begin

    # Issue #141: load repo-root .env on server startup (refresh.py already
    # did this for CLI refresh, but MCP entry points did not) and warn on
    # obsolete keys such as FLEXLIBS2_PATH that look active but are ignored.
    try:
        try:
            from .env_config import emit_obsolete_env_warnings, load_project_env
        except (ImportError, ValueError) as _env_cfg_first_exc:
            try:
                from env_config import emit_obsolete_env_warnings, load_project_env
            except (ImportError, ValueError) as _env_cfg_second_exc:
                raise _env_cfg_second_exc from _env_cfg_first_exc
        try:
            from .file_utils import get_project_root
        except (ImportError, ValueError) as _proj_root_first_exc:
            try:
                from file_utils import get_project_root
            except (ImportError, ValueError) as _proj_root_second_exc:
                raise _proj_root_second_exc from _proj_root_first_exc
        _env_file = load_project_env(get_project_root())
        if _env_file is not None:
            _log_info(f"Loaded configuration from {_env_file}")
        emit_obsolete_env_warnings(print_fn=_log_warning)
    except Exception as _env_exc:  # noqa: BLE001 -- env load must never block startup
        _log_warning(f"Project .env load skipped: {_env_exc}")

    # Pre-load indexes
    _log_info("Loading API indexes...")
    _api_load_start = _time_module.time()
    api_index = APIIndex.load(get_index_dir())
    _api_load_done = _time_module.time()
    _api_load_elapsed = _api_load_done - _api_load_start
    _log_info(f"API indexes loaded in {_api_load_elapsed:.2f}s")

    # Share api_index with kernel module (used by handlers)
    try:
        from .server.kernel import set_api_index, init_operations_logger
    except (ImportError, ValueError) as _kernel_wire_first_exc:
        try:
            from server.kernel import set_api_index, init_operations_logger
        except (ImportError, ValueError) as _kernel_wire_second_exc:
            raise _kernel_wire_second_exc from _kernel_wire_first_exc
    set_api_index(api_index)
    init_operations_logger()

    # Issue #57 (C): detect stale .fwdata.lock files at startup (log-only, no deletion).
    try:
        from .server.project_discovery import sweep_stale_locks
    except (ImportError, ValueError) as _sweep_first_exc:
        try:
            from server.project_discovery import sweep_stale_locks
        except (ImportError, ValueError) as _sweep_second_exc:
            raise _sweep_second_exc from _sweep_first_exc
    sweep_stale_locks()
    # Issue #145: no longer stored on api_index -- flextools_health now calls
    # sweep_stale_locks() itself on every invocation so it always reflects
    # current state (a lock present/absent at startup can change well before
    # the next health check). Issue #321: the sweep logs each finding itself
    # at the right level (INFO once per project per process for stale /
    # acquirable locks; WARNING only for the active session project held by
    # another live process), so the old re-log loop here -- which re-emitted
    # EVERY finding as a WARNING into operations.log -- is intentionally
    # gone. At startup no session project is set yet, so nothing warns here.

    # Issue #218: prune the backup store once at startup (size/age caps),
    # beside the stale-lock sweep. Best-effort; never blocks startup.
    try:
        try:
            from .server.backup import prune_backup_store
        except (ImportError, ValueError) as _prune_first_exc:
            try:
                from server.backup import prune_backup_store
            except (ImportError, ValueError) as _prune_second_exc:
                raise _prune_second_exc from _prune_first_exc
        _startup_prune = prune_backup_store()
        for _removed in _startup_prune.get("removed", []):
            _log_info(f"Backup store startup prune removed {_removed}")
    except Exception as _prune_exc:  # noqa: BLE001 -- a sweep never blocks startup
        _log_warning(f"Backup store startup prune failed: {_prune_exc}")

    # Parser-check CP4 (FR-028, R-11): a filing run the previous server
    # process left saying `filing` belongs to a job nothing is executing; its
    # in-memory claim died with that process. Mark its record `crashed` (log
    # only; nothing touches a project) so a reader of the record sees how far
    # it got and how to recover, and a new filing request is not refused.
    try:
        try:
            from .server.filing.claims import sweep_orphaned_filing_runs
        except (ImportError, ValueError) as _filing_sweep_first_exc:
            try:
                from server.filing.claims import sweep_orphaned_filing_runs
            except (ImportError, ValueError) as _filing_sweep_second_exc:
                raise _filing_sweep_second_exc from _filing_sweep_first_exc
        for _run_id in sweep_orphaned_filing_runs():
            _log_warning(
                f"Filing run {_run_id} was left mid-run by a previous server "
                f"process; its record is now marked crashed. Words it filed "
                f"stay filed -- see flextools_parse_log(run_id='{_run_id}')."
            )
    except Exception as _sweep_exc:  # noqa: BLE001 -- a sweep never blocks startup
        _log_warning(f"Filing-run startup sweep failed: {_sweep_exc}")

    _log_start = _time_module.time()
    if api_index.liblcm:
        version = api_index.liblcm_version or "unknown"
        entities = len(api_index.liblcm.get('entities', {}))
        _log_info(f"LibLCM v{version}: {entities} entities")
    else:
        _log_warning( "LibLCM index not found")

    if api_index.flexicon:
        version = api_index.flexicon_version or "unknown"
        entities = len(api_index.flexicon.get('entities', {}))
        _log_info( f"Flexicon v{version}: {entities} entities")
    else:
        _log_warning( "Flexicon index not found")

    if api_index.casting_index:
        props = len(api_index.casting_index.get("properties", {}))
        colls = len(api_index.casting_index.get("polymorphic_collections", {}))
        _log_info( f"Casting index: {props} properties, {colls} polymorphic collections")
    else:
        _log_warning( "Casting index not found")

    if api_index.flexlibs_stable:
        version = api_index.flexlibs_stable_version or "unknown"
        entities = len(api_index.flexlibs_stable.get('entities', {}))
        _log_info( f"FlexLibs Stable v{version}: {entities} entities")
    else:
        _log_warning( "FlexLibs Stable index not found")
    _log_done = _time_module.time()

    # Print version and entity summary to console so user knows what APIs are loaded
    _versions_start = _time_module.time()
    versions = []
    if api_index.liblcm and api_index.liblcm_version:
        entities = len(api_index.liblcm.get('entities', {}))
        versions.append(f"LibLCM {api_index.liblcm_version} ({entities} entities)")
    if api_index.flexicon and api_index.flexicon_version:
        entities = len(api_index.flexicon.get('entities', {}))
        versions.append(f"Flexicon {api_index.flexicon_version} ({entities} entities)")
    if api_index.flexlibs_stable and api_index.flexlibs_stable_version:
        entities = len(api_index.flexlibs_stable.get('entities', {}))
        versions.append(f"FlexLibs {api_index.flexlibs_stable_version} ({entities} entities)")
    _versions_done = _time_module.time()

    if versions:
        # Note: Can't use stdout during init (breaks MCP protocol parser)
        # So we use stderr, which shows as [warning] but displays the data
        print(f"Loaded APIs: {', '.join(versions)}", file=sys.stderr, flush=True)

    _log_info( "Starting MCP server...")

    _stdio_server_begin = _time_module.time()
    async with stdio_server() as (read_stream, write_stream):
        _stdio_server_done = _time_module.time()

        _server_run_begin = _time_module.time()
        try:
            await server.run(read_stream, write_stream, server.create_initialization_options())
        except Exception as e:
            print(f"[ERROR] server.run() raised exception: {e}", file=sys.stderr, flush=True)
            raise
        finally:
            _server_run_done = _time_module.time()

            # Reap the parse worker, if one was ever started (parser-check
            # CP2b). THIS IS NOT TIDINESS: a parse worker is long-lived by
            # design -- it holds a loaded grammar so a second word does not
            # pay for the load again -- and while it lives it holds the
            # project's `.fwdata` lock. Left behind, it keeps that lock
            # until its own 600-second idle timeout, and a worker wedged
            # inside a grammar load never times out at all. That is issue
            # #57's failure mode with a much longer window than the
            # one-shot children that preceded it.
            #
            # Imported here rather than at module scope so a server that
            # never parsed does not pull the parse package in just to shut
            # down, and suppressed because a failure to reap must not turn
            # a clean exit into a crash -- the kill path inside `aclose`
            # is itself the last resort.
            with contextlib.suppress(Exception):
                try:
                    from .server.handlers.parse import aclose_runner
                except (ImportError, ValueError) as _aclose_first_exc:
                    try:
                        from server.handlers.parse import aclose_runner
                    except (ImportError, ValueError) as _aclose_second_exc:
                        raise _aclose_second_exc from _aclose_first_exc
                await aclose_runner()

def run() -> None:
    """Synchronous entry point for the ``flextoolsmcp`` console script.

    Console scripts (and ``python -m flextoolsmcp``) cannot target an async
    function directly, so this wraps ``main()`` in an event loop. This is the
    target referenced by ``[project.scripts]`` in pyproject.toml.
    """
    asyncio.run(main())


if __name__ == "__main__":
    _asyncio_begin = _time_module.time()
    run()
