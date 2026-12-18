"""The discovery log note reads stateless mode from the HostProbe (ADR-0001).

`_log_discovery_gate_notes` once called `should_skip_discovery_gates` without
`stateless=`, so its "zero prior discovery" line followed the environment while
the gates followed the host. The two must agree on the skip decision.
"""
from types import SimpleNamespace


from flextoolsmcp.server import kernel
from flextoolsmcp.server.handlers import execution as execution_mod
from flextoolsmcp.server.session import SessionState
from preflight_pin_support import install_host

_ZERO_DISCOVERY = "zero prior discovery"


def _notes(monkeypatch, host_stateless: bool):
    monkeypatch.delenv("FLEXTOOLS_STATELESS", raising=False)
    assert kernel.is_stateless_client_mode() is False  # the environment says "not stateless"
    host = install_host(monkeypatch, stateless=host_stateless)
    records = []

    class _Log:
        def info(self, msg):
            records.append(msg)

        warning = info

    monkeypatch.setattr(execution_mod, "get_operations_logger", lambda: _Log())
    request = SimpleNamespace(skip_api_check=False, provenance_existing=False,
                              provenance_assessment=None)
    execution_mod._log_discovery_gate_notes(
        request, {"source": "authored"}, SessionState(), write_enabled=False,
        stateless=execution_mod._host_factory().stateless_mode())
    skipped = kernel.should_skip_discovery_gates(
        skip_api_check=False, provenance_existing=False, stateless=host.stateless_mode())
    return skipped, records


def test_host_stateless_log_note_matches_the_gates_skip_decision(monkeypatch):
    skipped, records = _notes(monkeypatch, host_stateless=True)
    assert skipped is True
    assert not any(_ZERO_DISCOVERY in r for r in records), records


def test_host_not_stateless_still_logs_the_deferral(monkeypatch):
    skipped, records = _notes(monkeypatch, host_stateless=False)
    assert skipped is False
    assert any(_ZERO_DISCOVERY in r for r in records), records


def test_existing_source_log_uses_request_provenance_not_args_source(monkeypatch):
    """#497: discovery audit lines follow PreflightRequest, not args['source']."""
    monkeypatch.delenv("FLEXTOOLS_STATELESS", raising=False)
    records = []

    class _Log:
        def info(self, msg):
            records.append(msg)

        warning = info

    monkeypatch.setattr(execution_mod, "get_operations_logger", lambda: _Log())
    request = execution_mod.PreflightRequest(
        code="x = 1",
        write_enabled=False,
        api_mode="flexicon",
        provenance_existing=True,
    )
    execution_mod._log_discovery_gate_notes(
        request,
        {"source": "authored"},
        SessionState(),
        write_enabled=False,
        stateless=False,
    )
    assert any("source='existing'" in r and "skipping api_discovery" in r for r in records), records
