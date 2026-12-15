"""Puts the parts together. Run: uvicorn --factory qindil_mcp_server.main:create_app"""

import re
import uuid

import structlog
from fastmcp.server.auth import AuthProvider
from redis.asyncio import Redis
from starlette.applications import Starlette
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware import Middleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .audit import LogAuditSink
from .backend import Backend
from .config import Policy, Settings
from .limits import Counter, Limits, MemoryCounter, RedisCounter
from .logging import configure_logging, get_logger
from .masking import build_masker
from .observability import setup_tracing
from .server import build_server
from .service import QindilService

MAX_BODY_BYTES = 256 * 1024
SAFE_REQUEST_ID = re.compile(r"[\w-]{1,64}", re.ASCII)

# Local sign-in only. Settings refuse it in production.
DEV_TOKENS = {
    "dev-token-member-a": {"client_id": "dev-client", "sub": "member_a", "scopes": []},
    "dev-token-member-b": {"client_id": "dev-client", "sub": "member_b", "scopes": []},
}


class RequestId:
    """Put one id on every log line and on the response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        sent = Headers(scope=scope).get("x-request-id", "")
        request_id = sent if SAFE_REQUEST_ID.fullmatch(sent) else uuid.uuid4().hex

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["x-request-id"] = request_id
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            await self.app(scope, receive, send_with_id)


def build_auth(settings: Settings) -> AuthProvider:
    if settings.auth_mode == "authkit" and settings.authkit_domain:
        from fastmcp.server.auth.providers.workos import AuthKitProvider

        # Checks signature, issuer, expiry, and that the token is for this server.
        return AuthKitProvider(
            authkit_domain=settings.authkit_domain,
            base_url=settings.base_url,
            resource_name="Qindil",
        )
    from fastmcp.server.auth.providers.jwt import StaticTokenVerifier

    return StaticTokenVerifier(tokens=DEV_TOKENS)


def build_backend(settings: Settings) -> Backend:
    if settings.backend == "http" and settings.backend_url and settings.backend_service_token:
        from .backend.http import HttpBackend

        return HttpBackend(
            settings.backend_url,
            settings.backend_service_token.get_secret_value(),
            settings.backend_timeout_seconds,
        )
    from .backend.demo import DemoBackend

    return DemoBackend()


def build_counter(settings: Settings) -> Counter:
    if not settings.redis_url:
        return MemoryCounter()
    url = settings.redis_url.get_secret_value()
    return RedisCounter(Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2))


def build_service(settings: Settings) -> QindilService:
    policy = Policy.load(settings.policy_file)
    return QindilService(
        backend=build_backend(settings),
        policy=policy,
        limits=Limits(policy, build_counter(settings)),
        masker=build_masker(policy, settings.pii_model_id),
        ref_secret=settings.ref_secret.get_secret_value(),
        audit=LogAuditSink(),
    )


def create_app(settings: Settings | None = None, service: QindilService | None = None) -> Starlette:
    settings = settings or Settings()
    configure_logging(settings.log_level, json=settings.log_json)
    log = get_logger(__name__)
    tracing = setup_tracing("qindil-mcp-server")
    if settings.auth_mode == "dev":
        log.warning("dev_sign_in", note="Static test tokens. Local use only.")
    mcp = build_server(
        service or build_service(settings), build_auth(settings), settings.member_claim
    )
    log.info("configured", environment=settings.environment, tracing=tracing)
    return mcp.http_app(
        path="/mcp",
        stateless_http=True,  # any instance can answer any request
        json_response=True,
        middleware=[Middleware(RequestId)],
        host_origin_protection=True,
        allowed_hosts=[settings.host],
        allowed_origins=settings.allowed_origins,
        max_request_body_size=MAX_BODY_BYTES,
    )
