"""Acts like many people using Whydown at once, and checks that nobody is left without an answer.

    python deploy/loadtest.py --visitors 2000 --at-once 200 http://localhost:8001 http://localhost:8002
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time

import httpx

FAULTS = ["payment-release", "cart-memory-full", "bank-down", "order-disk-full", "stock-network", "all-good"]


async def visitor(http: httpx.AsyncClient, site: str, seed: int, times: list[float], problems: list[str]) -> None:
    started = time.perf_counter()
    try:
        reply = await http.post(f"{site}/api/incidents", json={"scenario": random.choice(FAULTS), "seed": seed})
        reply.raise_for_status()
        verdict, last, url = False, "0-0", f"{site}/api/incidents/{reply.json()['id']}/steps"
        for _ in range(12):  # like a browser: after a drop, reconnect and resume from the last step
            try:
                async with http.stream("GET", url, headers={"Last-Event-ID": last}) as stream:
                    async for line in stream.aiter_lines():
                        if line.startswith("id: "):
                            last = line[4:]
                        elif line.startswith('data: {"seq"'):
                            verdict = json.loads(line[6:])["diagnosis"] is not None
            except httpx.HTTPError:
                pass
            if verdict:
                break
            await asyncio.sleep(1)
        if verdict:
            times.append(time.perf_counter() - started)
        else:
            problems.append("no verdict")
    except httpx.HTTPError as error:
        problems.append(type(error).__name__)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sites", nargs="+")
    parser.add_argument("--visitors", type=int, default=1000)
    parser.add_argument("--at-once", type=int, default=100)
    args = parser.parse_args()
    gate, times, problems = asyncio.Semaphore(args.at_once), [], []

    async def one(n: int) -> None:
        async with gate:
            await visitor(http, args.sites[n % len(args.sites)], n, times, problems)

    limits = httpx.Limits(max_connections=args.at_once * 2)
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=120, limits=limits) as http:
        await asyncio.gather(*(one(n) for n in range(args.visitors)))
    total = time.perf_counter() - started
    if len(times) < 2:
        raise SystemExit(f"Almost nobody got an answer. Problems: {problems[:5]}")
    cuts = statistics.quantiles(times, n=100)
    print(json.dumps({
        "visitors": args.visitors, "at_once": args.at_once, "got_an_answer": len(times),
        "problems": {p: problems.count(p) for p in set(problems)}, "answers_per_second": round(len(times) / total, 1),
        "seconds_to_answer": {"half": round(cuts[49], 2), "95_percent": round(cuts[94], 2)},
    }))


asyncio.run(main())
