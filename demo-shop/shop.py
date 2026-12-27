"""Fernhollow Market: a small online shop that really runs, so that it can really break.

Every part is its own program. They talk over HTTP, share a PostgreSQL database and a Redis, and
each one measures itself, as a monitoring agent would. A part that is killed simply stops writing.

    python shop.py <part> <folder> <base port> <faults>
"""

from __future__ import annotations

import asyncio
import csv
import os
import random
import resource
import statistics
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
import httpx
import uvicorn
from redis.asyncio import Redis
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

PORTS = {
    name: n
    for n, name in enumerate(
        ["website", "gateway", "catalog", "search", "basket", "checkout", "payments", "stock", "delivery", "card-company", "parcel-courier"]
    )
}
STEP = 10  # seconds between readings
MEMORY_LIMIT = 170 * 1024 * 1024
OUTSIDE = {"card-company", "parcel-courier"}  # other companies: they do not share their measurements

me, folder, base, faults = "", Path(), 0, Path()
answers: list[tuple[bool, float]] = []
http: httpx.AsyncClient
pool: asyncpg.Pool | None = None
redis: Redis
kept: list[object] = []  # what a leak never gives back
busy = 0


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def broken(fault: str) -> bool:
    """The runner switches faults on and off by making and removing small files."""
    return (faults / fault).exists()


def log(level: str, message: str) -> None:
    with (folder / f"{me}.log.csv").open("a", newline="") as f:
        csv.writer(f).writerow([now(), me, level, message[:400]])


async def call(to: str, path: str, timeout: float = 4) -> dict:
    try:
        reply = await http.get(f"http://127.0.0.1:{base + PORTS[to]}{path}", timeout=timeout)
    except httpx.TimeoutException as error:
        log("ERROR", f"GET http://{to}{path} timed out after {timeout * 1000:.0f}ms")
        raise RuntimeError(f"{to} timed out") from error
    except httpx.HTTPError as error:
        log("ERROR", f"GET http://{to}{path} failed: {type(error).__name__}: connection refused")
        raise RuntimeError(f"{to} unreachable") from error
    if reply.status_code >= 500:
        log("WARN", f"GET http://{to}{path} returned {reply.status_code}")
        raise RuntimeError(f"{to} answered {reply.status_code}")
    return reply.json()


async def work(ms: float) -> None:
    await asyncio.sleep(max(random.gauss(ms, ms / 5), 1) / 1000)


# ---- What each part does -------------------------------------------------------------------


async def website(path: str) -> dict:
    await work(12)
    return await call("gateway", f"/{path}")


async def gateway(path: str) -> dict:
    global busy
    if busy >= 6:
        log("ERROR", "shedding load: connect queue overflow, 6 requests already in progress")
        raise RuntimeError("too busy")
    busy += 1
    try:
        await work(6)
        if path == "order":
            return await call("checkout", "/order", 9)
        if path == "search":
            return await call("search", "/search")
        if path == "basket":
            return await call("basket", "/add")
        return await call("catalog", "/list")
    finally:
        busy -= 1


async def catalog(path: str) -> dict:
    await work(14)
    product = {"name": "Sourdough", "cents": 850, "offer": {"percent": 10} if random.random() < 0.4 else None}
    if broken("bad-release"):
        product["price"] = product["cents"] * (100 - product["offer"]["percent"])  # the new version forgot "no offer"
    cached = await redis.get("shelf")
    if cached is None:
        await query("SELECT count(*) FROM stock")
        await redis.set("shelf", "ready", ex=2)
    return {"ok": True}


async def search(path: str) -> dict:
    await work(22)
    if broken("bad-setting"):
        log("ERROR", "invalid config: unknown setting search.index 'products-v3', index not found")
        raise RuntimeError("search is not configured")
    return {"ok": True}


async def basket(path: str) -> dict:
    await work(8)
    if broken("memory-leak"):
        kept.append(bytearray(400_000))
    data = bytearray(6_000_000)  # each visit needs some room to work in
    data[::4096] = b"x" * len(data[::4096])
    await redis.incr("baskets")
    return {"ok": True}


async def checkout(path: str) -> dict:
    await work(10)
    await call("stock", "/reserve")
    await asyncio.gather(call("payments", "/pay", 6), call("delivery", "/quote", 6))
    await redis.rpush("emails", "bad" if broken("bad-message") and not await redis.exists("jammed") else "order")
    if broken("bad-message"):
        await redis.set("jammed", 1)
    return {"ok": True}


async def payments(path: str) -> dict:
    await work(15)
    return await call("card-company", "/charge", 3)


async def stock(path: str) -> dict:
    await work(8)
    if broken("leaky-release"):  # the new version opens its own connection and forgets to close it
        kept.append(await connect())
    await query("UPDATE stock SET left_over = left_over - 1 WHERE id = $1", random.randint(1, 50))
    return {"ok": True}


async def delivery(path: str) -> dict:
    await work(9)
    return await call("parcel-courier", "/quotes", 3)


async def card_company(path: str) -> dict:
    await work(45)
    return {"ok": True}


async def parcel_courier(path: str) -> dict:
    await work(5000 if broken("slow-courier") else 60)
    return {"ok": True}


async def connect() -> asyncpg.Connection:
    return await asyncpg.connect(os.environ["SHOP_DB"], timeout=3)


async def query(sql: str, *values: object) -> None:
    try:
        async with asyncio.timeout(3):
            connection = await connect() if pool is None else await pool.acquire()
            try:
                await connection.execute(sql, *values) if values else await connection.fetch(sql)
            finally:
                await (connection.close() if pool is None else pool.release(connection))
    except TimeoutError as error:
        log("ERROR", "orders-db: timed out waiting for a database connection")
        raise RuntimeError("database timed out") from error


# ---- The program around it -----------------------------------------------------------------


async def handle(request: Request) -> JSONResponse:
    started = time.perf_counter()
    try:
        body, status = await globals()[me.replace("-", "_")](request.url.path.strip("/")), 200
    except RuntimeError as error:  # something we rely on did not work; that call was logged already
        body, status = {"error": str(error)}, 502
    except Exception as error:
        where = traceback.extract_tb(error.__traceback__)[-1]
        log("ERROR", f"Unhandled exception in {where.name} (line {where.lineno}): {type(error).__name__}: {error}")
        body, status = {"error": "internal"}, 500
    answers.append((status < 500, (time.perf_counter() - started) * 1000))
    return JSONResponse(body, status)


def memory_now() -> int:
    return int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")


async def measure() -> None:
    if me in OUTSIDE:
        return
    spent = time.process_time()
    while True:
        await asyncio.sleep(STEP - time.time() % STEP)
        batch, answers[:] = answers[:], []
        used, spent = time.process_time() - spent, time.process_time()
        rows = [("requests", len(batch) / STEP), ("cpu", used / STEP * 100), ("memory", memory_now() / MEMORY_LIMIT * 100)]
        if batch:
            times = sorted(ms for _, ms in batch)
            rows += [
                ("errors", 100 * sum(not ok for ok, _ in batch) / len(batch)),
                ("latency", statistics.quantiles(times, n=20)[-1] if len(times) > 1 else times[0]),
            ]
        with (folder / f"{me}.metrics.csv").open("a", newline="") as f:
            stamp = datetime.fromtimestamp(time.time() // STEP * STEP, UTC).isoformat().replace("+00:00", "Z")
            csv.writer(f).writerows([stamp, me, name, round(min(v, 100) if name in ("cpu", "memory") else v, 2)] for name, v in rows)


async def main() -> None:
    global http, pool, redis
    http = httpx.AsyncClient(limits=httpx.Limits(max_connections=300))
    redis = Redis.from_url(os.environ["SHOP_REDIS"], decode_responses=True)
    if me == "basket":  # the same kind of hard memory limit a container has
        size = int(Path("/proc/self/statm").read_text().split()[0]) * os.sysconf("SC_PAGE_SIZE")
        room = size + MEMORY_LIMIT - memory_now()
        resource.setrlimit(resource.RLIMIT_AS, (room, room))
    log("INFO", f"{me} started")
    server = uvicorn.Server(
        uvicorn.Config(Starlette(routes=[Route("/{path:path}", handle)]), port=base + PORTS[me], log_level="critical")
    )
    await asyncio.gather(server.serve(), measure())


if __name__ == "__main__":
    me, folder, base, faults = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4])
    asyncio.run(main())
