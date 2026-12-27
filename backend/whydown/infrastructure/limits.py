"""Stops one visitor from using up everyone's capacity."""

from __future__ import annotations

import time
from collections import Counter
from typing import Protocol

from redis.asyncio import Redis


class RateLimiter(Protocol):
    async def allow(self, visitor: str) -> bool: ...


class MemoryLimiter:
    def __init__(self, per_minute: int) -> None:
        self._limit, self._window, self._seen = per_minute, 0, Counter[str]()

    async def allow(self, visitor: str) -> bool:
        window = int(time.time() // 60)
        if window != self._window:
            self._window, self._seen = window, Counter()
        self._seen[visitor] += 1
        return self._seen[visitor] <= self._limit


class RedisLimiter:
    """Shared by every API copy, so adding copies does not loosen the limit."""

    def __init__(self, redis: Redis, per_minute: int) -> None:
        self._redis, self._limit = redis, per_minute

    async def allow(self, visitor: str) -> bool:
        key = f"whydown:limit:{visitor}:{int(time.time() // 60)}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, 120)
            count = (await pipe.execute())[0]
        return int(count) <= self._limit
