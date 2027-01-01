#!/usr/bin/env bash
# Bootstrap flextools-mcp on Cursor Cloud Agents (Linux sandboxes without uv/uvx).
#
# Main may require a pyflexicon version not yet on PyPI. When the first editable
# install fails, pull flexicon from GitHub main (same fallback as ci_install.sh,
# without the release-tag hard stop).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON:-python3}"
PIP=("$PY" -m pip)

"${PIP[@]}" install -e ".[dev]" && exit 0

echo "pyflexicon floor not satisfiable from PyPI; using flexicon main" >&2
"${PIP[@]}" install "pyflexicon @ git+https://github.com/MattGyverLee/flexicon@main"
"${PIP[@]}" install -e ".[dev]"