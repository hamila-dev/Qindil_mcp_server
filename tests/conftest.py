"""Shared fixtures. Tests never read a local .env file."""

from collections.abc import AsyncGenerator, Callable
from contextlib import AsyncExitStack
from typing import Any

import httpx2
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from starlette.applications import Starlette

from qindil_mcp_server.audit import AuditEvent
from qindil_mcp_server.backend import Grants
from qindil_mcp_server.backend.demo import DemoBackend
from qindil_mcp_server.config import EXAMPLE_POLICY, Policy, Settings
from qindil_mcp_server.limits import Limits, MemoryCounter
from qindil_mcp_server.main import create_app
from qindil_mcp_server.masking import Masker
from qindil_mcp_server.service import QindilService

MEMBER_A = "dev-token-member-a"
MEMBER_B = "dev-token-member-b"
URL = "http://localhost:8000/mcp"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Settings, "model_config", Settings.model_config | {"env_file": None})
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)


class ListSink:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def write(self, event: AuditEvent) -> None:
        self.events.append(event)


class World:
    """A running server with demo data, plus handles to look inside it."""

    def __init__(self, **policy: Any) -> None:
        example = Policy.load(EXAMPLE_POLICY).model_dump()
        self.policy = Policy.model_validate(example | policy)
        self.backend = DemoBackend()
        self.audit = ListSink()
        self.counter = MemoryCounter()
        self.service = QindilService(
            backend=self.backend,
            policy=self.policy,
            limits=Limits(self.policy, self.counter),
            masker=Masker(self.policy),
            ref_secret="test-secret",
            audit=self.audit,
        )
        self.app: Starlette = create_app(Settings(), self.service)
        self._stack = AsyncExitStack()

    def allow(self, *scopes: str, member: str = "member_a", revoked: bool = False) -> None:
        grants = Grants(scopes=frozenset(scopes), revoked=revoked)
        self.backend.grants[(member, "dev-client")] = grants

    def http(self, **kwargs: Any) -> httpx2.AsyncClient:
        kwargs.setdefault("base_url", "http://localhost:8000")
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self.app), **kwargs)

    def client(self, token: str = MEMBER_A) -> Client[Any]:
        """A real MCP client that talks HTTP to the app."""

        def factory(
            headers: dict[str, str] | None = None,
            timeout: httpx2.Timeout | None = None,
            auth: httpx2.Auth | None = None,
            **other: Any,
        ) -> httpx2.AsyncClient:
            return self.http(headers=headers, timeout=timeout, auth=auth, **other)

        return Client(StreamableHttpTransport(URL, auth=token, httpx_client_factory=factory))

    async def call(self, tool: str, token: str = MEMBER_A, **arguments: Any) -> dict[str, Any]:
        async with self.client(token) as client:
            return (await client.call_tool(tool, arguments)).structured_content or {}

    async def __aenter__(self) -> "World":
        await self._stack.enter_async_context(self.app.router.lifespan_context(self.app))
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.aclose()


@pytest.fixture
async def world() -> AsyncGenerator[World]:
    async with World() as w:
        yield w


@pytest.fixture
def make_world() -> Callable[..., World]:
    return World
