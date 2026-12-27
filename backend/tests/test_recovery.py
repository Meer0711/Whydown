"""What happens when things around the app break."""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from whydown import service as module
from whydown.domain.models import Incident, IncidentStatus, StepKind
from whydown.infrastructure.memory import MemoryFeed, MemoryQueue
from whydown.infrastructure.store import SqlIncidentStore
from whydown.investigation.evidence_reasoner import EvidenceReasoner
from whydown.service import IncidentService
from whydown.telemetry.simulator import SimulatedShop


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SWEEP_SECONDS", "LOST_AFTER_SECONDS", "RECONNECT_SECONDS"):
        monkeypatch.setattr(module, name, 0.02)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[SqlIncidentStore]:
    s = SqlIncidentStore.from_url(f"sqlite+aiosqlite:///{tmp_path}/r.db")
    await s.create_tables()
    yield s
    await s.close()


def build(store: SqlIncidentStore, **parts: Any) -> IncidentService:
    rules = EvidenceReasoner()
    source = parts.get("telemetry", lambda i: SimulatedShop(i.scenario, i.seed))

    async def telemetry(incident: Incident) -> SimulatedShop:
        return source(incident)

    queue, feed = parts.get("queue", MemoryQueue()), parts.get("feed", MemoryFeed())
    return IncidentService(store, queue, feed, telemetry, rules, rules, 100)


async def finish(svc: IncidentService, incident: Incident) -> list[Any]:
    worker = asyncio.create_task(svc.work("w", 4))
    try:
        async with asyncio.timeout(5):
            return [i[1] async for i in svc.watch(incident, "0-0") if i]
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def test_app_restart_finishes_what_was_waiting(store: SqlIncidentStore) -> None:
    incident = await build(store).start("bank-down", 1)  # this app stops before doing the work
    steps = await finish(build(store), incident)  # a new one starts with an empty queue
    assert steps[-1].kind == StepKind.VERDICT


async def test_worker_survives_a_queue_outage(store: SqlIncidentStore) -> None:
    class Flaky(MemoryQueue):
        failures = 3

        async def take(self, worker: str) -> AsyncIterator[Any]:
            if self.failures:
                self.failures -= 1
                raise ConnectionError("queue restarted")
            async for job in super().take(worker):
                yield job

    svc = build(store, queue=Flaky())
    assert (await finish(svc, await svc.start("bank-down", 1)))[-1].kind == StepKind.VERDICT


async def test_a_temporary_failure_is_retried(store: SqlIncidentStore) -> None:
    calls = 0

    def sometimes(i: Incident) -> SimulatedShop:
        nonlocal calls
        calls += 1
        if calls == 2:  # the first call only draws the map; the second is the investigation
            raise ConnectionError("monitoring is unreachable")
        return SimulatedShop(i.scenario, i.seed)

    svc = build(store, telemetry=sometimes)
    incident = await svc.start("bank-down", 1)
    assert (await finish(svc, incident))[-1].kind == StepKind.VERDICT
    assert (await svc.get(incident.id)).attempt == 2


async def test_a_permanent_failure_ends_with_a_clear_message(store: SqlIncidentStore) -> None:
    first = True

    def broken(i: Incident) -> SimulatedShop:
        nonlocal first
        if first:
            first = False
            return SimulatedShop(i.scenario, i.seed)
        raise ConnectionError("gone")

    svc = build(store, telemetry=broken)
    incident = await svc.start("bank-down", 1)
    steps = await finish(svc, incident)
    assert steps[-1].kind == StepKind.ERROR
    assert (await svc.get(incident.id)).status == IncidentStatus.FAILED


async def test_old_results_still_open_after_the_history_expires(store: SqlIncidentStore) -> None:
    svc = build(store)
    incident = await svc.start("order-disk-full", 1)
    await finish(svc, incident)
    later = build(store)  # a fresh feed with no history
    steps = await finish(later, await later.get(incident.id))
    assert [s.kind for s in steps] == [StepKind.VERDICT]


async def test_leaving_the_page_leaves_nothing_behind(store: SqlIncidentStore) -> None:
    from fakeredis import FakeAsyncRedis

    from whydown.infrastructure.redis_streams import RedisFeed

    feed = RedisFeed(FakeAsyncRedis(decode_responses=True))

    async def watch() -> None:
        async for _ in feed.follow("x", "0-0"):
            pass

    watchers = [asyncio.create_task(watch()) for _ in range(50)]
    await asyncio.sleep(0.05)
    for w in watchers:
        w.cancel()
    await asyncio.gather(*watchers, return_exceptions=True)
    assert feed._waiting == {}
    await feed.close()


async def test_old_incidents_are_deleted(store: SqlIncidentStore) -> None:
    old = Incident(id=uuid.uuid4().hex, scenario="bank-down", seed=1, created_at=1, updated_at=1)
    await store.add(old, None)
    assert await store.forget(created_before=2) == 1
    assert await store.get(old.id) is None


@pytest.mark.skipif("TEST_POSTGRES_URL" not in os.environ, reason="needs a real PostgreSQL")
async def test_many_copies_can_start_at_once() -> None:
    stores = [SqlIncidentStore.from_url(os.environ["TEST_POSTGRES_URL"]) for _ in range(8)]
    await asyncio.gather(*(s.create_tables() for s in stores))
    await asyncio.gather(*(s.close() for s in stores))
