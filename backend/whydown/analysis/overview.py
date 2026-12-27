"""The numbers behind the overview page and the details of one part. Only what was measured."""

from __future__ import annotations

import asyncio
from typing import Any

from whydown.analysis.impact import impact
from whydown.domain.models import Series
from whydown.domain.ports import Telemetry
from whydown.telemetry.signals import baseline

MOST_LINES = 30


async def overview(telemetry: Telemetry) -> dict[str, Any]:
    states, cost, changes = await asyncio.gather(telemetry.states(), impact(telemetry), telemetry.changes())
    doors = await asyncio.gather(*(telemetry.series(d) for d in cost["doors"]))
    return {
        "states": states,
        "impact": cost,
        "chart": _failing_share([{s.name: s for s in rows} for rows in doors]),
        "events": [{"minute": c.minute, "service": c.service, "kind": c.kind, "text": c.summary} for c in changes],
    }


def _failing_share(doors: list[dict[str, Series]]) -> dict[str, list[float | None]]:
    """What share of customer requests failed at each moment. A gap in the data stays a gap."""
    doors = [d for d in doors if "requests" in d and "errors" in d]
    if not doors:
        return {"minutes": [], "failing": []}
    step, count = doors[0]["errors"].step_seconds, len(doors[0]["errors"].values)
    shares: list[float | None] = []
    for i in range(count):
        seen = [(d["requests"].values[i], d["errors"].values[i]) for d in doors]
        known = [(r, e) for r, e in seen if r is not None and e is not None]
        total = sum(r for r, _ in known)
        shares.append(round(sum(r * e for r, e in known) / total, 2) if total else None)
    return {"minutes": [round(i * step / 60, 1) for i in range(count)], "failing": shares}


async def part_details(telemetry: Telemetry, part: str) -> dict[str, Any] | None:
    services = {s.id: s for s in await telemetry.services()}
    if part not in services:
        return None
    series, logs, changes, calls = await asyncio.gather(
        telemetry.series(part), telemetry.logs(part), telemetry.changes(), telemetry.calls()
    )
    serious = [line for line in logs if line.level.upper() not in ("INFO", "DEBUG", "TRACE")]
    chosen = sorted((serious or list(logs))[-MOST_LINES:], key=lambda line: line.minute)
    return {
        "measures": [
            {
                "name": s.name,
                "unit": s.unit,
                "step_seconds": s.step_seconds,
                "normal": None if (usual := baseline(s)) is None else round(usual, 2),
                "values": [None if v is None else round(v, 2) for v in s.values],
            }
            for s in series
        ],
        "logs": [{"minute": x.minute, "level": x.level, "message": x.message} for x in chosen],
        "changes": [{"minute": c.minute, "kind": c.kind, "text": c.summary} for c in changes if c.service == part],
        "needs": sorted({c.callee for c in calls if c.caller == part}),
        "needed_by": sorted({c.caller for c in calls if c.callee == part}),
    }
