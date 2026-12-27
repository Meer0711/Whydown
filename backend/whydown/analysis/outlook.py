"""Early warnings: what will fill up soon if nothing changes.

It draws a line through recent readings and gives a range, never a promise. Something that jumps
around, barely moves, or would take more than half a day is left out, because a warning that is
often wrong is soon ignored.
"""

from __future__ import annotations

import asyncio
from itertools import combinations
from statistics import median, quantiles
from typing import Any

from whydown.domain.models import Series
from whydown.domain.ports import Telemetry
from whydown.telemetry.signals import GAUGES, silent_since

HORIZON_MINUTES = 12 * 60
LOOK_AHEAD = 4  # an hour of data says something about the next few hours, not about tomorrow
_WORDS = {
    "cpu": "will be working at its limit",
    "memory": "will run out of memory",
    "connections": "will have no free connections",
    "disk": "will run out of storage space",
    "backlog": "will have a full queue",
}


async def outlook(telemetry: Telemetry) -> list[dict[str, Any]]:
    services = await telemetry.services()
    rows = await asyncio.gather(*(telemetry.series(s.id) for s in services))
    warnings = []
    for service, series in zip(services, rows, strict=True):
        if silent_since(series) is not None:
            continue  # it is already gone
        for s in series:
            if s.name in GAUGES and (found := _full_in(s)):
                now, soonest, latest = found
                warnings.append(
                    {
                        "service": service.id,
                        "measure": s.name,
                        "now": round(now),
                        "soonest_minutes": soonest,
                        "latest_minutes": latest,
                        "text": f"{service.name} {_WORDS[s.name]} in about {_span(soonest, latest)} if nothing changes. "
                        f"It is {now:.0f}% full now.",
                    }
                )
    return sorted(warnings, key=lambda w: float(str(w["soonest_minutes"])))


def _full_in(series: Series) -> tuple[float, int, int] | None:
    points = [(i * series.step_seconds / 60, v) for i, v in enumerate(series.values) if v is not None]
    points = points[len(points) // 3 :]  # recent behaviour matters most
    if len(points) < 12:
        return None
    thin = points[:: max(1, len(points) // 40)]
    # The middle of all pairwise slopes: one odd reading cannot bend it.
    slopes = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in combinations(thin, 2) if b[0] - a[0] >= 3]
    if len(slopes) < 20:
        return None
    low, _, high = quantiles(slopes, n=4)
    slope = median(slopes)
    end = points[-1][0]
    now = median(v + slope * (end - t) for t, v in points[-5:])
    span = points[-1][0] - points[0][0]
    steady = low > 0 and high < slope * 1.8
    if not steady or slope * span < 5 or now >= 97 or now < 40:
        return None
    soonest, latest = (100 - now) / high, (100 - now) / low
    return (
        (now, max(1, round(soonest)), round(latest))
        if latest <= min(HORIZON_MINUTES, LOOK_AHEAD * points[-1][0])
        else None
    )


def _span(low: int, high: int) -> str:
    def words(minutes: int) -> str:
        if minutes == 1:
            return "1 minute"
        return f"{minutes} minutes" if minutes < 90 else f"{minutes / 60:.0f} hours"

    if words(low) == words(high):
        return words(low)
    if (low < 90) == (high < 90):
        return f"{words(low).split()[0]} to {words(high)}"
    return f"{words(low)} to {words(high)}"
