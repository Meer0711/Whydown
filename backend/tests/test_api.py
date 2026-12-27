import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fakeredis import FakeAsyncRedis
from redis.asyncio import BlockingConnectionPool, Redis

from whydown.api.app import create_app
from whydown.domain.models import Step, StepKind
from whydown.infrastructure.redis_streams import RedisFeed, RedisQueue
from whydown.settings import Settings


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/t.db", requests_per_minute=20, redis_url=None)
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c,
    ):
        yield c


async def _steps(c: httpx.AsyncClient, incident: str, after: str = "0-0") -> list[tuple[str, dict]]:
    text = (await c.get(f"/api/incidents/{incident}/steps", headers={"Last-Event-ID": after})).text
    out = []
    for block in text.split("\n\n"):
        if block.startswith("id: "):
            first, second = block.split("\n")
            out.append((first[4:], json.loads(second[6:])))
    return out


async def test_full_journey(client: httpx.AsyncClient) -> None:
    started = await client.post("/api/incidents", json={"scenario": "order-disk-full"})
    assert started.status_code == 202
    incident = started.json()["id"]
    steps = await _steps(client, incident)
    assert steps[-1][1]["diagnosis"]["service"] == "orders-db"
    assert (await client.get(f"/api/incidents/{incident}")).json()["status"] == "diagnosed"
    for _ in range(2):  # pressing the button twice is harmless
        approved = await client.post(f"/api/incidents/{incident}/approve")
        assert approved.json()["status"] == "resolved"


async def test_reconnecting_resumes_after_the_last_step(client: httpx.AsyncClient) -> None:
    incident = (await client.post("/api/incidents", json={"scenario": "bank-down"})).json()["id"]
    everything = await _steps(client, incident)
    assert await _steps(client, incident, after=everything[2][0]) == everything[3:]


async def test_same_key_starts_only_one_investigation(client: httpx.AsyncClient) -> None:
    async def send() -> httpx.Response:
        headers = {"Idempotency-Key": "a"}
        return await client.post("/api/incidents", json={"scenario": "bank-down"}, headers=headers)

    ids = {r.json()["id"] for r in await asyncio.gather(*(send() for _ in range(8)))}
    assert len(ids) == 1


async def test_errors_are_clear(client: httpx.AsyncClient) -> None:
    assert (await client.post("/api/incidents", json={"scenario": "nope"})).status_code == 422
    assert (await client.get("/api/incidents/nope")).status_code == 404
    healthy = (await client.post("/api/incidents", json={"scenario": "all-good"})).json()["id"]
    await _steps(client, healthy)
    assert (await client.post(f"/api/incidents/{healthy}/approve")).status_code == 409


async def test_one_visitor_cannot_flood_the_service(client: httpx.AsyncClient) -> None:
    codes = [(await client.post("/api/incidents", json={"scenario": "all-good"})).status_code for _ in range(25)]
    assert codes.count(202) == 20 and codes[-1] == 429


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    url = os.environ.get("TEST_REDIS_URL")
    if url:
        pool = BlockingConnectionPool.from_url(url, max_connections=20, timeout=10, decode_responses=True)
        r = Redis(connection_pool=pool)
    else:
        r = FakeAsyncRedis(decode_responses=True)
    await r.flushdb()
    yield r
    await r.aclose()


async def test_a_dead_workers_job_is_picked_up_by_another(redis: Redis) -> None:
    queue = RedisQueue(redis, claim_after_ms=50, block_ms=20)
    await queue.put("x")
    await anext(queue.take("worker-1"))  # takes the job, then "dies" without finishing
    await asyncio.sleep(0.1)
    second = await asyncio.wait_for(anext(queue.take("worker-2")), 2)
    assert second.incident_id == "x"
    await second.done()
    assert await queue.depth() == 0


async def test_a_slow_worker_keeps_its_job(redis: Redis) -> None:
    queue = RedisQueue(redis, claim_after_ms=200, block_ms=20)
    await queue.put("x")
    slow = await anext(queue.take("worker-1"))
    for _ in range(4):
        await asyncio.sleep(0.1)
        await slow.still_working()
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(anext(queue.take("worker-2")), 0.1)


async def test_second_attempt_continues_the_same_feed(redis: Redis) -> None:
    feed = RedisFeed(redis)
    await feed.publish("x", 1, Step(seq=5, kind=StepKind.LOOK, plain="a"))
    await feed.publish("x", 2, Step(seq=1, kind=StepKind.VERDICT, plain="b"))
    assert [i[0] async for i in feed.follow("x", "0-0") if i] == ["1-5", "2-1"]


async def test_many_viewers_share_one_listening_connection(redis: Redis) -> None:
    feed = RedisFeed(redis)

    async def watch() -> int:
        return len([i async for i in feed.follow("busy", "0-0") if i])

    viewers = [asyncio.create_task(watch()) for _ in range(300)]
    await asyncio.sleep(0.2)
    await feed.publish("busy", 1, Step(seq=1, kind=StepKind.LOOK, plain="a"))
    await feed.publish("busy", 1, Step(seq=2, kind=StepKind.VERDICT, plain="b"))
    assert await asyncio.wait_for(asyncio.gather(*viewers), 10) == [2] * 300
    await feed.close()


@pytest.mark.parametrize("path", ["%00", "a" * 5000, "..%2f..%2fetc%2fpasswd", "'; DROP TABLE incidents;--"])
async def test_strange_addresses_are_just_not_found(client: httpx.AsyncClient, path: str) -> None:
    assert (await client.get(f"/api/incidents/{path}")).status_code == 404


async def test_large_uploads_are_refused(client: httpx.AsyncClient) -> None:
    assert (await client.post("/api/incidents", content=b"x" * 20_000)).status_code == 413


async def test_safety_headers_and_readiness(client: httpx.AsyncClient) -> None:
    ready = await client.get("/readyz")
    assert ready.status_code == 200
    assert "default-src 'self'" in ready.headers["content-security-policy"]
