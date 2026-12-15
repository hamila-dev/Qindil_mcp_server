import asyncio
from collections.abc import Callable

import fakeredis
import pytest
from fastmcp.exceptions import ToolError

from qindil_mcp_server.config import EXAMPLE_POLICY, Policy
from qindil_mcp_server.errors import LimitReached
from qindil_mcp_server.limits import Limits, MemoryCounter, RedisCounter

from .conftest import MEMBER_B, World

pytestmark = pytest.mark.anyio

PLANS = {"free": {"monthly_calls": 3}, "paid": {"monthly_calls": 5}}


def policy(**changes: object) -> Policy:
    return Policy.model_validate(Policy.load(EXAMPLE_POLICY).model_dump() | changes)


async def test_quota_depends_on_the_plan(make_world: Callable[..., World]) -> None:
    async with make_world(plans=PLANS) as world:
        for _ in range(3):
            await world.call("get_my_card")
        with pytest.raises(ToolError, match="this month's limit"):
            await world.call("get_my_card")
        for _ in range(5):
            await world.call("get_my_card", MEMBER_B)
        with pytest.raises(ToolError, match="this month's limit"):
            await world.call("get_my_card", MEMBER_B)
        assert world.audit.events[-1].outcome == "limit_reached"


async def test_a_refused_call_does_not_use_quota(make_world: Callable[..., World]) -> None:
    async with make_world(plans=PLANS) as world:
        for _ in range(5):
            with pytest.raises(ToolError, match="card:write"):
                await world.call("update_my_card", title="x")
        assert await world.call("get_my_card")


async def test_rate_limit_counts_refused_calls_and_resets() -> None:
    now = 1_000_000.0
    limits = Limits(policy(rate_limit_per_minute=2), MemoryCounter(), clock=lambda: now)
    await limits.check_rate("m")
    await limits.check_rate("m")
    with pytest.raises(LimitReached):
        await limits.check_rate("m")
    await limits.check_rate("someone-else")
    now += 60
    await limits.check_rate("m")


async def test_two_instances_share_one_redis_even_under_a_burst() -> None:
    redis = fakeredis.FakeAsyncRedis()
    instances = [Limits(policy(plans=PLANS), RedisCounter(redis)) for _ in range(2)]
    burst = [instances[i % 2].use_quota("m", "free") for i in range(20)]
    results = await asyncio.gather(*burst, return_exceptions=True)
    assert sum(r is None for r in results) == 3
    (key,) = await redis.keys("qindil:quota:*")
    assert await redis.get(key) == b"3"
    assert await redis.ttl(key) > 31 * 24 * 3600
    await instances[0].counter.ping()
    await instances[0].counter.close()


def test_unknown_plan_gets_the_default() -> None:
    assert policy(plans=PLANS).monthly_calls("gold") == 3
    assert policy(plans=PLANS).monthly_calls(None) == 3


async def test_when_the_counter_is_down_calls_are_refused(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*_: object) -> int:
        raise ConnectionError("redis://secret@host")

    monkeypatch.setattr(world.counter, "increment", down)
    with pytest.raises(ToolError, match="Something went wrong") as error:
        await world.call("get_my_card")
    assert "secret" not in str(error.value)
