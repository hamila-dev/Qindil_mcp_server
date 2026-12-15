"""The member API contract: the calls Qindil makes and the data it expects.

Every method takes the member id from the access token and must return only that
member's data. The product enforces this too, so a bug in Qindil still cannot
reach another member's rows. docs/MEMBER-API.md has the HTTP version.
"""

from datetime import date
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


class _Data(BaseModel):
    # Unknown fields are dropped, so a new field in the product never leaks out.
    model_config = ConfigDict(extra="ignore", frozen=True)


class Member(_Data):
    plan: str | None = None


class Grants(_Data):
    """What this member lets one AI app do, set under "Connected AI apps"."""

    scopes: frozenset[str]
    revoked: bool


class Card(_Data):
    title: str | None = None
    bio: str | None = None
    links: list[str] = []


class Contact(_Data):
    id: str = Field(min_length=1)
    name: str
    title: str | None = None
    company: str | None = None
    tags: list[str] = []
    met_at_event_id: str | None = None
    met_on: date | None = None
    followed_up: bool = False
    # True when this person does not want to appear in other members' AI apps.
    ai_opt_out: bool = False
    # Only in the detail view:
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    bio: str | None = None
    notes: list[str] = []


class Event(_Data):
    id: str = Field(min_length=1)
    name: str
    date: date
    city: str | None = None
    description: str | None = None


class EventDetail(Event):
    contacts: list[Contact] = []


class FollowupReceipt(_Data):
    id: str
    status: str


class Backend(Protocol):
    async def get_member(self, member_id: str) -> Member: ...
    async def get_grants(self, member_id: str, client_id: str) -> Grants: ...
    async def get_card(self, member_id: str) -> Card: ...
    async def update_card(self, member_id: str, changes: dict[str, Any]) -> Card: ...
    async def search_contacts(
        self,
        member_id: str,
        *,
        query: str | None,
        event_id: str | None,
        tag: str | None,
        limit: int,
    ) -> list[Contact]: ...
    async def get_contact(self, member_id: str, contact_id: str) -> Contact: ...
    async def recent_connections(
        self, member_id: str, *, days: int, limit: int
    ) -> list[Contact]: ...
    async def add_contact_note(
        self, member_id: str, contact_id: str, *, note: str | None, tags: list[str]
    ) -> Contact: ...
    async def list_events(
        self, member_id: str, *, query: str | None, limit: int
    ) -> list[Event]: ...
    async def get_event(self, member_id: str, event_id: str) -> EventDetail: ...
    async def request_followup(
        self,
        member_id: str,
        contact_id: str,
        *,
        message_hint: str | None,
        send_after_days: int,
        idempotency_key: str,
    ) -> FollowupReceipt: ...
    async def close(self) -> None: ...
