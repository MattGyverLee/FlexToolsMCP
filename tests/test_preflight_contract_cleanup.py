#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Contract-step pins for the shared preflight module (arch-deepening 1b/7, #491).

- patch_preflight (tests/preflight_pin_support.py) refuses a name nothing reads.
- The read-only hvo / raw-AddCustomField advisories keep run_module's prior
  wording (text copied from the pre-#488 handler, git 3d74da3^), end to end.
- `_effective_auto_fix`: a write run never auto-fixes, asserted on the
  PreflightRequest the handler builds (preflight() has its own second guard,
  so an end-to-end verdict alone would not notice the factory regressing).
"""


import pytest

from flextoolsmcp.server.handlers import execution as execution_mod
from preflight_pin_support import (
    ACF_MODULE,
    HVO_MODULE,
    PinIndex,
    install_env,
    parse,
    patch_preflight,
    run_module,
)

# run_module's wording before #488 moved it into the shared module
# (handlers/execution.py at 3d74da3^, "Issue #103" / "Issue #70" blocks).
OLD_HVO_HEAD = (
    "[hvo stability] An integer literal is being passed to an "
    "hvo-accepting parameter. hvos are session-scoped -- liblcm "
    "renumbers them on every cache load, so a literal copied from a "
    "prior call's output may now resolve to a DIFFERENT object. "
    "Carry the GUID instead and re-resolve with "
    "project.Object(guid_str)."
)
OLD_ACF_HEAD = (
    "[raw AddCustomField] Raw IFwMetaDataCacheManaged.AddCustomField "
    "bypasses flexicon schema guards (issue #70). WRITE-enabled runs "
    "with this pattern are rejected at preflight."
)


class TestPatchPreflightIsStrict:
    def test_a_name_nothing_reads_is_refused(self, monkeypatch):
        # The pre-#491 underscore name, and a name no module has at all.
        with pytest.raises(AttributeError, match="steer nothing"):
            patch_preflight(monkeypatch, "_try_auto_fix_casting", lambda *a: None)
        with pytest.raises(AttributeError, match="steer nothing"):
            patch_preflight(monkeypatch, "no_such_detector", lambda *a: None)
        # The name exists on execution_mod but no run_module/preflight code
        # reads it: patching it must be refused, not silently accepted.
        assert hasattr(execution_mod, "_validate_api_mode")
        with pytest.raises(AttributeError, match="steer nothing"):
            patch_preflight(monkeypatch, "_validate_api_mode", lambda *a: None)

    def test_a_name_a_gate_reads_is_patched_where_it_is_read(self, monkeypatch):
        from flextoolsmcp.server.preflight import gates

        sentinel = lambda *a, **k: {}  # noqa: E731
        patch_preflight(monkeypatch, "detect_cud_operations", sentinel)
        assert gates.detect_cud_operations is sentinel


class TestAdvisoryWordingIsPinned:
    """Read-only run, real handler: the response's `warnings` carry the old
    handler's exact lines, one blank line after each block."""

    def _warnings(self, monkeypatch, tmp_path, code):
        install_env(monkeypatch, tmp_path)
        resp = run_module(code, write_enabled=False, skip_api_check=True,
                          skip_module_check=True, index=PinIndex())
        data = parse(resp)
        assert data.get("success") is True, data
        return data["warnings"]

    @staticmethod
    def _block(warnings, head):
        start = warnings.index(head)
        end = warnings.index("", start)
        return warnings[start:end + 1]

    def test_hvo_advisory(self, monkeypatch, tmp_path):
        block = self._block(self._warnings(monkeypatch, tmp_path, HVO_MODULE),
                            OLD_HVO_HEAD)
        # HVO_MODULE: `project.Foo.Bar(sense_or_hvo=12345)` is line 3.
        assert len(block) == 3 and block[0] == OLD_HVO_HEAD
        assert block[1].startswith("  line 3: ") and "12345" in block[1]
        assert block[2] == ""

    def test_raw_addcustomfield_advisory(self, monkeypatch, tmp_path):
        block = self._block(self._warnings(monkeypatch, tmp_path, ACF_MODULE),
                            OLD_ACF_HEAD)
        assert len(block) == 3 and block[0] == OLD_ACF_HEAD
        assert block[1].startswith("  line 4: ") and "AddCustomField" in block[1]
        assert block[2] == ""


class TestWriteRunNeverAutoFixes:
    """`_effective_auto_fix` through the real handler: spy on the request the
    handler hands to `preflight` (a name execution.py legitimately reads)."""

    CODE = "project.LexEntry.Create('x')\n"  # rejected at preflight either way

    def _requested_auto_fix(self, monkeypatch, tmp_path, *, write_enabled, auto_fix):
        install_env(monkeypatch, tmp_path)
        seen = []
        real = execution_mod.preflight

        def spy(request, env):
            seen.append(request)
            return real(request, env)

        monkeypatch.setattr(execution_mod, "preflight", spy)
        run_module(self.CODE, write_enabled=write_enabled, skip_api_check=True,
                   skip_module_check=True, index=PinIndex(),
                   extra={"auto_fix": auto_fix, "confirmed": True})
        assert len(seen) == 1
        return seen[0].auto_fix

    def test_write_run_asks_for_no_auto_fix_even_when_the_call_opts_in(
            self, monkeypatch, tmp_path):
        assert self._requested_auto_fix(
            monkeypatch, tmp_path, write_enabled=True, auto_fix=True) is False

    def test_read_only_run_honours_the_opt_in(self, monkeypatch, tmp_path):
        assert self._requested_auto_fix(
            monkeypatch, tmp_path, write_enabled=False, auto_fix=True) is True

    def test_read_only_run_honours_the_opt_out(self, monkeypatch, tmp_path):
        assert self._requested_auto_fix(
            monkeypatch, tmp_path, write_enabled=False, auto_fix=False) is False
