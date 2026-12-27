"""In-process queue and step feed. Right for one laptop; use Redis for more than one copy."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from whydown.domain.models import Step, StepKind

ENDED = (StepKind.VERDICT, StepKind.ERROR)
HEARTBEAT_SECONDS = 15


class MemoryQueue:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._open = 0

    async def put(self, incident_id: str) -> None:
        self._open += 1
        await self._queue.put(incident_id)

    async def depth(self) -> int:
        return self._open

    async def here(self) -> None:
        return None  # the worker lives in the same program

    async def anyone_there(self) -> bool:
        return True

    async def take(self, worker: str) -> AsyncIterator[MemoryJob]:
        while True:
            yield MemoryJob(await self._queue.get(), self)

    def close_one(self) -> None:
        self._open -= 1


@dataclass(slots=True)
class MemoryJob:
    incident_id: str
    _queue: MemoryQueue

    async def done(self) -> None:
        self._queue.close_one()

    async def failed(self) -> None:
        self._queue.close_one()  # the incident is still unfinished, so the sweep starts it again

    async def still_working(self) -> None:
        return None


@dataclass(slots=True)
class _Topic:
    steps: list[tuple[str, Step]] = field(default_factory=list)
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)


class MemoryFeed:
    def __init__(self, keep: int = 2000) -> None:
        self._topics: OrderedDict[str, _Topic] = OrderedDict()
        self._keep = keep

    def _topic(self, incident_id: str) -> _Topic:
        topic = self._topics.setdefault(incident_id, _Topic())
        while len(self._topics) > self._keep:
            self._topics.popitem(last=False)
        return topic

    async def publish(self, incident_id: str, attempt: int, step: Step) -> None:
        topic = self._topic(incident_id)
        async with topic.changed:
            topic.steps.append((f"{attempt}-{step.seq}", step))
            topic.changed.notify_all()

    async def has(self, incident_id: str) -> bool:
        topic = self._topics.get(incident_id)
        return bool(topic and topic.steps)

    async def follow(self, incident_id: str, after: str) -> AsyncIterator[tuple[str, Step] | None]:
        topic, position = self._topic(incident_id), parse_id(after)
        while True:
            fresh = [(i, s) for i, s in topic.steps if parse_id(i) > position]
            for step_id, step in fresh:
                position = parse_id(step_id)
                yield step_id, step
                if step.kind in ENDED:
                    return
            try:
                async with topic.changed:
                    if not any(parse_id(i) > position for i, _ in topic.steps):
                        await asyncio.wait_for(topic.changed.wait(), HEARTBEAT_SECONDS)
            except TimeoutError:
                yield None


def parse_id(step_id: str) -> tuple[int, int]:
    """Turn 'attempt-seq' into numbers. Anything malformed means 'from the beginning'."""
    left, _, right = step_id.partition("-")
    return (int(left), int(right)) if left.isdecimal() and right.isdecimal() else (0, 0)
