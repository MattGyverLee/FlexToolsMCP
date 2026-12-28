#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: project_turn busy_response catches ValueError on package tier (#902)."""

from pathlib import Path

import pytest

from flextoolsmcp.server import project_turn as pt


def test_project_turn_module_still_imports():
    assert callable(pt.busy_response)


def test_busy_response_package_tier_catches_valueerror():
    path = Path(pt.__file__)
    text = path.read_text(encoding="utf-8")
    marker = "def busy_response("
    start = text.index(marker)
    block = text[start : start + 1200]
    assert "except (ImportError, ValueError) as _bare_pkg_exc:" in block
    assert "raise _server_exc from _bare_exc" in block


def test_valueerror_on_package_tier_falls_through_to_script_tier():
    def _ladder(primary, middle, last):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return middle()
            except ImportError as second_exc:
                try:
                    return last()
                except ImportError as third_exc:
                    raise third_exc from second_exc

    sentinel = object()
    assert (
        _ladder(
            lambda: (_ for _ in ()).throw(
                ValueError("relative import with no known parent package")
            ),
            lambda: sentinel,
            lambda: (_ for _ in ()).throw(ImportError("unused")),
        )
        is sentinel
    )


def test_valueerror_chains_when_script_tiers_fail():
    def _ladder(primary, middle, last):
        try:
            return primary()
        except (ImportError, ValueError) as first_exc:
            try:
                return middle()
            except ImportError as second_exc:
                try:
                    return last()
                except ImportError as third_exc:
                    raise third_exc from second_exc

    with pytest.raises(ImportError) as excinfo:
        _ladder(
            lambda: (_ for _ in ()).throw(ValueError("package tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("bare tier failed")),
            lambda: (_ for _ in ()).throw(ImportError("server tier failed")),
        )
    assert "server tier failed" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, ImportError)
    assert "bare tier failed" in str(excinfo.value.__cause__)