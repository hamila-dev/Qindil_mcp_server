"""One log line per call: who, which AI app, which tool, and the outcome.

Argument values are never logged. Searches and notes are about other people.
"""

from dataclasses import asdict, dataclass
from typing import Protocol

from .logging import get_logger


@dataclass(frozen=True, slots=True)
class AuditEvent:
    member_id: str
    client_id: str
    tool: str
    outcome: str  # "ok", or the code of the error
    contacts_returned: int
    duration_ms: int


class AuditSink(Protocol):
    def write(self, event: AuditEvent) -> None: ...


class LogAuditSink:
    def __init__(self) -> None:
        self._log = get_logger("qindil.audit")

    def write(self, event: AuditEvent) -> None:
        self._log.info("tool_call", **asdict(event))
