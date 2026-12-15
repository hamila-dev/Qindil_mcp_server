import json

import pytest

from qindil_mcp_server.audit import AuditEvent, LogAuditSink
from qindil_mcp_server.logging import configure_logging
from qindil_mcp_server.observability import setup_tracing


def test_audit_line_is_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json=True)
    LogAuditSink().write(AuditEvent("m", "app", "get_my_card", "ok", 0, 12))
    line = json.loads(capsys.readouterr().out)
    assert (line["event"], line["tool"], line["outcome"]) == ("tool_call", "get_my_card", "ok")


def test_tracing_is_off_by_default_and_on_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    assert setup_tracing("test") is False
    providers: list[object] = []
    monkeypatch.setattr("opentelemetry.trace.set_tracer_provider", providers.append)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")
    assert setup_tracing("test") is True
    assert len(providers) == 1
