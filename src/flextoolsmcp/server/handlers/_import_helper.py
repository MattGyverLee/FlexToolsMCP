#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unified import helper for handler modules.

Consolidates the dual-mode import pattern (package mode vs. script mode)
that was previously duplicated in every handler (try/except ImportError).

This eliminates ~120 LOC of boilerplate across 5 handler modules and 6
separate try/except blocks in execution.py.
"""

from typing import Any, Callable, TypeVar

_T = TypeVar("_T")

# Package-mode relative imports can fail as ValueError (issue #647); fall through
# to script/server tiers instead of aborting handler import.
_PACKAGE_IMPORT_EXCEPTIONS = (ImportError, ValueError)


def _import_with_fallback(
    primary: Callable[[], _T],
    fallback: Callable[[], _T],
    *,
    primary_exceptions: tuple[type[BaseException], ...] = (ImportError,),
) -> _T:
    """Run ``primary`` import; on ``primary_exceptions``, run ``fallback``.

    If the fallback also fails with ImportError or ValueError, re-raise chained from the
    first so diagnostics show both the package-mode and script-mode failures
    (mcp2-compat QC P2, specs/mcp2-compat/deferred-issues.md §3).
    ``primary_exceptions`` defaults to ImportError only; callers matching the
    peer-handler ``except (ImportError, ValueError)`` package-tier pattern
    (issue #647) pass both.
    """
    try:
        return primary()
    except primary_exceptions as first_exc:
        try:
            return fallback()
        except (ImportError, ValueError) as second_exc:
            # Graft the first tier at the tail of any chain the fallback
            # already carries (nested three-tier helpers chain
            # final->middle); `raise second_exc from first_exc` would
            # replace that inner chain and drop the middle tier.
            _tail = second_exc
            _seen = {id(_tail)}
            while _tail.__cause__ is not None and id(_tail.__cause__) not in _seen:
                _tail = _tail.__cause__
                _seen.add(id(_tail))
            if _tail is not first_exc:
                _tail.__cause__ = first_exc
            raise second_exc


def safe_import(package_import_path: str, fallback_import_path: str) -> Any:
    """Generic safe import with package/script mode fallback.

    Args:
        package_import_path: Import path for package mode (relative, e.g., '..kernel')
        fallback_import_path: Import path for script mode (absolute, e.g., 'server.kernel')

    Returns:
        The imported module or object

    Example:
        kernel = safe_import('..kernel', 'server.kernel')
    """
    return _import_with_fallback(
        lambda: __import__(package_import_path, fromlist=[""]),
        lambda: __import__(fallback_import_path, fromlist=[""]),
        primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS,
    )


def safe_import_kernel_deps() -> tuple[Any, Any, Any, Any]:
    """Import kernel dependencies with fallback for both package and script modes.

    Returns:
        Tuple of (json_response, session_state, get_log_dir, get_api_index)

    Raises:
        ImportError: If neither import path succeeds
    """

    def _package():
        from ...response_utils import json_response
        from ..kernel import (
            session_state,
            get_log_dir,
            get_api_index,
        )
        return json_response, session_state, get_log_dir, get_api_index
    def _script():
        from response_utils import json_response
        from server.kernel import (
            session_state,
            get_log_dir,
            get_api_index,
        )
        return json_response, session_state, get_log_dir, get_api_index

    def _script_server():
        # Third tier (P2, server.*-only script launches): same kernel deps,
        # but response_utils only exposed under server.*.
        from server.response_utils import json_response
        from server.kernel import (
            session_state,
            get_log_dir,
            get_api_index,
        )
        return json_response, session_state, get_log_dir, get_api_index

    return _import_with_fallback(
        _package,
        lambda: _import_with_fallback(
            _script,
            _script_server,
            primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS,
        ),
        primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS,
    )


def safe_import_logging_helpers() -> tuple[Any, Any]:
    """Import logging-related functions with fallback for both modes.

    Returns:
        Tuple of (rotate_logging_to_session, get_operations_logger)
    """

    def _package():
        from ..kernel import rotate_logging_to_session, get_operations_logger
        return rotate_logging_to_session, get_operations_logger

    def _script():
        from server.kernel import rotate_logging_to_session, get_operations_logger
        return rotate_logging_to_session, get_operations_logger

    return _import_with_fallback(
        _package,
        _script,
        primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS,
    )


def safe_import_session_state() -> Any:
    """Import SessionState class with fallback for both modes.

    Returns:
        SessionState class
    """

    def _package():
        from ..session import SessionState
        return SessionState

    def _script():
        from server.session import SessionState
        return SessionState

    return _import_with_fallback(
        _package,
        _script,
        primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS,
    )


def safe_import_api_index() -> Any:
    """Import get_api_index function with fallback for both modes.

    Returns:
        get_api_index function
    """

    def _package():
        from ..kernel import get_api_index
        return get_api_index

    def _script():
        from server.kernel import get_api_index
        return get_api_index

    return _import_with_fallback(
        _package,
        _script,
        primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS,
    )


def safe_import_response_utils_handler(*, with_json: bool = False):
    """Import handler-facing response_utils symbols with three-tier fallback.

    Package mode (``...response_utils``), script mode (``response_utils``), then
    ``server.response_utils`` for launches that only expose ``server.*`` on
    ``sys.path`` -- same ladder as ``safe_import_kernel_deps()`` and
    ``execution.py``. Nested ``_import_with_fallback`` preserves the full
    exception chain when every tier fails (issue #645, deferred-issues §3).
    The package tier also falls through on ValueError, matching the
    peer-handler ``except (ImportError, ValueError)`` pattern (issue #647).

    Args:
        with_json: When True, also import ``json_response``.

    Returns:
        ``(build_response_with_context, error_response)`` or, when
        ``with_json`` is True, ``(..., json_response)`` as a third element.
    """

    def _package():
        if with_json:
            from ...response_utils import (
                build_response_with_context,
                error_response,
                json_response,
            )
            return build_response_with_context, error_response, json_response
        from ...response_utils import build_response_with_context, error_response
        return build_response_with_context, error_response

    def _script():
        if with_json:
            from response_utils import (
                build_response_with_context,
                error_response,
                json_response,
            )
            return build_response_with_context, error_response, json_response
        from response_utils import build_response_with_context, error_response
        return build_response_with_context, error_response

    def _script_server():
        if with_json:
            from server.response_utils import (
                build_response_with_context,
                error_response,
                json_response,
            )
            return build_response_with_context, error_response, json_response
        from server.response_utils import build_response_with_context, error_response
        return build_response_with_context, error_response

    return _import_with_fallback(
        _package,
        lambda: _import_with_fallback(
            _script,
            _script_server,
            primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS,
        ),
        primary_exceptions=_PACKAGE_IMPORT_EXCEPTIONS,
    )
