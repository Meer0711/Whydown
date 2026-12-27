"""Reads every connected system once an hour and keeps the hourly sums, so the long charts can grow.

The first time, it asks the company's monitoring for the past 30 days. Prometheus usually keeps two
weeks or more, so the charts are often useful within minutes of connecting.
"""

from __future__ import annotations

import asyncio
import logging
import time
import zlib
from collections.abc import Awaitable, Callable
from typing import Protocol

import httpx

from whydown.analysis.impact import impact
from whydown.analysis.trends import CUSTOMERS, HOUR, Hour, from_readings
from whydown.companies import Companies
from whydown.connections import Source
from whydown.telemetry.company import BadData, CompanyTelemetry
from whydown.telemetry.live import hourly

log = logging.getLogger("whydown")
LIVE_SYSTEM = "live"
FILL_DAYS, CHUNK_HOURS, CHUNK_SECONDS = 30, 5 * 24, 120
LOOK_SECONDS, RETRY_SECONDS, SETTLE_SECONDS, AT_ONCE = 60, 600, 150, 3


class HistoryStore(Protocol):
    async def save(self, workspace: str, system: str, rows: list[Hour]) -> None: ...
    async def span(self, workspace: str, system: str) -> tuple[int, int] | None: ...
    async def claim(self, workspace: str, now: float) -> bool: ...
    async def collected(self, workspace: str, following: float, problem: str = "") -> None: ...


class Collector:
    def __init__(
        self,
        store: HistoryStore,
        companies: Companies,
        workspaces: Callable[[], Awaitable[list[str]]],
        source: Callable[[str], Awaitable[Source | None]],
    ) -> None:
        self._store, self._companies = store, companies
        self._workspaces, self._source = workspaces, source
        self._gate = asyncio.Semaphore(AT_ONCE)

    async def work(self) -> None:
        while True:
            try:
                await self.round()
            except Exception:
                log.exception("collecting history failed, trying again later")
            await asyncio.sleep(LOOK_SECONDS)

    async def round(self) -> None:
        await asyncio.gather(*(self._one(w) for w in await self._workspaces()))

    async def _one(self, workspace: str) -> None:
        async with self._gate:
            now = time.time()
            if not await self._store.claim(workspace, now):
                return
            try:
                source = await self._source(workspace)
                if source is None:
                    await self._store.collected(workspace, now + HOUR)
                    return
                await self._read(workspace, source, now)
            except (BadData, httpx.HTTPError, TimeoutError, KeyError, ValueError, TypeError) as error:
                log.warning("history of one workspace could not be read: %s", type(error).__name__)
                told = str(error) if isinstance(error, BadData) else "The monitoring system did not answer as expected."
                await self._store.collected(workspace, now + RETRY_SECONDS, told)
                return
            # Shortly after the next full hour, and not everyone in the same second.
            later = zlib.crc32(workspace.encode()) % 240
            await self._store.collected(workspace, (now // HOUR + 1) * HOUR + SETTLE_SECONDS + later)

    async def _read(self, workspace: str, source: Source, now: float) -> None:
        doors = (await impact(await self._companies.look_live(workspace, source)))["doors"]
        end = int(now // HOUR) * HOUR
        known = await self._store.span(workspace, LIVE_SYSTEM)
        start = end - FILL_DAYS * 24 * HOUR
        if known:
            start = max(start, known[1] - HOUR)  # the last hours again, in case readings arrived late
        http, config = source
        # Oldest first. If this stops halfway, the next round goes on from the last hour that was saved.
        while start < end:
            stop = min(start + CHUNK_HOURS * HOUR, end)
            async with asyncio.timeout(CHUNK_SECONDS):
                rows = await hourly(http, config, start, stop)
            if await self._source(workspace) is None:
                return  # disconnected or erased in the meantime, so nothing may be written any more
            await self._store.save(workspace, LIVE_SYSTEM, [*rows, *all_customers(rows, doors)])
            start = stop


def all_customers(rows: list[Hour], doors: list[str]) -> list[Hour]:
    """Adds up the parts where customers arrive, so nobody is counted twice."""
    by_hour: dict[int, list[Hour]] = {}
    for h in rows:
        if h.service in doors:
            by_hour.setdefault(h.at, []).append(h)
    out = []
    for at, found in by_hour.items():
        asked = [h for h in found if h.requests is not None]
        judged = [h for h in asked if h.failed is not None]
        timed = [h for h in asked if h.latency is not None]
        weight = sum(h.requests or 0 for h in timed)
        out.append(
            Hour(
                at=at,
                service=CUSTOMERS,
                requests=sum(h.requests or 0 for h in asked) if asked else None,
                failed=sum(h.failed or 0 for h in judged) if judged else None,
                latency=sum((h.latency or 0) * (h.requests or 0) for h in timed) / weight if weight else None,
            )
        )
    return out


async def upload_hours(telemetry: CompanyTelemetry) -> list[Hour]:
    """What one upload adds to a company's history."""
    services = await telemetry.services()
    series = {s.id: {x.name: x.values for x in await telemetry.series(s.id)} for s in services if not s.external}
    steps = [x.step_seconds for s in services for x in await telemetry.series(s.id)]
    if not steps:
        return []
    return from_readings(telemetry.start, steps[0], series, (await impact(telemetry))["doors"])
