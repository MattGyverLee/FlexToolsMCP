#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: parse/common _refusal_from_row resolver import must chain failures (#1006)."""

from pathlib import Path

import pytest

from flextoolsmcp.server.handlers.parse import common as parse_common


def test_refusal_from_row_source_has_dual_mode_resolver_import():
    text = Path(parse_common.__file__).read_text(encoding="utf-8")
    start = text.index("def _refusal_from_row(")
    end = text.index("\n\n\n", start)
    block = text[start:end]
    assert "from ...parse.resolver import Resolution, refusal_detail" in block
    assert "except (ImportError, ValueError) as _dual_first_exc:" in block
    assert "from server.parse.resolver import Resolution, refusal_detail" in block
    assert "raise _dual_second_exc from _dual_first_exc" in block


def test_dual_import_chains_valueerror_like_importerror():
    def _harness(primary, fallback):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return fallback()
            except (ImportError, ValueError) as second_exc:
                raise second_exc from first_exc

    with pytest.raises(ImportError) as excinfo:
        _harness(
            lambda: (_ for _ in ()).throw(ValueError("package tier")),
            lambda: (_ for _ in ()).throw(ImportError("script tier")),
        )
    assert excinfo.value.__cause__ is not None
    assert "package tier" in str(excinfo.value.__cause__)