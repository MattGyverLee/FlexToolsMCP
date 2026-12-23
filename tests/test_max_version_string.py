# -*- coding: utf-8 -*-
"""P2: semantic max version selection for index maintenance (#705)."""

from pathlib import Path


def _archive_mod():
    try:
        from flextoolsmcp import archive_old_versions as mod
    except ImportError:
        import archive_old_versions as mod  # type: ignore[no-redef]
    return mod


def test_max_version_string_prefers_semantic_not_lexical():
    mod = _archive_mod()
    versions = {
        "9.0.0": Path("a"),
        "11.0.0": Path("b"),
        "10.1.2": Path("c"),
    }
    assert mod.max_version_string(versions) == "11.0.0"


def test_version_tuple_from_string_parses_components():
    mod = _archive_mod()
    assert mod.version_tuple_from_string("11.2.3") == (11, 2, 3)