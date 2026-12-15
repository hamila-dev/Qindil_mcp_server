import json
from collections.abc import Callable
from typing import Any

import pytest
from fastmcp.exceptions import ToolError

from qindil_mcp_server import scopes as s

from .conftest import World

pytestmark = pytest.mark.anyio

WRITES: dict[str, tuple[str, dict[str, Any]]] = {
    "schedule_followup": (s.FOLLOWUPS_WRITE, {}),
    "add_contact_note": (s.CONTACTS_WRITE, {"note": "met at the bar"}),
    "update_my_card": (s.CARD_WRITE, {"title": "New title"}),
}


async def first_ref(world: World) -> str:
    return world.service.contact_refs.encode("member_a", "k1")


@pytest.mark.parametrize("tool", WRITES)
async def test_writes_are_off_until_the_member_allows_them(world: World, tool: str) -> None:
    scope, arguments = WRITES[tool]
    if tool != "update_my_card":
        arguments = arguments | {"contact_ref": await first_ref(world)}
    with pytest.raises(ToolError, match=scope):
        await world.call(tool, **arguments)
    world.allow(scope)
    await world.call(tool, **arguments)


@pytest.mark.parametrize(
    ("tool", "scope"),
    [
        ("get_my_card", s.PROFILE_READ),
        ("search_contacts", s.CONTACTS_READ),
        ("list_recent_connections", s.CONTACTS_READ),
        ("list_my_events", s.EVENTS_READ),
    ],
)
async def test_reads_need_their_permission(world: World, tool: str, scope: str) -> None:
    world.allow(*(s.ALL_SCOPES - {scope}))
    with pytest.raises(ToolError, match=scope):
        await world.call(tool)


async def test_event_people_need_the_contacts_permission(world: World) -> None:
    ref = world.service.event_refs.encode("member_a", "e1")
    world.allow(s.EVENTS_READ)
    result = await world.call("get_event", event_ref=ref)
    assert result["event"]["name"] == "Startup Night"
    assert "contacts" not in result
    assert "Sami" not in json.dumps(result)
    world.allow(s.EVENTS_READ, s.CONTACTS_READ)
    result = await world.call("get_event", event_ref=ref)
    assert {c["name"] for c in result["contacts"]} == {"Sami Ben Ali", "Leila Trabelsi"}
    assert result["not_followed_up"] == 1


async def test_draft_names_the_event_only_with_the_events_permission(world: World) -> None:
    ref = await first_ref(world)
    world.allow(s.CONTACTS_READ)
    assert "Startup Night" not in json.dumps(await world.call("draft_followup", contact_ref=ref))
    world.allow(s.CONTACTS_READ, s.EVENTS_READ)
    assert "Startup Night" in (await world.call("draft_followup", contact_ref=ref))["draft"]


async def test_a_disconnected_app_is_refused(world: World) -> None:
    world.allow(*s.ALL_SCOPES, revoked=True)
    with pytest.raises(ToolError, match="disconnected"):
        await world.call("get_my_card")


def test_token_scopes_only_narrow() -> None:
    granted = {s.CONTACTS_READ, s.EVENTS_READ}
    assert s.effective(granted, set()) == granted
    assert s.effective(granted, {"openid"}) == granted
    assert s.effective(granted, {s.CONTACTS_READ, s.CARD_WRITE}) == {s.CONTACTS_READ}
    assert s.effective({"admin:all"}, set()) == set()


async def test_kill_switches(make_world: Callable[..., World]) -> None:
    async with make_world(disabled_tools=["get_my_card"]) as world:
        with pytest.raises(ToolError, match="turned off"):
            await world.call("get_my_card")
        assert await world.call("search_contacts")
    async with make_world(blocked_clients=["dev-client"]) as world:
        with pytest.raises(ToolError, match="not allowed to connect"):
            await world.call("search_contacts")
