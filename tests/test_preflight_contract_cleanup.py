#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Contract-step pins for the shared preflight module (arch-deepening 1b/7, #491).

- The handler's host seam (`_host_factory`) and the request-level auto-fix switch.
- The read-only hvo / raw-AddCustomField advisories keep run_module's prior
  wording (text copied from the pre-#488 handler, git 3d74da3^), end to end.
- `_effective_auto_fix`: a write run never auto-fixes, asserted on the
  PreflightRequest the handler builds (preflight() has its own second guard,
  so an end-to-end verdict alone would not notice the factory regressing).
"""


import json

import pytest

from flextoolsmcp.server.handlers import execution as execution_mod
from flextoolsmcp.server.preflight import LiveHost
from preflight_pin_support import (
    ACF_MODULE,
    HVO_MODULE,
    PinIndex,
    install_env,
    install_host,
    parse,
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


class TestHostSeam:
    """The handler's one injection seam for the host (`_host_factory`): live
    by default, a `StaticHost` in tests, nothing global patched."""

    def test_production_default_is_the_live_host(self):
        assert execution_mod._host_factory is LiveHost
        assert isinstance(execution_mod._preflight_env(None).host, LiveHost)

    def test_an_injected_unhealthy_host_rejects_through_the_handler(
        self, monkeypatch, tmp_path
    ):
        install_env(monkeypatch, tmp_path)
        install_host(monkeypatch, healthy=False, health_errors=("fake host down",))
        data = parse(run_module("report.Info('x')" + chr(10), skip_module_check=True))
        assert data["error_code"] == "server_state_error", data
        assert "fake host down" in json.dumps(data)

    def test_an_injected_host_steers_validate_only_too(self, monkeypatch, tmp_path):
        install_env(monkeypatch, tmp_path)
        install_host(monkeypatch, healthy=False, health_errors=("fake host down",))
        data = parse(run_module("report.Info('x')" + chr(10), validate_only=True,
                                skip_module_check=True))
        gate = {c["gate"]: c for c in data["checks"]}["server_state"]
        assert gate["passed"] is False

    def test_the_stateless_read_comes_from_the_host(self, monkeypatch, tmp_path):
        install_env(monkeypatch, tmp_path)
        install_host(monkeypatch, stateless=True)
        assert execution_mod._preflight_env(None).host.stateless_mode() is True


class TestAutoFixSwitchIsTheRequests:
    """`auto_fix` is decided from the call's argument (else the config
    default) and handed to preflight in the request: tests set the argument,
    they never patch `config_get`."""

    @pytest.mark.parametrize("arg", [True, False])
    def test_the_call_argument_wins_over_the_config_default(self, arg):
        request = execution_mod._build_preflight_request(
            {"auto_fix": arg}, code="x = 1" + chr(10), write_enabled=False,
            api_mode="flexicon", auto_fix=True)
        assert request.auto_fix is arg

    def test_a_write_run_is_never_auto_fixed(self):
        request = execution_mod._build_preflight_request(
            {"auto_fix": True}, code="x = 1" + chr(10), write_enabled=True,
            api_mode="flexicon", auto_fix=True)
        assert request.auto_fix is False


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
