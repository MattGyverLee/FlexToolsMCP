#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tool dispatch router for FlexToolsMCP.

Maps tool names to handler functions and their Pydantic input models.
Replaces the 16-way if/elif chain in call_tool() with a clean, dict-based lookup.
"""

from typing import Callable, Dict, Tuple, Type, TypeVar
from pydantic import BaseModel
from mcp.types import TextContent


# Import all Pydantic input models
from .models import (
    FlexToolsStartInput,
    ManageConfigInput,
    GetSessionHistoryInput,
    GetModuleTemplateInput,
    RefreshIndexesInput,
    SearchCapabilityInput,
    GetObjectApiInput,
    GetNavigationPathInput,
    FindExamplesInput,
    ListCategoriesInput,
    ListEntitiesInCategoryInput,
    ListProjectsInput,
    ResolvePropertyInput,
    StartModuleInput,
    GetOperationLogsInput,
    RunModuleInput,
    GetWrapperDependenciesInput,
    FindWrappersForLcmInput,
    ResolveTypeInput,
    ListSkeletonsInput,
    ListRecipesInput,
    PrepareReportInput,
    FlexToolsHealthInput,
    GrammarHealthInput,
    TryWordInput,
    ParseStatusInput,
    ParseTextInput,
    ParseLogInput,
    ParseDiffInput,
    ParseCancelInput,
    ParseSandboxInput,
    ParseReleaseInput,
)


_T = TypeVar("_T")


def _dual_import_fallback(primary: Callable[[], _T], fallback: Callable[[], _T]) -> _T:
    """Run package-mode imports; on ImportError/ValueError, run script-mode imports.

    If both fail, re-raise the second chained from the first so diagnostics
    show both attempts (mcp2-compat deferred-issues section 3).
    """
    try:
        return primary()
    except (ImportError, ValueError) as first_exc:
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


# ============================================================
# Tool name constants (replace stringly-typed code)
# ============================================================
# Admin tools
TOOL_FLEXTOOLS_START = "flextools_start"
TOOL_MANAGE_CONFIG = "flextools_manage_config"
TOOL_GET_SESSION_HISTORY = "flextools_get_session_history"
TOOL_GET_MODULE_TEMPLATE = "flextools_get_module_template"
TOOL_REFRESH_INDEXES = "flextools_refresh_indexes"

# Discovery tools
TOOL_SEARCH_BY_CAPABILITY = "flextools_search_by_capability"
TOOL_GET_OBJECT_API = "flextools_get_object_api"
TOOL_GET_NAVIGATION_PATH = "flextools_get_navigation_path"
TOOL_FIND_EXAMPLES = "flextools_find_examples"

# Catalog tools
TOOL_LIST_CATEGORIES = "flextools_list_categories"
TOOL_LIST_ENTITIES_IN_CATEGORY = "flextools_list_entities_in_category"
TOOL_LIST_PROJECTS = "flextools_list_projects"

# Module management tools
TOOL_START_MODULE = "flextools_start_module"
TOOL_GET_OPERATION_LOGS = "flextools_get_operation_logs"

# Execution tools
TOOL_RUN_MODULE = "flextools_run_module"

# Diagnostic-report tools (CP3)
TOOL_PREPARE_REPORT = "flextools_prepare_report"

# Property resolution tool
TOOL_RESOLVE_PROPERTY = "flextools_resolve_property"

# Equivalence / cross-flavor mapping tools
TOOL_GET_WRAPPER_DEPENDENCIES = "flextools_get_wrapper_dependencies"
TOOL_FIND_WRAPPERS_FOR_LCM = "flextools_find_wrappers_for_lcm"
TOOL_RESOLVE_TYPE = "flextools_resolve_type"

# Skeleton storage closet (issue #24)
TOOL_LIST_SKELETONS = "flextools_list_skeletons"

# Unified recipes (FR-024): browse shipped + local recipes
TOOL_LIST_RECIPES = "flextools_list_recipes"

# Diagnostics tool (issue #56)
TOOL_FLEXTOOLS_HEALTH = "flextools_health"

# Grammar health tool (parser-check CP1)
TOOL_GRAMMAR_HEALTH = "flextools_grammar_health"

# Parse tools (parser-check CP2b)
TOOL_TRY_WORD = "flextools_try_word"
TOOL_PARSE_STATUS = "flextools_parse_status"

# Parse tools (parser-check CP3)
TOOL_PARSE_TEXT = "flextools_parse_text"
TOOL_PARSE_LOG = "flextools_parse_log"
TOOL_PARSE_DIFF = "flextools_parse_diff"

# Parse tools (parser-check CP4)
TOOL_PARSE_CANCEL = "flextools_parse_cancel"

# Parse tools (parser-check CP5)
TOOL_PARSE_SANDBOX = "flextools_parse_sandbox"
# Parse tools (issue #223)
TOOL_PARSE_RELEASE = "flextools_parse_release"

# All tool names for validation
ALL_TOOL_NAMES = frozenset([
    TOOL_FLEXTOOLS_START,
    TOOL_MANAGE_CONFIG,
    TOOL_GET_SESSION_HISTORY,
    TOOL_GET_MODULE_TEMPLATE,
    TOOL_REFRESH_INDEXES,
    TOOL_SEARCH_BY_CAPABILITY,
    TOOL_GET_OBJECT_API,
    TOOL_GET_NAVIGATION_PATH,
    TOOL_FIND_EXAMPLES,
    TOOL_LIST_CATEGORIES,
    TOOL_LIST_ENTITIES_IN_CATEGORY,
    TOOL_LIST_PROJECTS,
    TOOL_START_MODULE,
    TOOL_GET_OPERATION_LOGS,
    TOOL_RUN_MODULE,
    TOOL_RESOLVE_PROPERTY,
    TOOL_GET_WRAPPER_DEPENDENCIES,
    TOOL_FIND_WRAPPERS_FOR_LCM,
    TOOL_RESOLVE_TYPE,
    TOOL_LIST_SKELETONS,
    TOOL_LIST_RECIPES,
    TOOL_PREPARE_REPORT,
    TOOL_FLEXTOOLS_HEALTH,
    TOOL_GRAMMAR_HEALTH,
    TOOL_TRY_WORD,
    TOOL_PARSE_STATUS,
    TOOL_PARSE_TEXT,
    TOOL_PARSE_LOG,
    TOOL_PARSE_DIFF,
    TOOL_PARSE_CANCEL,
    TOOL_PARSE_SANDBOX,
    TOOL_PARSE_RELEASE,
])

def _handler_map(
    *,
    handle_start,
    handle_manage_config,
    handle_get_session_history,
    handle_get_module_template,
    handle_refresh_indexes,
    handle_get_object_api,
    handle_search_by_capability,
    handle_find_examples,
    handle_resolve_property,
    handle_resolve_type,
    handle_list_categories,
    handle_list_entities_in_category,
    handle_list_projects,
    handle_list_skeletons,
    handle_list_recipes,
    handle_get_navigation_path,
    handle_start_module,
    handle_run_module,
    handle_get_operation_logs,
    handle_get_wrapper_dependencies,
    handle_find_wrappers_for_lcm,
    handle_prepare_report,
    handle_flextools_health,
    handle_flextools_grammar_health,
    handle_flextools_try_word,
    handle_flextools_parse_status,
    handle_flextools_parse_text,
    handle_flextools_parse_log,
    handle_flextools_parse_diff,
    handle_flextools_parse_cancel,
    handle_flextools_parse_sandbox,
    handle_flextools_parse_release,
):
    return {
        "handle_start": handle_start,
        "handle_manage_config": handle_manage_config,
        "handle_get_session_history": handle_get_session_history,
        "handle_get_module_template": handle_get_module_template,
        "handle_refresh_indexes": handle_refresh_indexes,
        "handle_get_object_api": handle_get_object_api,
        "handle_search_by_capability": handle_search_by_capability,
        "handle_find_examples": handle_find_examples,
        "handle_resolve_property": handle_resolve_property,
        "handle_list_categories": handle_list_categories,
        "handle_list_entities_in_category": handle_list_entities_in_category,
        "handle_list_projects": handle_list_projects,
        "handle_list_skeletons": handle_list_skeletons,
        "handle_list_recipes": handle_list_recipes,
        "handle_get_navigation_path": handle_get_navigation_path,
        "handle_start_module": handle_start_module,
        "handle_run_module": handle_run_module,
        "handle_get_operation_logs": handle_get_operation_logs,
        "handle_get_wrapper_dependencies": handle_get_wrapper_dependencies,
        "handle_find_wrappers_for_lcm": handle_find_wrappers_for_lcm,
        "handle_resolve_type": handle_resolve_type,
        "handle_prepare_report": handle_prepare_report,
        "handle_flextools_health": handle_flextools_health,
        "handle_flextools_grammar_health": handle_flextools_grammar_health,
        "handle_flextools_try_word": handle_flextools_try_word,
        "handle_flextools_parse_status": handle_flextools_parse_status,
        "handle_flextools_parse_text": handle_flextools_parse_text,
        "handle_flextools_parse_log": handle_flextools_parse_log,
        "handle_flextools_parse_diff": handle_flextools_parse_diff,
        "handle_flextools_parse_cancel": handle_flextools_parse_cancel,
        "handle_flextools_parse_sandbox": handle_flextools_parse_sandbox,
        "handle_flextools_parse_release": handle_flextools_parse_release,
    }


def _import_package_handlers():
    from .handlers.admin import (
        handle_start,
        handle_manage_config,
        handle_get_session_history,
        handle_get_module_template,
        handle_refresh_indexes,
    )
    from .handlers.api import (
        handle_get_object_api,
        handle_search_by_capability,
        handle_find_examples,
        handle_resolve_property,
        handle_resolve_type,
    )
    from .handlers.catalog import (
        handle_list_categories,
        handle_list_entities_in_category,
        handle_list_projects,
        handle_list_skeletons,
        handle_list_recipes,
    )
    from .handlers.discovery import handle_get_navigation_path
    from .handlers.execution import (
        handle_start_module,
        handle_run_module,
        handle_get_operation_logs,
    )
    from .handlers.equivalence import (
        handle_get_wrapper_dependencies,
        handle_find_wrappers_for_lcm,
    )
    from .handlers.diagnostic_report import handle_prepare_report
    from .handlers.diagnostic_health import handle_flextools_health
    from .handlers.grammar_health import handle_flextools_grammar_health
    from .handlers.parse import (
        handle_flextools_try_word,
        handle_flextools_parse_status,
        handle_flextools_parse_text,
        handle_flextools_parse_log,
        handle_flextools_parse_diff,
        handle_flextools_parse_cancel,
        handle_flextools_parse_sandbox,
        handle_flextools_parse_release,
    )

    return _handler_map(
        handle_start=handle_start,
        handle_manage_config=handle_manage_config,
        handle_get_session_history=handle_get_session_history,
        handle_get_module_template=handle_get_module_template,
        handle_refresh_indexes=handle_refresh_indexes,
        handle_get_object_api=handle_get_object_api,
        handle_search_by_capability=handle_search_by_capability,
        handle_find_examples=handle_find_examples,
        handle_resolve_property=handle_resolve_property,
        handle_resolve_type=handle_resolve_type,
        handle_list_categories=handle_list_categories,
        handle_list_entities_in_category=handle_list_entities_in_category,
        handle_list_projects=handle_list_projects,
        handle_list_skeletons=handle_list_skeletons,
        handle_list_recipes=handle_list_recipes,
        handle_get_navigation_path=handle_get_navigation_path,
        handle_start_module=handle_start_module,
        handle_run_module=handle_run_module,
        handle_get_operation_logs=handle_get_operation_logs,
        handle_get_wrapper_dependencies=handle_get_wrapper_dependencies,
        handle_find_wrappers_for_lcm=handle_find_wrappers_for_lcm,
        handle_prepare_report=handle_prepare_report,
        handle_flextools_health=handle_flextools_health,
        handle_flextools_grammar_health=handle_flextools_grammar_health,
        handle_flextools_try_word=handle_flextools_try_word,
        handle_flextools_parse_status=handle_flextools_parse_status,
        handle_flextools_parse_text=handle_flextools_parse_text,
        handle_flextools_parse_log=handle_flextools_parse_log,
        handle_flextools_parse_diff=handle_flextools_parse_diff,
        handle_flextools_parse_cancel=handle_flextools_parse_cancel,
        handle_flextools_parse_sandbox=handle_flextools_parse_sandbox,
        handle_flextools_parse_release=handle_flextools_parse_release,
    )


def _import_script_handlers():
    from server.handlers.admin import (
        handle_start,
        handle_manage_config,
        handle_get_session_history,
        handle_get_module_template,
        handle_refresh_indexes,
    )
    from server.handlers.api import (
        handle_get_object_api,
        handle_search_by_capability,
        handle_find_examples,
        handle_resolve_property,
        handle_resolve_type,
    )
    from server.handlers.catalog import (
        handle_list_categories,
        handle_list_entities_in_category,
        handle_list_projects,
        handle_list_skeletons,
        handle_list_recipes,
    )
    from server.handlers.discovery import handle_get_navigation_path
    from server.handlers.execution import (
        handle_start_module,
        handle_run_module,
        handle_get_operation_logs,
    )
    from server.handlers.equivalence import (
        handle_get_wrapper_dependencies,
        handle_find_wrappers_for_lcm,
    )
    from server.handlers.diagnostic_report import handle_prepare_report
    from server.handlers.diagnostic_health import handle_flextools_health
    from server.handlers.grammar_health import handle_flextools_grammar_health
    from server.handlers.parse import (
        handle_flextools_try_word,
        handle_flextools_parse_status,
        handle_flextools_parse_text,
        handle_flextools_parse_log,
        handle_flextools_parse_diff,
        handle_flextools_parse_cancel,
        handle_flextools_parse_sandbox,
        handle_flextools_parse_release,
    )

    return _handler_map(
        handle_start=handle_start,
        handle_manage_config=handle_manage_config,
        handle_get_session_history=handle_get_session_history,
        handle_get_module_template=handle_get_module_template,
        handle_refresh_indexes=handle_refresh_indexes,
        handle_get_object_api=handle_get_object_api,
        handle_search_by_capability=handle_search_by_capability,
        handle_find_examples=handle_find_examples,
        handle_resolve_property=handle_resolve_property,
        handle_resolve_type=handle_resolve_type,
        handle_list_categories=handle_list_categories,
        handle_list_entities_in_category=handle_list_entities_in_category,
        handle_list_projects=handle_list_projects,
        handle_list_skeletons=handle_list_skeletons,
        handle_list_recipes=handle_list_recipes,
        handle_get_navigation_path=handle_get_navigation_path,
        handle_start_module=handle_start_module,
        handle_run_module=handle_run_module,
        handle_get_operation_logs=handle_get_operation_logs,
        handle_get_wrapper_dependencies=handle_get_wrapper_dependencies,
        handle_find_wrappers_for_lcm=handle_find_wrappers_for_lcm,
        handle_prepare_report=handle_prepare_report,
        handle_flextools_health=handle_flextools_health,
        handle_flextools_grammar_health=handle_flextools_grammar_health,
        handle_flextools_try_word=handle_flextools_try_word,
        handle_flextools_parse_status=handle_flextools_parse_status,
        handle_flextools_parse_text=handle_flextools_parse_text,
        handle_flextools_parse_log=handle_flextools_parse_log,
        handle_flextools_parse_diff=handle_flextools_parse_diff,
        handle_flextools_parse_cancel=handle_flextools_parse_cancel,
        handle_flextools_parse_sandbox=handle_flextools_parse_sandbox,
        handle_flextools_parse_release=handle_flextools_parse_release,
    )


def _import_handlers():
    """Import all handlers with fallback to non-package mode."""
    return _dual_import_fallback(_import_package_handlers, _import_script_handlers)


_handlers = _import_handlers()
handle_start = _handlers["handle_start"]
handle_manage_config = _handlers["handle_manage_config"]
handle_get_session_history = _handlers["handle_get_session_history"]
handle_get_module_template = _handlers["handle_get_module_template"]
handle_refresh_indexes = _handlers["handle_refresh_indexes"]
handle_get_object_api = _handlers["handle_get_object_api"]
handle_search_by_capability = _handlers["handle_search_by_capability"]
handle_find_examples = _handlers["handle_find_examples"]
handle_resolve_property = _handlers["handle_resolve_property"]
handle_list_categories = _handlers["handle_list_categories"]
handle_list_entities_in_category = _handlers["handle_list_entities_in_category"]
handle_list_projects = _handlers["handle_list_projects"]
handle_list_skeletons = _handlers["handle_list_skeletons"]
handle_list_recipes = _handlers["handle_list_recipes"]
handle_get_navigation_path = _handlers["handle_get_navigation_path"]
handle_start_module = _handlers["handle_start_module"]
handle_run_module = _handlers["handle_run_module"]
handle_get_operation_logs = _handlers["handle_get_operation_logs"]
handle_get_wrapper_dependencies = _handlers["handle_get_wrapper_dependencies"]
handle_find_wrappers_for_lcm = _handlers["handle_find_wrappers_for_lcm"]
handle_resolve_type = _handlers["handle_resolve_type"]
handle_prepare_report = _handlers["handle_prepare_report"]
handle_flextools_health = _handlers["handle_flextools_health"]
handle_flextools_grammar_health = _handlers["handle_flextools_grammar_health"]
handle_flextools_try_word = _handlers["handle_flextools_try_word"]
handle_flextools_parse_status = _handlers["handle_flextools_parse_status"]
handle_flextools_parse_text = _handlers["handle_flextools_parse_text"]
handle_flextools_parse_log = _handlers["handle_flextools_parse_log"]
handle_flextools_parse_diff = _handlers["handle_flextools_parse_diff"]
handle_flextools_parse_cancel = _handlers["handle_flextools_parse_cancel"]
handle_flextools_parse_sandbox = _handlers["handle_flextools_parse_sandbox"]
handle_flextools_parse_release = _handlers["handle_flextools_parse_release"]


# Type alias for tool handlers
ToolHandler = Callable[[BaseModel], list[TextContent]]

# ============================================================
# Dispatch Router
# ============================================================

DISPATCH_ROUTES: Dict[str, Tuple[Callable, Type[BaseModel]]] = {
    # Admin tools
    TOOL_FLEXTOOLS_START: (handle_start, FlexToolsStartInput),
    TOOL_MANAGE_CONFIG: (handle_manage_config, ManageConfigInput),
    TOOL_GET_SESSION_HISTORY: (handle_get_session_history, GetSessionHistoryInput),
    TOOL_GET_MODULE_TEMPLATE: (handle_get_module_template, GetModuleTemplateInput),
    TOOL_REFRESH_INDEXES: (handle_refresh_indexes, RefreshIndexesInput),

    # Discovery tools
    TOOL_SEARCH_BY_CAPABILITY: (handle_search_by_capability, SearchCapabilityInput),
    TOOL_GET_OBJECT_API: (handle_get_object_api, GetObjectApiInput),
    TOOL_GET_NAVIGATION_PATH: (handle_get_navigation_path, GetNavigationPathInput),
    TOOL_FIND_EXAMPLES: (handle_find_examples, FindExamplesInput),

    # Catalog tools
    TOOL_LIST_CATEGORIES: (handle_list_categories, ListCategoriesInput),
    TOOL_LIST_ENTITIES_IN_CATEGORY: (handle_list_entities_in_category, ListEntitiesInCategoryInput),
    TOOL_LIST_PROJECTS: (handle_list_projects, ListProjectsInput),

    # Module management tools
    TOOL_START_MODULE: (handle_start_module, StartModuleInput),
    TOOL_GET_OPERATION_LOGS: (handle_get_operation_logs, GetOperationLogsInput),

    # Execution tools
    TOOL_RUN_MODULE: (handle_run_module, RunModuleInput),

    # Property resolution tool
    TOOL_RESOLVE_PROPERTY: (handle_resolve_property, ResolvePropertyInput),

    # Equivalence / cross-flavor mapping tools
    TOOL_GET_WRAPPER_DEPENDENCIES: (handle_get_wrapper_dependencies, GetWrapperDependenciesInput),
    TOOL_FIND_WRAPPERS_FOR_LCM: (handle_find_wrappers_for_lcm, FindWrappersForLcmInput),
    TOOL_RESOLVE_TYPE: (handle_resolve_type, ResolveTypeInput),

    # Skeleton storage closet (issue #24)
    TOOL_LIST_SKELETONS: (handle_list_skeletons, ListSkeletonsInput),

    # Unified recipes (FR-024)
    TOOL_LIST_RECIPES: (handle_list_recipes, ListRecipesInput),

    # Diagnostic-report tools (CP3)
    TOOL_PREPARE_REPORT: (handle_prepare_report, PrepareReportInput),

    # Diagnostics tool (issue #56)
    TOOL_FLEXTOOLS_HEALTH: (handle_flextools_health, FlexToolsHealthInput),

    # Grammar health tool (parser-check CP1)
    TOOL_GRAMMAR_HEALTH: (handle_flextools_grammar_health, GrammarHealthInput),

    # Parse tools (parser-check CP2b)
    TOOL_TRY_WORD: (handle_flextools_try_word, TryWordInput),
    TOOL_PARSE_STATUS: (handle_flextools_parse_status, ParseStatusInput),

    # Parse tools (parser-check CP3)
    TOOL_PARSE_TEXT: (handle_flextools_parse_text, ParseTextInput),
    TOOL_PARSE_LOG: (handle_flextools_parse_log, ParseLogInput),
    TOOL_PARSE_DIFF: (handle_flextools_parse_diff, ParseDiffInput),

    # Parse tools (parser-check CP4)
    TOOL_PARSE_CANCEL: (handle_flextools_parse_cancel, ParseCancelInput),

    # Parse tools (parser-check CP5)
    TOOL_PARSE_SANDBOX: (handle_flextools_parse_sandbox, ParseSandboxInput),
    # Parse tools (issue #223)
    TOOL_PARSE_RELEASE: (handle_flextools_parse_release, ParseReleaseInput),
}

# Cache tool names (avoid O(n) list rebuild on every call)
_CACHED_TOOL_NAMES: list[str] = sorted(DISPATCH_ROUTES.keys())


def get_tool_handler(tool_name: str) -> Tuple[Callable, Type[BaseModel]] | None:
    """Get handler and input model for a tool.

    Args:
        tool_name: Name of the tool (e.g., TOOL_SEARCH_BY_CAPABILITY or 'flextools_search_by_capability')

    Returns:
        Tuple of (handler_func, input_model_class) or None if not found
    """
    return DISPATCH_ROUTES.get(tool_name)


def get_all_tool_names() -> list[str]:
    """Get list of all registered tool names (cached)."""
    return _CACHED_TOOL_NAMES
