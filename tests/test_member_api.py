"""The HTTP client against the contract in docs/MEMBER-API.md."""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from qindil_mcp_server.backend.http import HttpBackend
from qindil_mcp_server.errors import InvalidInput, NotFound, Unavailable

pytestmark = pytest.mark.anyio

CONTACT = {
    "id": "k1",
    "name": "Sami",
    "tags": ["tech"],
    "met_at_event_id": "e1",
    "met_on": "2026-12-01",
    "followed_up": False,
    "internal_score": 7,
}
EVENT = {"id": "e1", "name": "Meetup", "date": "2026-12-01", "contacts": [CONTACT]}
ANSWERS: dict[tuple[str, str], Any] = {
    ("GET", "/v1/me"): {"plan": "paid"},
    ("GET", "/v1/me/connected-apps/https%3A%2F%2Fapp%2Eexample%2Fid"): {
        "scopes": ["contacts:read"],
        "revoked": False,
    },
    ("GET", "/v1/me/card"): {"title": "CTO", "bio": None, "links": []},
    ("PATCH", "/v1/me/card"): {"title": "CEO"},
    ("GET", "/v1/me/contacts"): [CONTACT],
    ("GET", "/v1/me/contacts/k1"): CONTACT,
    ("GET", "/v1/me/connections"): [CONTACT],
    ("POST", "/v1/me/contacts/k1/notes"): CONTACT,
    ("GET", "/v1/me/events"): [EVENT],
    ("GET", "/v1/me/events/e1"): EVENT,
    ("POST", "/v1/me/followups"): {"id": "f1", "status": "waiting_for_member_approval"},
}

type Handler = Callable[[httpx2.Request], httpx2.Response]


def backend(handler: Handler) -> HttpBackend:
    transport = httpx2.MockTransport(handler)
    return HttpBackend("https://api.example/v1/", "tok", transport=transport, retry_delay=0)


async def test_all_eleven_endpoints() -> None:
    seen: list[httpx2.Request] = []

    def product(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        path = request.url.raw_path.decode().split("?")[0]
        return httpx2.Response(200, json=ANSWERS[(request.method, path)])

    api = backend(product)
    assert (await api.get_member("m")).plan == "paid"
    assert (await api.get_grants("m", "https://app.example/id")).scopes == {"contacts:read"}
    assert (await api.get_card("m")).title == "CTO"
    assert (await api.update_card("m", {"title": "CEO"})).title == "CEO"
    (found,) = await api.search_contacts("m", query="sa", event_id=None, tag=None, limit=5)
    assert found.name == "Sami"
    assert not hasattr(found, "internal_score")
    assert (await api.get_contact("m", "k1")).id == "k1"
    assert len(await api.recent_connections("m", days=7, limit=5)) == 1
    assert (await api.add_contact_note("m", "k1", note="hi", tags=[])).id == "k1"
    assert len(await api.list_events("m", query=None, limit=5)) == 1
    assert (await api.get_event("m", "e1")).contacts[0].id == "k1"
    receipt = await api.request_followup(
        "m", "k1", message_hint=None, send_after_days=2, idempotency_key="key"
    )
    assert receipt.status == "waiting_for_member_approval"
    await api.close()

    assert len({(r.method, r.url.path) for r in seen}) == len(ANSWERS) == 11
    assert all(r.headers["authorization"] == "Bearer tok" for r in seen)
    assert all(r.headers["x-acting-member"] == "m" for r in seen)
    assert dict(seen[4].url.params) == {"q": "sa", "limit": "5"}
    assert seen[-1].headers["idempotency-key"] == "key"
    assert json.loads(seen[-1].content)["contact_id"] == "k1"


async def test_an_id_cannot_climb_the_path() -> None:
    paths: list[str] = []

    def product(request: httpx2.Request) -> httpx2.Response:
        paths.append(request.url.raw_path.decode())
        return httpx2.Response(404)

    for evil in ("../../admin", "..", "a/b", "x?y=1#z"):
        with pytest.raises(NotFound):
            await backend(product).get_contact("m", evil)
    assert all(p.startswith("/v1/me/contacts/") and p.count("/") == 4 for p in paths)
    assert not any("?" in p or ".." in p for p in paths)


@pytest.mark.parametrize("failure", [503, httpx2.ConnectError("x"), httpx2.ReadTimeout("x")])
async def test_reads_are_retried_and_writes_are_not(failure: int | Exception) -> None:
    calls: list[str] = []

    def product(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.method)
        if len(calls) < 3:
            if isinstance(failure, Exception):
                raise failure
            return httpx2.Response(failure)
        return httpx2.Response(200, json={"plan": "free"})

    assert (await backend(product).get_member("m")).plan == "free"
    assert calls == ["GET"] * 3
    calls.clear()
    with pytest.raises(Unavailable):
        await backend(product).update_card("m", {"title": "x"})
    assert calls == ["PATCH"]


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (httpx2.Response(404), NotFound),
        (httpx2.Response(422), InvalidInput),
        (httpx2.Response(401), Unavailable),
        (httpx2.Response(500, text="Traceback: secret"), Unavailable),
        (httpx2.Response(302, headers={"location": "https://evil.example"}), Unavailable),
        (httpx2.Response(200, text="<html>"), Unavailable),
        (httpx2.Response(200, json={"scopes": "all"}), Unavailable),
        (httpx2.Response(200, json={}), Unavailable),
    ],
)
async def test_bad_answers_become_safe_errors(
    answer: httpx2.Response, error: type[Exception]
) -> None:
    with pytest.raises(error) as caught:
        await backend(lambda _: answer).get_grants("m", "app")
    assert "secret" not in str(caught.value)
