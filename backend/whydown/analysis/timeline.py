"""Replays an hour: how each part was doing at every moment, and what happened when."""

from __future__ import annotations

import asyncio
from typing import Any

from whydown.domain.models import Health
from whydown.domain.ports import Telemetry
from whydown.telemetry.signals import over_time

_LETTER = {Health.OK: "o", Health.SLOW: "s", Health.STRAINED: "t", Health.FAILING: "f", Health.NO_DATA: "n"}
MAX_FRAMES = 120


async def timeline(telemetry: Telemetry) -> dict[str, Any]:
    """Health is one letter per moment, which keeps a map of hundreds of parts small to send."""
    services = await telemetry.services()
    series = await asyncio.gather(*(telemetry.series(s.id) for s in services))
    longest = max((x for rows in series for x in rows), key=lambda x: len(x.values), default=None)
    if longest is None:
        return {"minutes": [], "health": {}, "events": []}
    count, step = len(longest.values), longest.step_seconds
    every = max(1, -(-count // MAX_FRAMES))
    moments = [*range(0, count, every)]
    if moments[-1] != count - 1:
        moments.append(count - 1)
    health = {
        s.id: "".join(_LETTER[h] for h in over_time(rows, moments)) for s, rows in zip(services, series, strict=True)
    }
    names = {s.id: s.name for s in services}
    events = [
        {
            "minute": c.minute,
            "service": c.service,
            "kind": c.kind,
            "text": c.summary or f"{names.get(c.service, c.service)} was changed",
        }
        for c in await telemetry.changes()
    ]
    return {"minutes": [round(i * step / 60, 1) for i in moments], "health": health, "events": events}
