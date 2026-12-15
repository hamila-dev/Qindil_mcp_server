"""One member must never reach another member's data."""

import json

import pytest
from fastmcp.exceptions import ToolError

from .conftest import MEMBER_A, MEMBER_B, World

pytestmark = pytest.mark.anyio


async def refs_of_member_b(world: World) -> tuple[str, str]:
    contacts = await world.call("search_contacts", MEMBER_B)
    events = await world.call("list_my_events", MEMBER_B)
    return contacts["contacts"][0]["ref"], events["events"][0]["ref"]


async def test_every_read_tool_returns_only_own_data(world: World) -> None:
    mine = [
        await world.call("get_my_card"),
        await world.call("search_contacts"),
        await world.call("list_recent_connections", days=90),
        await world.call("list_my_events"),
    ]
    text = json.dumps(mine)
    assert "Sami Ben Ali" in text
    assert "Hidden" not in text
    assert "Founders Breakfast" not in text


async def test_another_members_refs_are_useless_in_every_tool(world: World) -> None:
    contact_ref, event_ref = await refs_of_member_b(world)
    world.allow("contacts:read", "contacts:write", "events:read", "followups:write")
    attempts = [
        ("get_contact", {"contact_ref": contact_ref}),
        ("draft_followup", {"contact_ref": contact_ref}),
        ("schedule_followup", {"contact_ref": contact_ref}),
        ("add_contact_note", {"contact_ref": contact_ref, "note": "hello"}),
        ("get_event", {"event_ref": event_ref}),
        ("search_contacts", {"event_ref": event_ref}),
    ]
    for tool, arguments in attempts:
        with pytest.raises(ToolError, match="Unknown reference"):
            await world.call(tool, MEMBER_A, **arguments)
    assert world.backend.followups == {}


async def test_another_members_refs_are_useless_as_resources(world: World) -> None:
    contact_ref, event_ref = await refs_of_member_b(world)
    async with world.client(MEMBER_A) as client:
        for uri in (f"qindil://contacts/{contact_ref}", f"qindil://events/{event_ref}"):
            with pytest.raises(Exception, match="Unknown reference"):
                await client.read_resource(uri)


async def test_no_tool_accepts_a_member_id(world: World) -> None:
    async with world.client() as client:
        for tool in await client.list_tools():
            assert "member" not in json.dumps(tool.input_schema["properties"]).lower().replace(
                "the member", ""
            )
            assert tool.input_schema.get("additionalProperties") is False


async def test_real_ids_never_leave(world: World) -> None:
    result = await world.call("search_contacts")
    contact = await world.call("get_contact", contact_ref=result["contacts"][0]["ref"])
    text = json.dumps([result, contact])
    assert not any(f'"{real}"' in text for real in ("k1", "k2", "k3", "e1", "e2"))


async def test_contacts_who_opted_out_are_invisible(world: World) -> None:
    world.allow("contacts:read", "events:read")
    listed = [
        await world.call("search_contacts", query="Nour"),
        await world.call("list_recent_connections", days=90),
        await world.call(
            "get_event", event_ref=(await world.call("list_my_events"))["events"][0]["ref"]
        ),
    ]
    assert "Nour" not in json.dumps(listed)
    assert listed[2]["contacts_total"] == 2
    ref = world.service.contact_refs.encode("member_a", "k4")
    with pytest.raises(ToolError, match="Not found"):
        await world.call("get_contact", contact_ref=ref)
