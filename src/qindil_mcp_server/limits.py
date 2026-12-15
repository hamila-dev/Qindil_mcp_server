"""Short-term rate limit and monthly quota by plan.

Redis keeps the counters in production, so limits hold across instances and
restarts. The in-memory counter is for development and tests.
"""

import time
from collections import Counter as Tally
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from redis.asyncio import Redis

from .config import Policy
from .errors import LimitReached

RATE_TTL_SECONDS = 120
QUOTA_TTL_SECONDS = 40 * 24 * 3600


class Counter(Protocol):
    async def increment(self, key: str, ttl_seconds: int) -> int: ...
    async def decrement(self, key: str) -> None: ...
    async def ping(self) -> None: ...
    async def close(self) -> None: ...


class MemoryCounter:
    def __init__(self) -> None:
        self._values: Tally[str] = Tally()

    async def increment(self, key: str, ttl_seconds: int) -> int:
        self._values[key] += 1
        return self._values[key]

    async def decrement(self, key: str) -> None:
        self._values[key] -= 1

    async def ping(self) -> None: ...

    async def close(self) -> None: ...


class RedisCounter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def increment(self, key: str, ttl_seconds: int) -> int:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, ttl_seconds, nx=True)
            value, _ = await pipe.execute()
        return int(value)

    async def decrement(self, key: str) -> None:
        await self._redis.decr(key)

    async def ping(self) -> None:
        await self._redis.ping()

    async def close(self) -> None:
        await self._redis.aclose()


class Limits:
    def __init__(
        self, policy: Policy, counter: Counter, clock: Callable[[], float] = time.time
    ) -> None:
        self.policy = policy
        self.counter = counter
        self._clock = clock

    async def check_rate(self, member_id: str) -> None:
        minute = int(self._clock() // 60)
        hits = await self.counter.increment(f"qindil:rate:{member_id}:{minute}", RATE_TTL_SECONDS)
        if hits > self.policy.rate_limit_per_minute:
            raise LimitReached("Too many requests. Wait a minute, then try again.")

    async def use_quota(self, member_id: str, plan: str | None) -> None:
        month = datetime.fromtimestamp(self._clock(), UTC).strftime("%Y-%m")
        key = f"qindil:quota:{member_id}:{month}"
        # Count first, then compare: two calls at the same moment cannot both
        # take the last one.
        used = await self.counter.increment(key, QUOTA_TTL_SECONDS)
        if used > self.policy.monthly_calls(plan):
            await self.counter.decrement(key)
            raise LimitReached(self.policy.limit_message)
