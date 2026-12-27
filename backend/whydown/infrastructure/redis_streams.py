"""Redis Streams queue and step feed, for running many API copies and workers at once.

A job stays "pending" until its worker finishes. If the worker dies, another one claims the job
after CLAIM_AFTER_MS and starts attempt 2. Steps of attempt 2 have larger ids than attempt 1, so a
browser that is already watching carries on without missing or mixing anything up.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError

from whydown.domain.models import Step
from whydown.infrastructure.memory import ENDED, parse_id

JOBS, GROUP = "whydown:jobs", "investigators"
CLAIM_AFTER_MS = 60_000
FEED_TTL_SECONDS = 3600
CHANGED = "whydown:changed"
RECHECK_SECONDS = 5


@dataclass(slots=True)
class RedisJob:
    incident_id: str
    _redis: Redis
    _message: str
    _worker: str

    async def done(self) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.xack(JOBS, GROUP, self._message)
            pipe.xdel(JOBS, self._message)
            await pipe.execute()

    async def failed(self) -> None:
        return None  # still pending, so another worker claims it after CLAIM_AFTER_MS

    async def still_working(self) -> None:
        """Reset the idle clock, so a slow AI answer is not mistaken for a dead worker."""
        await self._redis.xclaim(JOBS, GROUP, self._worker, 0, [self._message], justid=True)


class RedisQueue:
    def __init__(self, redis: Redis, claim_after_ms: int = CLAIM_AFTER_MS, block_ms: int = 2000) -> None:
        self._redis, self._claim_after, self._block = redis, claim_after_ms, block_ms

    async def put(self, incident_id: str) -> None:
        await self._redis.xadd(JOBS, {"incident": incident_id})

    async def depth(self) -> int:
        return int(await self._redis.xlen(JOBS))  # finished jobs are deleted, so length = unfinished

    async def here(self) -> None:
        await self._redis.set("whydown:worker", "here", ex=60)

    async def anyone_there(self) -> bool:
        return bool(await self._redis.exists("whydown:worker"))

    async def take(self, worker: str) -> AsyncIterator[RedisJob]:
        try:
            await self._redis.xgroup_create(JOBS, GROUP, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise
        while True:
            claimed = await self._redis.xautoclaim(JOBS, GROUP, worker, self._claim_after, count=1)
            for message, data in claimed[1]:
                yield RedisJob(data["incident"], self._redis, message, worker)
            batches: Any = await self._redis.xreadgroup(GROUP, worker, {JOBS: ">"}, count=1, block=self._block)
            for _, messages in batches or []:
                for message, data in messages:
                    yield RedisJob(data["incident"], self._redis, message, worker)


class RedisFeed:
    """Step history in a stream, plus one small "something changed" broadcast.

    Each app copy listens on a single connection and wakes its own watchers. Without this, every
    open browser would hold a Redis connection of its own, which fails at a few hundred viewers.
    """

    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._waiting: dict[str, set[asyncio.Event]] = {}
        self._listener: asyncio.Task[None] | None = None

    async def publish(self, incident_id: str, attempt: int, step: Step) -> None:
        key = f"whydown:steps:{incident_id}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.xadd(key, {"step": step.model_dump_json()}, id=f"{attempt}-{step.seq}")
            pipe.expire(key, FEED_TTL_SECONDS)
            pipe.publish(CHANGED, incident_id)
            await pipe.execute()

    async def has(self, incident_id: str) -> bool:
        return bool(await self._redis.exists(f"whydown:steps:{incident_id}"))

    async def follow(self, incident_id: str, after: str) -> AsyncIterator[tuple[str, Step] | None]:
        if self._listener is None or self._listener.done():
            self._listener = asyncio.create_task(self._listen())
        key = f"whydown:steps:{incident_id}"
        position = "{}-{}".format(*parse_id(after))
        changed = asyncio.Event()
        self._waiting.setdefault(incident_id, set()).add(changed)
        try:
            while True:
                changed.clear()  # clear before reading, so a step added meanwhile is never missed
                steps: Any = await self._redis.xrange(key, min=f"({position}")
                for step_id, data in steps:
                    position, step = step_id, Step.model_validate_json(data["step"])
                    yield step_id, step
                    if step.kind in ENDED:
                        return
                try:
                    await asyncio.wait_for(changed.wait(), RECHECK_SECONDS)
                except TimeoutError:
                    yield None
        finally:
            watchers = self._waiting.get(incident_id, set())
            watchers.discard(changed)
            if not watchers:
                self._waiting.pop(incident_id, None)

    async def close(self) -> None:
        if self._listener:
            self._listener.cancel()
            await asyncio.gather(self._listener, return_exceptions=True)

    async def _listen(self) -> None:
        while True:
            try:
                async with self._redis.pubsub(ignore_subscribe_messages=True) as channel:
                    await channel.subscribe(CHANGED)
                    async for message in channel.listen():
                        for event in self._waiting.get(message["data"], ()):
                            event.set()
            except RedisError:
                # Watchers still recheck on their own timer, so a short outage only adds delay.
                await asyncio.sleep(1)
