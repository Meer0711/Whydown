"""Hours, days and weeks: what the long charts show. Built from hourly sums, never from guesses.

A gap stays a gap. An hour without readings is not counted as good or bad.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

HOUR = 3600
CUSTOMERS = ""  # the row for all customers together, counted once at the parts they arrive at
BAD_SHARE = 0.05  # an hour in which at least this share of requests failed counts as trouble
BUCKET_HOURS = {1: 1, 7: 2, 30: 6, 90: 24}  # keeps every chart at 24 to 120 points


@dataclass(frozen=True, slots=True)
class Hour:
    """One part during one hour. `at` is when the hour began. None means it was not measured."""

    at: int
    service: str
    requests: float | None = None  # how many, in the minutes that were measured
    failed: float | None = None
    latency: float | None = None  # milliseconds, averaged
    minutes: float = 60


class _Sum:
    def __init__(self) -> None:
        self.requests = self.failed = self.slow = self.weight = self.minutes = self.judged = 0.0
        self.has_requests = self.has_failed = False
        self.hours = self.bad = 0

    def add(self, h: Hour) -> None:
        self.hours += 1
        self.minutes += h.minutes
        if h.requests is not None:
            self.has_requests = True
            self.requests += h.requests
        if h.requests is not None and h.failed is not None:
            self.has_failed = True
            self.failed += h.failed
            self.judged += h.requests
            self.bad += h.requests > 0 and h.failed / h.requests >= BAD_SHARE
        if h.latency is not None:
            weight = max(h.requests or 0, 1)
            self.slow += h.latency * weight
            self.weight += weight

    @property
    def share(self) -> float | None:
        return self.failed / self.judged if self.has_failed and self.judged else None

    @property
    def latency(self) -> float | None:
        return round(self.slow / self.weight, 1) if self.weight else None

    def view(self) -> dict[str, Any]:
        return {
            "requests": round(self.requests) if self.has_requests else None,
            "failed": round(self.failed) if self.has_failed else None,
            "share": None if self.share is None else round(self.share, 5),
            "latency": self.latency,
            "trouble_hours": self.bad,
            "measured_hours": self.hours,
        }


def summarise(rows: Iterable[Hour], days: int, now: float, part: str = CUSTOMERS) -> dict[str, Any]:
    """`rows` may cover twice the time asked for, so the period before can be compared."""
    size, until = BUCKET_HOURS[days], int(now // HOUR) * HOUR
    start = until - days * 24 * HOUR
    buckets: dict[int, _Sum] = defaultdict(_Sum)
    total, before = _Sum(), _Sum()
    by_part: dict[str, _Sum] = defaultdict(_Sum)
    for h in rows:
        if start <= h.at < until:
            if h.service != CUSTOMERS:
                by_part[h.service].add(h)
            if h.service == part:
                total.add(h)
                buckets[(h.at - start) // (size * HOUR)].add(h)
        elif start - days * 24 * HOUR <= h.at < start and h.service == part:
            before.add(h)
    points = []
    for i in range(days * 24 // size):
        b = buckets.get(i)
        points.append(
            {
                "at": start + i * size * HOUR,
                "failing": None if b is None or b.share is None else round(100 * b.share, 2),
                "latency": b.latency if b else None,
                "per_minute": round(b.requests / b.minutes, 2) if b and b.has_requests and b.minutes else None,
                "hours": b.hours if b else 0,
            }
        )
    worst = sorted(((sid, s) for sid, s in by_part.items() if s.failed >= 1), key=lambda x: (-x[1].bad, -x[1].failed))
    return {
        "days": days,
        "bucket_hours": size,
        "from": start,
        "until": until,
        "points": points,
        "total": total.view(),
        # A comparison with a period that was hardly measured would mislead.
        "before": before.view() if before.hours >= days * 12 else None,
        "worst": [{"id": sid, **s.view()} for sid, s in worst[:8]],
    }


def from_readings(
    start: float, step: float, series: Mapping[str, Mapping[str, Sequence[float | None]]], doors: Sequence[str]
) -> list[Hour]:
    """Hourly sums from an upload. `series` holds the readings by part and measurement."""
    sums: dict[tuple[int, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for sid, by_name in series.items():
        length = max((len(v) for v in by_name.values()), default=0)
        for i in range(length):
            r, e, ms = (_at(by_name.get(name), i) for name in ("requests", "errors", "latency"))
            if r is None and ms is None:
                continue
            for key in (sid, CUSTOMERS) if sid in doors else (sid,):
                s = sums[int((start + i * step) // HOUR) * HOUR, key]
                s["readings"] += 1
                if r is not None:
                    s["asked"] += r * step
                    s["has_asked"] = 1
                    if e is not None:
                        s["failed"] += r * step * min(e, 100) / 100
                        s["has_failed"] = 1
                if ms is not None:
                    weight = max((r or 0) * step, 0.001)
                    s["slow"] += ms * weight
                    s["weight"] += weight
    return [
        Hour(
            at=at,
            service=sid,
            requests=s["asked"] if s["has_asked"] else None,
            failed=s["failed"] if s["has_failed"] else None,
            latency=round(s["slow"] / s["weight"], 2) if s["weight"] else None,
            minutes=min(60, s["readings"] * step / 60 / (len(doors) if sid == CUSTOMERS else 1)),
        )
        for (at, sid), s in sums.items()
    ]


def _at(values: Sequence[float | None] | None, i: int) -> float | None:
    return values[i] if values is not None and i < len(values) else None


# ---- A made-up quarter, so the page can be tried before there is any history ---------------------

EXAMPLE = {
    "name": "Bluegum Outfitters",
    "parts": {
        "storefront": ("Storefront", 50, 180),
        "product-search": ("Product search", 20, 90),
        "pricing": ("Pricing", 30, 40),
        "checkout": ("Checkout", 6, 220),
        "orders": ("Order database", 9, 12),
    },
}
# (days before now, hours long, part at fault, share that failed, what it was)
_TROUBLE = (
    (71.2, 3, "orders", 0.35, "Order database ran out of storage"),
    (52.6, 2, "pricing", 0.5, "A new update broke Pricing"),
    (23.4, 5, "orders", 0.45, "Order database has no free lines left"),
    (12.1, 2, "pricing", 0.6, "A new update broke Pricing"),
    (4.7, 1, "checkout", 0.3, "Checkout ran out of memory"),
)
_FEELS = {
    "orders": ("checkout", "storefront"),
    "pricing": ("product-search", "storefront"),
    "checkout": ("storefront",),
}


def example_hours(now: float) -> list[Hour]:
    until, dice = int(now // HOUR) * HOUR, random.Random(7)
    parts: dict[str, tuple[str, float, float]] = EXAMPLE["parts"]  # type: ignore[assignment]
    rows = []
    for back in range(180 * 24, 0, -1):
        at = until - back * HOUR
        if 40 * 24 < back < 40 * 24 + 9:
            continue  # monitoring was off for a few hours: a gap must look like a gap
        clock = (at // HOUR) % 24
        busy = (0.35 + 0.65 * math.sin(math.pi * clock / 24) ** 2) * (1.35 if (at // 86_400) % 7 in (2, 3) else 1)
        failing: dict[str, float] = {}
        for days, hours, part, share, _ in _TROUBLE:
            if 0 <= days * 24 - back < hours:
                failing[part] = share
                failing |= {p: share * 0.6 for p in _FEELS[part] if p not in failing}
        for sid, (_, rate, ms) in parts.items():
            asked = rate * 60 * 60 * busy * dice.uniform(0.92, 1.08) / 10
            bad = failing.get(sid, dice.uniform(0, 0.002))
            slow = ms * (1 + 0.25 * busy) * dice.uniform(0.95, 1.06) * (2.4 if sid in failing else 1)
            row = Hour(at, sid, asked, asked * bad, round(slow, 1))
            rows.append(row)
            if sid == "storefront":
                rows.append(Hour(at, CUSTOMERS, row.requests, row.failed, row.latency))
    return rows


def example_incidents(now: float) -> list[dict[str, Any]]:
    until = int(now // HOUR) * HOUR
    return [{"at": until - days * 86_400, "headline": what, "incident": None} for days, _, _, _, what in _TROUBLE]
