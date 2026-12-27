"""What an outage meant for customers. Counts come from the measurements; money is only estimated."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from statistics import median
from typing import Any

from whydown.domain.models import Series, Service
from whydown.domain.ports import Telemetry
from whydown.telemetry.signals import BAD_ERRORS, baseline, silent_since


async def impact(telemetry: Telemetry) -> dict[str, Any]:
    services, calls = await asyncio.gather(telemetry.services(), telemetry.calls())
    rows = await asyncio.gather(*(telemetry.series(s.id) for s in services))
    parts = [p for s, series in zip(services, rows, strict=True) if (p := _failed(s, series))]
    # Counting every part would count one failed visit many times, so count only where customers
    # arrive: the parts the company marked, or else the parts that nothing else calls.
    marked = {s.id for s in services if s.customers}
    called = {c.callee for c in calls}
    doors = [p for p in parts if (p["id"] in marked if marked else p["id"] not in called or not called)]
    failed, total = sum(p["failed"] for p in doors), sum(p["requests"] for p in doors)
    bad = [p for p in parts if p["since"] is not None]
    since = min((p["since"] for p in bad), default=None)
    length = max((len(s.values) * s.step_seconds / 60 for series in rows for s in series), default=0)
    # If the parts customers use never failed, there is no moment when customers were affected.
    ended = None if any(p["until"] is None for p in bad) else max((p["until"] for p in bad), default=None)
    return {
        "failed": failed,
        "requests": total,
        "share": round(failed / total, 4) if total else 0,
        "started_minute": since,
        "ended_minute": ended,
        "lasted_minutes": round((length if ended is None else ended) - since) if since is not None else 0,
        # The real number is higher if the trouble began before the data, or if readings are missing.
        "at_least": any(p["earlier"] or p["gaps"] for p in doors if p["failed"]),
        "began_earlier": any(p["earlier"] for p in bad),
        "counted_at": [p["name"] for p in doors],
        "parts": sorted((p for p in parts if p["failed"]), key=lambda p: -p["failed"]),
        "doors": [p["id"] for p in doors],
    }


def _failed(service: Service, series: Sequence[Series]) -> dict[str, Any] | None:
    by_name = {s.name: s for s in series}
    if service.external or not {"requests", "errors"} <= by_name.keys():
        return None
    requests, errors = by_name["requests"], by_name["errors"]
    usual = baseline(errors) or 0
    if errors.normal is None and usual >= BAD_ERRORS:
        usual = 0.0  # it was failing all along, so nothing in this data shows a normal level
    bad = _bad_moments(errors.values, usual)
    minutes = requests.step_seconds / 60
    asked = lost = 0.0
    for i, (r, e) in enumerate(zip(requests.values, errors.values, strict=False)):
        if r is None:
            continue
        asked += r * requests.step_seconds
        if e is not None and i in bad:
            lost += r * requests.step_seconds * max(e - usual, 0) / 100
    over = bool(bad) and len(errors.values) - 1 - max(bad) >= 3 and silent_since(series) is None
    missing = sum(requests.values[i] is None or errors.values[i] is None for i in bad)
    return {
        "id": service.id,
        "name": service.name,
        "failed": round(lost),
        "requests": round(asked),
        "worst": round(max((errors.values[i] or 0 for i in bad), default=0), 1),
        "since": round(min(bad) * minutes, 1) if bad else None,
        "until": round((max(bad) + 1) * minutes, 1) if over else None,
        "earlier": bool(bad) and min(bad) <= 1,
        "gaps": bool(bad) and (silent_since(series) is not None or missing > len(bad) * 0.2),
    }


def _bad_moments(values: Sequence[float | None], usual: float) -> set[int]:
    """Moments with clearly more errors than usual, three or more in a row. Single spikes do not count."""
    limit, bad, run = usual + max(2.0, usual), set[int](), list[int]()
    for i in range(len(values)):
        near = [v for v in values[max(i - 1, 0) : i + 2] if v is not None]
        if near and median(near) >= limit:
            run.append(i)
        elif near:
            bad.update(run if len(run) >= 3 else ())
            run = []
    bad.update(run if len(run) >= 3 else ())
    return bad
