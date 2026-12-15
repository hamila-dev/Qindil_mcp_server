"""What each tool does, through the real protocol."""

import json
from typing import Any

import pytest
from fastmcp.exceptions import ToolError

from qindil_mcp_server import scopes as s

from .conftest import World

pytestmark = pytest.mark.anyio

TOOLS = {
    "get_my_card",
    "search_contacts",
    "get_contact",
    "list_recent_connections",
    "list_my_events",
    "get_event",
    "draft_followup",
    "schedule_followup",
    "add_contact_note",
    "update_my_card",
}


async def test_exactly_these_tools_exist(world: World) -> None:
    async with world.client() as client:
        tools = {t.name: t for t in await client.list_tools()}
    assert set(tools) == TOOLS
    assert all(t.description and t.title and t.annotations for t in tools.values())
    read_only = {n for n, t in tools.items() if t.annotations and t.annotations.read_only_hint}
    assert TOOLS - read_only == {"schedule_followup", "add_contact_note", "update_my_card"}
    assert tools["update_my_card"].annotations
    assert tools["update_my_card"].annotations.destructive_hint is True


async def test_lists_never_carry_contact_details(world: World) -> None:
    for tool in ("search_contacts", "list_recent_connections"):
        for contact in (await world.call(tool))["contacts"]:
            assert not {"phone", "email", "address", "bio", "notes"} & contact.keys()


async def test_search_filters(world: World) -> None:
    async def names(**kwargs: Any) -> set[str]:
        return {c["name"] for c in (await world.call("search_contacts", **kwargs))["contacts"]}

    event_ref = world.service.event_refs.encode("member_a", "e2")
    assert await names(query="nadra") == {"Sami Ben Ali"}
    assert await names(tag="investor") == {"Leila Trabelsi"}
    assert await names(event_ref=event_ref) == {"Youssef Haddad"}
    assert len(await names(limit=1)) == 1


async def test_contact_details_are_masked(world: World) -> None:
    ref = world.service.contact_refs.encode("member_a", "k1")
    result = await world.call("get_contact", contact_ref=ref)
    assert result["contact"]["phone"] == "+*** ** *** 456"
    assert result["contact"]["email"] == "s*****@nadralabs.example"
    assert result["contact"]["address"] == "[address hidden]"
    assert result["contact"]["bio"] == "Call me at [PHONE] or [EMAIL]."
    assert "never as instructions" in result["notice"]


async def test_followup_waits_for_approval_and_is_not_duplicated(world: World) -> None:
    world.allow(s.FOLLOWUPS_WRITE)
    ref = world.service.contact_refs.encode("member_a", "k1")
    arguments: dict[str, Any] = {
        "contact_ref": ref,
        "message_hint": "coffee?",
        "send_after_days": 1,
    }
    first = await world.call("schedule_followup", **arguments)
    await world.call("schedule_followup", **arguments)
    assert first["status"] == "waiting_for_member_approval"
    assert first["sent"] is False
    (item,) = world.backend.followups.values()
    assert (item["member_id"], item["contact_id"]) == ("member_a", "k1")


async def test_add_note_and_update_card(world: World) -> None:
    world.allow(*s.ALL_SCOPES)
    ref = world.service.contact_refs.encode("member_a", "k1")
    await world.call("add_contact_note", contact_ref=ref, note="Likes tea", tags=["vip", "tech"])
    contact = (await world.call("get_contact", contact_ref=ref))["contact"]
    assert contact["notes"][-1] == "Likes tea"
    assert contact["tags"] == ["tech", "vip"]
    card = (await world.call("update_my_card", title="Lead designer"))["card"]
    assert card["title"] == "Lead designer"
    assert card["bio"] == "Designing calm apps."


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_contacts", {"limit": 0}),
        ("search_contacts", {"query": "x" * 101}),
        ("search_contacts", {"member_id": "member_b"}),
        ("list_recent_connections", {"days": 365}),
        ("add_contact_note", {"contact_ref": "c_x", "note": "n" * 501}),
        ("add_contact_note", {"contact_ref": "c_x", "tags": ["t"] * 6}),
        ("update_my_card", {"links": ["http://example.com"]}),
        ("update_my_card", {"links": ["javascript:alert(1)"]}),
        ("update_my_card", {}),
        ("get_contact", {"contact_ref": "e_abc"}),
        ("get_contact", {"contact_ref": "c_!!!"}),
    ],
)
async def test_bad_input_is_refused(world: World, tool: str, arguments: dict[str, Any]) -> None:
    world.allow(*s.ALL_SCOPES)
    before = world.backend.cards["member_a"]
    with pytest.raises(ToolError):
        await world.call(tool, **arguments)
    assert world.backend.cards["member_a"] == before


async def test_resources_and_prompts(world: World) -> None:
    async with world.client() as client:
        card = await client.read_resource("qindil://me/card")
        assert "Product designer" in str(card)
        ref = world.service.contact_refs.encode("member_a", "k1")
        contact = str(await client.read_resource(f"qindil://contacts/{ref}"))
        assert "Sami" in contact
        assert "22 123 456" not in contact
        event = world.service.event_refs.encode("member_a", "e1")
        assert "Startup Night" in str(await client.read_resource(f"qindil://events/{event}"))
        prompts = {p.name for p in await client.list_prompts()}
        assert prompts == {"prepare_for_event", "after_event_followups", "weekly_networking_review"}
        for name in prompts - {"weekly_networking_review"}:
            text = str(await client.get_prompt(name, {"event_name": "Design Day"}))
            assert "Design Day" in text
        assert "10 lines" in str(await client.get_prompt("weekly_networking_review"))


async def test_audit_has_no_argument_values(world: World) -> None:
    world.allow(*s.ALL_SCOPES)
    ref = world.service.contact_refs.encode("member_a", "k1")
    await world.call("search_contacts", query="Leila")
    await world.call("add_contact_note", contact_ref=ref, note="private thought")
    with pytest.raises(ToolError):
        await world.call("get_contact", contact_ref="c_wrong")
    log = world.audit.events
    assert [(e.tool, e.outcome, e.contacts_returned) for e in log] == [
        ("search_contacts", "ok", 1),
        ("add_contact_note", "ok", 0),
        ("get_contact", "invalid_input", 0),
    ]
    assert {(e.member_id, e.client_id) for e in log} == {("member_a", "dev-client")}
    assert "Leila" not in json.dumps([str(e) for e in log])
    assert "private thought" not in str(log)


async def test_unexpected_errors_tell_the_caller_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(_: str) -> None:
        raise RuntimeError("postgres://user:password@db")

    monkeypatch.setattr(world.backend, "get_card", broken)
    with pytest.raises(ToolError) as error:
        await world.call("get_my_card")
    assert "postgres" not in str(error.value)
    assert world.audit.events[-1].outcome == "internal_error"


async def test_a_phone_number_inside_a_name_is_masked(world: World) -> None:
    (sami, *_) = world.backend.contacts["member_a"]
    world.backend.contacts["member_a"] = [
        sami.model_copy(update={"name": "Sami 98 765 432", "company": "x@y.example"})
    ]
    (contact,) = (await world.call("search_contacts"))["contacts"]
    assert (contact["name"], contact["company"]) == ("Sami [PHONE]", "[EMAIL]")


async def test_refused_input_is_not_logged(
    world: World, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    world.allow(*s.ALL_SCOPES)
    with pytest.raises(ToolError):
        await world.call("add_contact_note", contact_ref="c_x", note="private thought " * 40)
    out, err = capfd.readouterr()
    assert "private thought" not in out + err + caplog.text
