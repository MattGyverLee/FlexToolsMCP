#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FlexTools MCP Index Refresh Script

Regenerates all API documentation indexes from source libraries.
Uses installed packages by default; falls back to .env paths if configured.

Priority order (per library):
  1. Installed package (from pip)
  2. Path from .env (if uncommented)
  3. Fails with helpful error (instructs user to install or configure)

Run this when LibLCM, FlexLibs stable, or Flexicon is updated.

Every run scans ALL available APIs -- there is no per-library filter. The
API scans are cross-linked (the reverse mapping annotates LibLCM entities
with their FlexLibs/Flexicon wrappers, and pattern extraction annotates
Flexicon from the shared corpus), so refreshing one library in isolation
would leave the others' cross-references stale. LibLCM is best-effort: if
FieldWorks DLLs / pythonnet are unavailable (e.g. a runtime/wheel install),
its scan is skipped and the existing index is kept rather than failing.

Usage:
    python src/refresh.py                     # Refresh all available indexes

Configuration:
    By default, all paths in .env are commented out (prefers installed packages).
    Uncomment paths in .env only if using repository clones instead of pip installs.
"""

import argparse
import subprocess
import sys
import os
import json
import re
from pathlib import Path
from datetime import datetime

if __package__:
    try:
        from .json_utils import sort_json_arrays
        from .file_utils import get_project_root, get_index_dir
    except (ImportError, ValueError) as _refresh_utils_first:
        try:
            from json_utils import sort_json_arrays
            from file_utils import get_project_root, get_index_dir
        except (ImportError, ValueError) as _refresh_utils_second:
            raise _refresh_utils_second from _refresh_utils_first
else:
    from json_utils import sort_json_arrays
    from file_utils import get_project_root, get_index_dir


def load_env():
    """Load environment variables from .env file.

    This allows developers to override the default behavior:
    - Leave paths commented out (default) → use installed packages
    - Uncomment paths in .env → use repository clones instead
    """
    if __package__:
        try:
            from .env_config import emit_obsolete_env_warnings, load_project_env
        except (ImportError, ValueError) as _env_config_first:
            try:
                from env_config import emit_obsolete_env_warnings, load_project_env
            except (ImportError, ValueError) as _env_config_second:
                raise _env_config_second from _env_config_first
    else:
        from env_config import emit_obsolete_env_warnings, load_project_env

    env_file = load_project_env(get_project_root())
    if env_file is not None:
        print(f"[INFO] Loading configuration from {env_file}")
    else:
        print("[WARN] No .env file found. Using defaults. Copy .env.example to .env to configure paths.")
    emit_obsolete_env_warnings()


# Load .env on import
load_env()


def extract_version_from_json(json_path: Path) -> str:
    """Extract version from a generated API JSON file."""
    try:
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data.get('_source', {}).get('version', '0.0.0')
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return '0.0.0'


def get_versioned_output_path(base_path: Path, version: str) -> Path:
    """Generate versioned filename: lib_api_vX.Y.Z.json"""
    stem = base_path.stem  # e.g., 'flexlibs_api'
    parent = base_path.parent
    return parent / f"{stem}_v{version}.json"


def find_existing_versions(base_dir: Path, prefix: str) -> dict:
    """Find all existing versioned API files for a library.

    Returns dict mapping version -> file_path
    e.g., {'1.0.0': Path(...), '1.1.0': Path(...)}
    """
    versions = {}
    if not base_dir.exists():
        return versions

    pattern = re.compile(rf"{re.escape(prefix)}_v(\d+\.\d+\.\d+)\.json$")
    for file in base_dir.glob(f"{prefix}_v*.json"):
        match = pattern.match(file.name)
        if match:
            version = match.group(1)
            versions[version] = file

    return versions


def _pkg_script(name: str) -> str:
    """Absolute path to a sibling build/extractor script in this package.

    Invoking by absolute path puts the package dir on ``sys.path[0]`` so the
    script's sibling imports resolve whether running from source or from an
    installed wheel (where a repo-relative ``src/...`` path would not exist).
    """
    return str(Path(__file__).parent / name)


def run_command(cmd: list, description: str) -> bool:
    """Run a command and return success status."""
    print(f"\n[INFO] {description}...")
    print(f"       Running: {' '.join(cmd)}")

    try:
        # Explicit codec on both ends (CP5 pattern audit, sweep 4): the
        # children are Python scripts, told to write UTF-8, and decoded as
        # UTF-8 -- never the locale code page, which can raise on a path.
        result = subprocess.run(
            cmd,
            cwd=get_project_root(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
        )

        if result.returncode == 0:
            print(f"[OK] {description} completed successfully")
            if result.stdout:
                # Print last few lines of output
                lines = result.stdout.strip().split('\n')
                for line in lines[-5:]:
                    print(f"     {line}")
            return True
        else:
            print(f"[ERROR] {description} failed")
            if result.stderr:
                print(f"        {result.stderr[:500]}")
            return False

    except Exception as e:
        print(f"[ERROR] {description} failed: {e}")
        return False


def _refresh_library(
    library_name: str,
    import_name: str,
    env_var_name: str,
    library_path: str | None,
    cmd_flag: str,
    output_prefix: str,
) -> bool:
    """Generic library refresh function.

    Args:
        library_name: Display name (e.g., 'FlexLibs', 'Flexicon')
        import_name: Python module to import (e.g., 'flexlibs', 'flexicon')
        env_var_name: Environment variable key (e.g., 'FLEXLIBS_PATH')
        library_path: Explicit path (None to try import first)
        cmd_flag: Command-line flag (e.g., '--flexlibs-path')
        output_prefix: Output prefix (e.g., 'flexlibs_api' for flexlibs_api_temp.json)
    """
    # Priority: installed package > explicit path > .env > fail
    if library_path is None:
        try:
            module = __import__(import_name)
            if module.__file__:
                library_path = str(Path(module.__file__).parent.parent)
                print(f"[INFO] Using installed {library_name} from: {library_path}")
            else:
                raise ImportError(f"{import_name}.__file__ is None")
        except (ImportError, ValueError):
            library_path = os.environ.get(env_var_name)
            if library_path:
                print(f"[INFO] {library_name} not installed; using repo path from .env: {library_path}")
            else:
                # Hint keyed by import name: output_prefix ("flexlibs_api")
                # carries no library identity to branch on (#972).
                install_cmd = {
                    "flexlibs": "pip install flexlibs",
                    "flexicon": "pip install pyflexicon",
                }.get(import_name, f"pip install {import_name}")
                print(f"[ERROR] {library_name} not installed and {env_var_name} not set in .env")
                print(f"        Install with: {install_cmd}")
                print(f"        Or uncomment {env_var_name} in .env")
                return False

    index_dir = get_index_dir() / "python"
    index_dir.mkdir(parents=True, exist_ok=True)
    temp_output = index_dir / f"{output_prefix}_temp.json"

    cmd = [
        sys.executable,
        _pkg_script("flexicon_analyzer.py"),
        cmd_flag, library_path,
        "--output", str(temp_output)
    ]

    if not run_command(cmd, f"Refreshing {library_name} index"):
        return False

    # Extract version and rename to versioned file
    version = extract_version_from_json(temp_output)
    versioned_path = get_versioned_output_path(index_dir / f"{output_prefix}.json", version)

    try:
        os.replace(temp_output, versioned_path)
        print(f"[INFO] Saved {library_name} v{version} to {versioned_path.name}")
    except Exception as e:
        print(f"[ERROR] Failed to move file: {e}")
        return False

    # Rename sibling LCM bridge file (if analyzer produced one)
    bridge_prefix = output_prefix.replace("_api", "_lcm_bridge", 1)
    temp_bridge = index_dir / f"{bridge_prefix}_temp.json"
    if temp_bridge.exists():
        versioned_bridge = get_versioned_output_path(index_dir / f"{bridge_prefix}.json", version)
        try:
            os.replace(temp_bridge, versioned_bridge)
            print(f"[INFO] Saved {library_name} LCM bridge v{version} to {versioned_bridge.name}")
        except Exception as e:
            print(f"[WARN] Failed to move LCM bridge file: {e}")
    else:
        print("[INFO] No LCM bridge temp file produced (older analyzer?), skipping")

    return True


def refresh_flexlibs_stable(flexlibs_path: str | None = None) -> bool:
    """Refresh FlexLibs stable index from installed package (live version)."""
    return _refresh_library(
        library_name="FlexLibs",
        import_name="flexlibs",
        env_var_name="FLEXLIBS_PATH",
        library_path=flexlibs_path,
        cmd_flag="--flexlibs-path",
        output_prefix="flexlibs_api",
    )


def refresh_flexicon(flexicon_path: str | None = None) -> bool:
    """Refresh Flexicon index from installed package (live version)."""
    return _refresh_library(
        library_name="Flexicon",
        import_name="flexicon",
        env_var_name="FLEXICON_PATH",
        library_path=flexicon_path,
        cmd_flag="--flexicon-path",
        output_prefix="flexicon_api",
    )


def liblcm_scannable(dll_path: str | None = None) -> bool:
    """Return True if LibLCM can be scanned here.

    LibLCM extraction is via .NET reflection, which needs pythonnet AND a
    FieldWorks DLL directory. On a runtime/wheel install without FieldWorks
    neither is present, so the scan is skipped (best-effort) rather than
    failing the whole refresh. This is a cheap probe -- it does not load any
    assemblies.
    """
    try:
        import clr  # noqa: F401  # pythonnet availability probe
    except Exception:
        return False

    if dll_path is None:
        dll_path = os.environ.get("FIELDWORKS_DLL_PATH")

    try:
        if __package__:
            try:
                from .liblcm_extractor import find_dll_directory
            except (ImportError, ValueError) as _liblcm_scannable_first:
                try:
                    from liblcm_extractor import find_dll_directory
                except (ImportError, ValueError) as _liblcm_scannable_second:
                    raise _liblcm_scannable_second from _liblcm_scannable_first
        else:
            from liblcm_extractor import find_dll_directory
    except (ImportError, ValueError):
        return False

    try:
        return find_dll_directory(dll_path) is not None
    except Exception:
        return False


def refresh_liblcm(dll_path: str | None = None) -> bool:
    """Refresh LibLCM index with versioning."""
    # Priority: explicit path > .env FIELDWORKS_DLL_PATH > auto-detect from FieldWorks
    if dll_path is None:
        dll_path = os.environ.get("FIELDWORKS_DLL_PATH")

    index_dir = get_index_dir() / "liblcm"
    index_dir.mkdir(parents=True, exist_ok=True)
    temp_output = index_dir / "liblcm_api_temp.json"

    cmd = [
        sys.executable,
        _pkg_script("liblcm_extractor.py"),
        "--output", str(temp_output)
    ]

    if dll_path:
        print(f"[INFO] Using DLL path: {dll_path}")
        cmd.extend(["--dll-path", dll_path])
    else:
        print("[INFO] Auto-detecting FieldWorks DLL path from installation...")

    if not run_command(cmd, "Refreshing LibLCM index"):
        return False

    # Extract version from temp file and rename to versioned file
    version = extract_version_from_json(temp_output)
    versioned_path = get_versioned_output_path(index_dir / "liblcm_api.json", version)

    try:
        os.replace(temp_output, versioned_path)
        print(f"[INFO] Saved LibLCM v{version} to {versioned_path.name}")
        return True
    except Exception as e:
        print(f"[ERROR] Failed to move file: {e}")
        return False


def apply_categorization() -> bool:
    """Apply semantic categorization to LibLCM entities."""
    print("\n[INFO] Applying semantic categorization to LibLCM...")

    try:
        from collections import Counter

        index_dir = get_index_dir() / "liblcm"

        # Find the most recently generated versioned file
        versions = find_existing_versions(index_dir, "liblcm_api")
        if not versions:
            print("[WARN] No LibLCM API files found to categorize")
            return True

        if __package__:
            try:
                from .archive_old_versions import max_version_string
            except (ImportError, ValueError) as _categorize_archive_first:
                try:
                    from archive_old_versions import max_version_string
                except (ImportError, ValueError) as _categorize_archive_second:
                    raise _categorize_archive_second from _categorize_archive_first
        else:
            from archive_old_versions import max_version_string

        latest_version = max_version_string(versions)
        liblcm_path = versions[latest_version]

        print(f"[INFO] Applying categorization to {liblcm_path.name}")

        with open(liblcm_path, 'r', encoding='utf-8') as f:
            lcm = json.load(f)

        # Namespace-based categorization rules
        NAMESPACE_RULES = {
            'SIL.LCModel.Core.Text': 'texts',
            'SIL.LCModel.Core.WritingSystems': 'writing_system',
            'SIL.LCModel.Core.SpellChecking': 'system',
            'SIL.LCModel.Core.Scripture': 'scripture',
            'SIL.LCModel.Core.Phonology': 'grammar',
            'SIL.LCModel.DomainServices.DataMigration': 'system',
            'SIL.LCModel.DomainServices.BackupRestore': 'system',
            'SIL.LCModel.Infrastructure.Impl': 'system',
            'SIL.LCModel.Infrastructure': 'system',
            'SIL.LCModel.Utils': 'system',
            'SIL.LCModel.Tools': 'system',
        }

        # Prefix-based rules: map (prefix_i, prefix_interface) -> category
        PREFIX_RULES = {
            ('Mo', 'IMo'): 'grammar',
            ('Ph', 'IPh'): 'grammar',
            ('Fs', 'IFs'): 'grammar',
            ('Wfi', 'IWfi'): 'wordform',
            ('Ds', 'IDs'): 'discourse',
            ('Rn', 'IRn'): 'notebook',
            ('Scr', 'IScr'): 'scripture',
            ('St', 'ISt'): 'texts',
            ('Text', 'IText'): 'texts',
            ('Lex', 'ILex'): 'lexicon',
            ('Reversal', 'IReversal'): 'reversal',
        }

        # Keyword patterns
        KEYWORD_RULES = {
            ('sense', 'entry', 'lexeme', 'headword'): 'lexicon',
            ('paragraph', 'footnote'): 'texts',
            ('wordform', 'concordance'): 'wordform',
            ('interlin', 'baseline'): 'texts',
        }

        def categorize_entity(name, entity):
            current = entity.get('category', 'general')
            ns = entity.get('namespace', '')

            # Apply namespace rules
            for ns_pattern, cat in NAMESPACE_RULES.items():
                if ns.startswith(ns_pattern):
                    return cat

            # Prefix patterns
            for prefixes, category in PREFIX_RULES.items():
                if any(name.startswith(p) for p in prefixes):
                    return category

            # Keyword patterns
            name_lower = name.lower()
            for keywords, category in KEYWORD_RULES.items():
                if any(kw in name_lower for kw in keywords):
                    return category

            # Compiler-generated
            if '<>c__' in name or name.startswith('Class_'):
                return 'internal'

            # Factory/Repository patterns
            if 'Factory' in name:
                return 'factory'
            if 'Repository' in name:
                return 'repository'

            return current

        # Apply recategorization and count categories in single pass
        changes = 0
        categories = Counter()
        for name, entity in lcm.get('entities', {}).items():
            old_cat = entity.get('category', 'general')
            new_cat = categorize_entity(name, entity)
            if new_cat != old_cat:
                entity['category'] = new_cat
                changes += 1
            # Count categories (always, to reflect current state)
            categories[entity.get('category', 'NONE')] += 1

        # Save updated file
        lcm = sort_json_arrays(lcm)
        with open(liblcm_path, 'w', encoding='utf-8') as f:
            json.dump(lcm, f, indent=2, ensure_ascii=False, sort_keys=True)

        print(f"[OK] Recategorized {changes} entities")
        print("     Category counts:")
        for cat, count in categories.most_common(10):
            print(f"       {cat}: {count}")

        return True

    except (ImportError, ValueError) as e:
        # Both archive_old_versions tiers failed: an import-layout
        # failure, reported as such -- categorization is best-effort
        # post-processing, so it degrades to False like any failure.
        print(f"[ERROR] Categorization failed (import): {e}")
        return False
    except Exception as e:
        print(f"[ERROR] Categorization failed: {e}")
        return False


def run_postprocess_reverse_mapping() -> bool:
    """Build reverse mapping from LibLCM to FlexLibs."""
    cmd = [
        sys.executable,
        _pkg_script("build_reverse_mapping.py"),
        "--update-liblcm"
    ]
    return run_command(cmd, "Building reverse mapping (LibLCM -> FlexLibs)")


def run_postprocess_navigation_graph() -> bool:
    """Build navigation graph from LibLCM relationships."""
    cmd = [
        sys.executable,
        _pkg_script("build_navigation_graph.py"),
        "--update-liblcm"
    ]
    return run_command(cmd, "Building navigation graph")


def run_postprocess_patterns() -> bool:
    """Extract common patterns from FlexLibs docstrings."""
    cmd = [
        sys.executable,
        _pkg_script("extract_patterns.py"),
        "--update-flexlibs"
    ]
    return run_command(cmd, "Extracting common patterns")

def run_postprocess_casting_index() -> bool:
    """Build casting index for pythonnet interface casting requirements."""
    cmd = [
        sys.executable,
        _pkg_script("build_casting_index.py")
    ]
    return run_command(cmd, "Building casting index (pythonnet interface casting)")


def run_postprocess_element_types() -> bool:
    """Annotate Flexicon methods with element_type/polymorphic (issue #121).

    Runs after the casting index build: it consumes both the LibLCM index
    (for property target_type) and the casting index (for the
    interface_hierarchy secondary polymorphism signal), on top of the
    element_source_property the Flexicon scan just wrote per method.
    """
    cmd = [
        sys.executable,
        _pkg_script("build_element_types.py")
    ]
    return run_command(cmd, "Annotating element types (collection casting hints)")


def run_postprocess_getall_contract() -> bool:
    """Annotate flexicon GetAll methods with collection_contract (issue #124)."""
    cmd = [
        sys.executable,
        _pkg_script("build_getall_contract.py"),
    ]
    return run_command(cmd, "Annotating GetAll collection contracts")


def run_archive_old_versions() -> bool:
    """Archive old versions of API files."""
    cmd = [
        sys.executable,
        _pkg_script("archive_old_versions.py"),
        "--keep", "1"  # Keep only the latest version
    ]
    return run_command(cmd, "Archiving old API versions")


def run_refresh(
    flexicon_path: str | None = None,
    flexlibs_path: str | None = None,
    dll_path: str | None = None,
    skip_categorization: bool = False,
    skip_postprocess: bool = False,
    on_step=None,
) -> dict:
    """Run the full refresh pipeline (the same sequence as the CLI).

    This is the programmatic entry point behind main(); the
    flextools_refresh_indexes MCP tool calls it too, so the step order and
    success accounting live in exactly one place.

    Returns a structured result instead of an exit code::

        {"success": bool,               # every attempted step succeeded
         "any_refresh_succeeded": bool, # at least one library scan worked
         "steps": [{"step": <key>, "description": <str>,
                    "status": "ok" | "failed" | "skipped",
                    "detail": <str | None>}, ...]}

    ``on_step(completed, total, description)``, when given, is called
    immediately before each planned step; ``completed`` counts the steps
    already recorded, so the first call is (0, total, ...). The plan is
    fixed up front -- LibLCM scannability is a cheap probe, probed once
    here -- so ``total`` never changes mid-run, and skipped steps are
    announced and recorded just like executed ones. Callback exceptions
    are swallowed: progress reporting must never fail a refresh.
    """
    steps: list[dict] = []

    def begin(step: str, description: str) -> None:
        if on_step is not None:
            try:
                on_step(len(steps), _REFRESH_STEP_TOTAL, description)
            except Exception:
                pass

    def record(step: str, description: str, status: str, detail=None) -> bool:
        steps.append({
            "step": step,
            "description": description,
            "status": status,
            "detail": detail,
        })
        return status == "ok"

    success = True
    any_refresh_succeeded = False

    # Every run scans ALL available APIs -- there is no per-library filter.
    # The scans are cross-linked (post-processing annotates LibLCM entities
    # with their FlexLibs/Flexicon wrappers and Flexicon with shared patterns),
    # so scanning one library in isolation would leave the others stale.

    # Refresh FlexLibs stable
    begin("flexlibs", "Refreshing FlexLibs index")
    if refresh_flexlibs_stable(flexlibs_path):
        any_refresh_succeeded = True
        record("flexlibs", "Refreshing FlexLibs index", "ok")
    else:
        success = False
        record("flexlibs", "Refreshing FlexLibs index", "failed")

    # Refresh Flexicon
    begin("flexicon", "Refreshing Flexicon index")
    if refresh_flexicon(flexicon_path):
        any_refresh_succeeded = True
        record("flexicon", "Refreshing Flexicon index", "ok")
    else:
        success = False
        record("flexicon", "Refreshing Flexicon index", "failed")

    # Refresh LibLCM (best-effort). Reflection extraction needs pythonnet +
    # FieldWorks DLLs; on machines without them (e.g. runtime/wheel installs)
    # we skip the scan and keep the existing index rather than failing.
    liblcm_refreshed = False
    if liblcm_scannable(dll_path):
        begin("liblcm", "Refreshing LibLCM index")
        if refresh_liblcm(dll_path):
            any_refresh_succeeded = True
            liblcm_refreshed = True
            record("liblcm", "Refreshing LibLCM index", "ok")
        else:
            success = False
            record("liblcm", "Refreshing LibLCM index", "failed")
    else:
        print("\n[WARN] Skipping LibLCM scan: FieldWorks DLLs / pythonnet not "
              "available on this machine.")
        print("       Keeping the existing LibLCM index; enrichment still "
              "annotates it.")
        begin("liblcm", "Refreshing LibLCM index")
        record("liblcm", "Refreshing LibLCM index", "skipped",
               "FieldWorks DLLs / pythonnet not available on this machine; "
               "existing LibLCM index kept")

    # Semantic categorization -- part of the LibLCM scan's own sequence in
    # the CLI (it annotates the file the scan just wrote), so it only runs
    # when that scan succeeded.
    begin("categorization", "Applying semantic categorization to LibLCM")
    if not liblcm_refreshed:
        record("categorization", "Applying semantic categorization to LibLCM",
               "skipped", "LibLCM index was not refreshed")
    elif skip_categorization:
        record("categorization", "Applying semantic categorization to LibLCM",
               "skipped", "Skipped via skip_categorization")
    elif apply_categorization():
        record("categorization", "Applying semantic categorization to LibLCM", "ok")
    else:
        success = False
        record("categorization", "Applying semantic categorization to LibLCM", "failed")

    # Post-processing steps - reverse mapping, navigation graph, and pattern
    # extraction. These cross-link the just-scanned libraries: the reverse
    # mapping writes python_wrappers onto LibLCM entities and pattern extraction
    # writes common_patterns onto Flexicon entities. They always run after the
    # scans (only --skip-postprocess suppresses them) so the raw extraction
    # output never ships without its cross-references.
    postprocess_steps = [
        ("reverse_mapping", "Building reverse mapping (LibLCM -> FlexLibs)",
         run_postprocess_reverse_mapping),
        ("navigation_graph", "Building navigation graph",
         run_postprocess_navigation_graph),
        ("patterns", "Extracting common patterns",
         run_postprocess_patterns),
        ("casting_index", "Building casting index (pythonnet interface casting)",
         run_postprocess_casting_index),
        # Annotate element types (issue #121) -- needs the casting index
        # built just above it in this list.
        ("element_types", "Annotating element types (collection casting hints)",
         run_postprocess_element_types),
        # GetAll collection contracts (issue #124) -- flexicon index only.
        ("getall_contract", "Annotating GetAll collection contracts",
         run_postprocess_getall_contract),
    ]
    if not skip_postprocess:
        print("\n" + "-" * 40)
        print("Post-processing...")
        print("-" * 40)

    for step_key, description, step_fn in postprocess_steps:
        begin(step_key, description)
        if skip_postprocess:
            record(step_key, description, "skipped",
                   "Skipped via skip_postprocess")
        elif step_fn():
            record(step_key, description, "ok")
        else:
            success = False
            record(step_key, description, "failed")

    # Archive old versions - runs after ANY successful refresh (full or
    # targeted/partial), so superseded versions are pruned regardless of
    # which --*-only flag was used. Guarded so it runs exactly once and
    # only when at least one refresh actually succeeded.
    begin("archive", "Archiving old API versions")
    if not any_refresh_succeeded:
        record("archive", "Archiving old API versions", "skipped",
               "No library refresh succeeded")
    elif run_archive_old_versions():
        record("archive", "Archiving old API versions", "ok")
    else:
        success = False
        record("archive", "Archiving old API versions", "failed")

    return {
        "success": success,
        "any_refresh_succeeded": any_refresh_succeeded,
        "steps": steps,
    }


#: Number of steps in the run_refresh plan (3 library scans + categorization
#: + 6 post-processors + archive). Fixed so progress totals never move.
_REFRESH_STEP_TOTAL = 11


def main():
    parser = argparse.ArgumentParser(
        description="Refresh FlexTools MCP API indexes"
    )
    parser.add_argument(
        "--flexicon-path",
        default=None,
        help="Path to Flexicon repository (fallback; installed package is always preferred)"
    )
    parser.add_argument(
        "--flexlibs-path",
        default=None,
        help="Path to FlexLibs stable repository (fallback; installed package is always preferred)"
    )
    parser.add_argument(
        "--dll-path",
        help="Path to FieldWorks DLLs (auto-detected if not specified)"
    )
    parser.add_argument(
        "--skip-categorization",
        action="store_true",
        help="Skip semantic categorization step"
    )
    parser.add_argument(
        "--skip-postprocess",
        action="store_true",
        help="Skip post-processing (reverse mapping, navigation graph, patterns)"
    )

    args = parser.parse_args()

    print("=" * 60)
    print("FlexTools MCP Index Refresh")
    print(f"Started: {datetime.now().isoformat()}")
    print("=" * 60)

    result = run_refresh(
        flexicon_path=args.flexicon_path,
        flexlibs_path=args.flexlibs_path,
        dll_path=args.dll_path,
        skip_categorization=args.skip_categorization,
        skip_postprocess=args.skip_postprocess,
    )

    print("\n" + "=" * 60)
    if result["success"]:
        print("[OK] All indexes refreshed successfully")
    else:
        print("[WARN] Some indexes failed to refresh")
    print(f"Completed: {datetime.now().isoformat()}")
    print("=" * 60)

    return 0 if result["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
