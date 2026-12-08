# Cycle 18: find_examples failure diagnosis (diagnosis only; no src/tests edits)

**Test:** tests/test_find_examples_success_envelope.py::test_find_examples_success_stamps_contract_and_status
**Classification: (b) test-isolation bug** (order dependence on a module global). Not environmental, not a code bug.

## Error payload (trimmed)
status=error, error_code=server_state_error, server_state=api_index_not_loaded,
component=api_index, tool=flextools_find_examples,
message="API index is not loaded yet; retry after the server finishes startup..."

Reproduced both via pytest alone and via a standalone script calling handle_find_examples({'max_results': 1}).

## Root cause
- handlers/api.py:1769 `api_index_or_error()` (api.py:237) returns the error when `kernel.get_api_index()` (kernel.py:902) is None.
- The kernel global `api_index` is only populated by `set_api_index()` (kernel.py:~899) during server startup.
- The test never loads or injects an index, so it relies on some earlier test in the same process having called `set_api_index(...)`. Alone, the global is None, so it errors.
- Existing tests that do it: tests/test_catalog_list_envelope.py:23-28 (explicitly notes the full-suite order dependence); also many others.
- Evidence: `pytest tests/test_catalog_list_envelope.py tests/test_find_examples_success_envelope.py` gives 4 passed. `-k "find_examples or catalog_list"` gives 18 passed. Alone it fails.
- Index files are intact (casting/reverse_mapping/liblcm v11.0.0, common_patterns flexicon v4.13.0); pyflexicon 4.13.0. No refresh, .env, or update-check involvement. The test (4c1313d, 2026-10-26) and conftest were unchanged; it was green in full-suite order and fails only when run in isolation or when its ordering predecessor is absent.

## Recommended fix (for the next editing agent)
Make the test self-contained: in the test, load the index (`kernel.set_api_index(APIIndex.load(get_index_dir()))`) with a fixture that restores the previous value, as test_catalog_list_envelope.py does. Alternatively add a shared fixture in tests/conftest.py. No src change needed.

## Impact on preflight / run_module tests
None. They do not call handle_find_examples, and 747ad35 is unrelated. The same order-dependence pattern could affect any other test that calls handlers without setting the index; check with isolated runs if desired.
