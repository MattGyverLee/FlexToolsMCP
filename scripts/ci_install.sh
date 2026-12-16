#!/usr/bin/env bash
# Install the package and dev dependencies for CI.
#
# main may require a pyflexicon version that is not released yet. When PyPI
# cannot satisfy the floor, use flexicon's main branch instead. Release tags
# never do: a tag whose dependencies are not on PyPI must fail, not ship.
set -e

pip install -e ".[dev]" && exit 0
if [[ "$GITHUB_REF" == refs/tags/* ]]; then exit 1; fi

echo "::warning::pyflexicon floor not satisfiable from PyPI; using flexicon main"
pip install "pyflexicon @ git+https://github.com/MattGyverLee/flexicon@main"
pip install -e ".[dev]"
