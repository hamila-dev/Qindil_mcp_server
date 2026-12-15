"""HTTP client for the product's member API.

Qindil signs in with a service token and names the member it acts for in
X-Acting-Member. Only reads are retried.
"""

from typing import Any
from urllib.parse import quote

import anyio
import httpx2
from pydantic import TypeAdapter, ValidationError

from ..errors import InvalidInput, NotFound, Unavailable
from ..logging import get_logger
from .base import Card, Contact, Event, EventDetail, FollowupReceipt, Grants, Member

READ_ATTEMPTS = 3
RETRY_STATUS = frozenset({502, 503, 504})
log = get_logger(__name__)


def _segment(value: str) -> str:
    """One path segment. Dots are escaped too, so an id can never climb the path."""
    return quote(value, safe="").replace(".", "%2E")


class HttpBackend:
    def __init__(
        self,
        base_url: str,
        service_token: str,
        timeout: float = 10,
        transport: httpx2.AsyncBaseTransport | None = None,
        retry_delay: float = 0.2,
    ) -> None:
        self._client = httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={"Authorization": f"Bearer {service_token}", "Accept": "application/json"},
        )
        self._retry_delay = retry_delay

    async def close(self) -> None:
        await self._client.aclose()

    async def _send(
        self, member_id: str, method: str, path: str, headers: dict[str, str], **kwargs: Any
    ) -> httpx2.Response:
        attempts = READ_ATTEMPTS if method == "GET" else 1
        for attempt in range(1, attempts + 1):
            try:
                response = await self._client.request(
                    method, path, headers={"X-Acting-Member": member_id, **headers}, **kwargs
                )
            except httpx2.TransportError as exc:
                log.warning("backend_unreachable", attempt=attempt, error=type(exc).__name__)
            else:
                if response.status_code not in RETRY_STATUS:
                    return response
                log.warning("backend_busy", attempt=attempt, status=response.status_code)
            if attempt < attempts:
                await anyio.sleep(self._retry_delay * attempt)
        raise Unavailable("The service is not reachable right now. Try again in a few minutes.")

    async def _call[T](
        self,
        shape: type[T],
        member_id: str,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> T:
        response = await self._send(member_id, method, path, headers or {}, **kwargs)
        status = response.status_code
        if status == 404:
            raise NotFound("Not found in your account.")
        if status in {400, 422}:
            raise InvalidInput("The product did not accept these values.")
        if not response.is_success:
            log.error("backend_refused", method=method, status=status)
            raise Unavailable("Something went wrong on our side. Try again later.")
        try:
            return TypeAdapter(shape).validate_json(response.content)
        except ValidationError as exc:
            # Only field names: the values are members' data.
            fields = sorted({".".join(map(str, e["loc"])) for e in exc.errors()})
            log.error("backend_contract_broken", method=method, fields=fields)
            raise Unavailable("Something went wrong on our side. Try again later.") from None

    async def get_member(self, member_id: str) -> Member:
        return await self._call(Member, member_id, "GET", "/me")

    async def get_grants(self, member_id: str, client_id: str) -> Grants:
        path = f"/me/connected-apps/{_segment(client_id)}"
        return await self._call(Grants, member_id, "GET", path)

    async def get_card(self, member_id: str) -> Card:
        return await self._call(Card, member_id, "GET", "/me/card")

    async def update_card(self, member_id: str, changes: dict[str, Any]) -> Card:
        return await self._call(Card, member_id, "PATCH", "/me/card", json=changes)

    async def search_contacts(
        self,
        member_id: str,
        *,
        query: str | None,
        event_id: str | None,
        tag: str | None,
        limit: int,
    ) -> list[Contact]:
        wanted = {"q": query, "event_id": event_id, "tag": tag, "limit": limit}
        params = {k: v for k, v in wanted.items() if v is not None}
        return await self._call(list[Contact], member_id, "GET", "/me/contacts", params=params)

    async def get_contact(self, member_id: str, contact_id: str) -> Contact:
        path = f"/me/contacts/{_segment(contact_id)}"
        return await self._call(Contact, member_id, "GET", path)

    async def recent_connections(self, member_id: str, *, days: int, limit: int) -> list[Contact]:
        params = {"days": days, "limit": limit}
        return await self._call(list[Contact], member_id, "GET", "/me/connections", params=params)

    async def add_contact_note(
        self, member_id: str, contact_id: str, *, note: str | None, tags: list[str]
    ) -> Contact:
        path = f"/me/contacts/{_segment(contact_id)}/notes"
        return await self._call(Contact, member_id, "POST", path, json={"note": note, "tags": tags})

    async def list_events(self, member_id: str, *, query: str | None, limit: int) -> list[Event]:
        params = {"limit": limit} | ({"q": query} if query else {})
        return await self._call(list[Event], member_id, "GET", "/me/events", params=params)

    async def get_event(self, member_id: str, event_id: str) -> EventDetail:
        return await self._call(EventDetail, member_id, "GET", f"/me/events/{_segment(event_id)}")

    async def request_followup(
        self,
        member_id: str,
        contact_id: str,
        *,
        message_hint: str | None,
        send_after_days: int,
        idempotency_key: str,
    ) -> FollowupReceipt:
        body = {
            "contact_id": contact_id,
            "message_hint": message_hint,
            "send_after_days": send_after_days,
        }
        return await self._call(
            FollowupReceipt,
            member_id,
            "POST",
            "/me/followups",
            headers={"Idempotency-Key": idempotency_key},
            json=body,
        )
