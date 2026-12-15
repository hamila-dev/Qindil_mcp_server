"""The HTTP surface: sign-in, discovery, guards and health."""

import time
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack
from typing import Any

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.jwt import JWTVerifier

from qindil_mcp_server import main
from qindil_mcp_server.config import Settings
from qindil_mcp_server.errors import PermissionDenied
from qindil_mcp_server.identity import caller_from_token

from .conftest import MEMBER_A, World

pytestmark = pytest.mark.anyio

HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
ISSUER = "https://login.example"
PUBLIC = "https://mcp.example"


async def test_no_token_no_access(world: World) -> None:
    async with world.http() as http:
        for auth in ({}, {"authorization": "Bearer wrong"}):
            r = await http.post("/mcp", headers=HEADERS | auth, json=LIST_TOOLS)
            assert r.status_code == 401
            assert "www-authenticate" in r.headers
        in_url = await http.post(f"/mcp?access_token={MEMBER_A}", headers=HEADERS, json=LIST_TOOLS)
        assert in_url.status_code == 401


async def test_foreign_host_and_origin_are_refused(world: World) -> None:
    auth = HEADERS | {"authorization": f"Bearer {MEMBER_A}"}
    async with world.http() as http:
        host = await http.post("/mcp", headers=auth | {"host": "evil.example"}, json=LIST_TOOLS)
        origin = await http.post(
            "/mcp", headers=auth | {"origin": "https://evil.example"}, json=LIST_TOOLS
        )
    assert host.status_code == 421
    assert origin.status_code == 403


async def test_huge_body_is_refused(world: World) -> None:
    auth = HEADERS | {"authorization": f"Bearer {MEMBER_A}"}
    async with world.http() as http:
        r = await http.post("/mcp", headers=auth, content=b"x" * (main.MAX_BODY_BYTES + 1))
    assert r.status_code == 413


async def test_health_ready_and_request_id(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    async with world.http() as http:
        r = await http.get("/health", headers={"x-request-id": "abc-123"})
        assert (r.status_code, r.headers["x-request-id"]) == (200, "abc-123")
        forged = await http.get("/health", headers={"x-request-id": 'a" injected=1'})
        assert len(forged.headers["x-request-id"]) == 32
        assert (await http.get("/ready")).status_code == 200

        async def down() -> None:
            raise ConnectionError

        monkeypatch.setattr(world.counter, "ping", down)
        assert (await http.get("/ready")).status_code == 503


# ------------------------------------------------- real tokens, as in production


class Production:
    """The production sign-in path, with our own key in place of the provider's."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = self.key.public_key()

        async def our_key(_self: JWTVerifier, _token: str) -> Any:
            return public

        monkeypatch.setattr(JWTVerifier, "_get_verification_key", our_key)
        self.world = World()
        settings = Settings(auth_mode="authkit", authkit_domain=ISSUER, base_url=PUBLIC)
        self.world.app = main.create_app(settings, self.world.service)

    def token(self, key: rsa.RSAPrivateKey | None = None, **changes: Any) -> str:
        claims = {
            "iss": ISSUER,
            "aud": f"{PUBLIC}/mcp",
            "sub": "member_a",
            "client_id": "some-ai-app",
            "exp": int(time.time()) + 300,
        } | changes
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, key or self.key, algorithm="RS256")

    async def post(self, token: str, body: dict[str, Any] = LIST_TOOLS) -> httpx2.Response:
        async with self.world.http(base_url=PUBLIC) as http:
            return await http.post(
                "/mcp", headers=HEADERS | {"authorization": f"Bearer {token}"}, json=body
            )


@pytest.fixture
async def production(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[Production]:
    p = Production(monkeypatch)
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(p.world.app.router.lifespan_context(p.world.app))
        yield p


async def test_discovery_points_to_the_sign_in_provider(production: Production) -> None:
    async with production.world.http(base_url=PUBLIC) as http:
        refused = await http.post("/mcp", headers=HEADERS, json=LIST_TOOLS)
        assert (
            f"{PUBLIC}/.well-known/oauth-protected-resource/mcp"
            in (refused.headers["www-authenticate"])
        )
        found = (await http.get("/.well-known/oauth-protected-resource/mcp")).json()
    assert found["resource"] == f"{PUBLIC}/mcp"
    assert [s.rstrip("/") for s in found["authorization_servers"]] == [ISSUER]


async def test_a_good_token_works(production: Production) -> None:
    assert (await production.post(production.token())).status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": "https://other.example/mcp"},
        {"aud": None},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 3600},
    ],
    ids=["other-audience", "no-audience", "other-issuer", "expired"],
)
async def test_bad_tokens_are_refused(production: Production, changes: dict[str, Any]) -> None:
    assert (await production.post(production.token(**changes))).status_code == 401


async def test_forged_tokens_are_refused(production: Production) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert (await production.post(production.token(key=other))).status_code == 401
    unsigned = jwt.encode({"iss": ISSUER, "sub": "member_a"}, "", algorithm="none")
    assert (await production.post(unsigned)).status_code == 401
    assert (await production.post(MEMBER_A)).status_code == 401


def make_token(**claims: Any) -> AccessToken:
    return AccessToken(token="t", client_id="fallback", scopes=["contacts:read"], claims=claims)


def test_identity_comes_from_claims() -> None:
    caller = caller_from_token(make_token(sub="m1", azp="app"))
    assert (caller.member_id, caller.client_id) == ("m1", "app")
    mapped = caller_from_token(make_token(sub="idp-user", member="m1", client_id="app"), "member")
    assert mapped.member_id == "m1"


@pytest.mark.parametrize("claims", [{}, {"sub": "m1"}, {"client_id": "app"}, {"sub": " "}])
def test_incomplete_tokens_have_no_identity(claims: dict[str, str]) -> None:
    with pytest.raises(PermissionDenied):
        caller_from_token(make_token(**claims))
    with pytest.raises(PermissionDenied):
        caller_from_token(None)
