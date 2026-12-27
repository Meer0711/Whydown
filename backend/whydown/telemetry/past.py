"""Looks at trouble that is already over, as it was at its worst.

People often open the tool after things have calmed down. If nothing is wrong now but something
was, the same investigation runs on the data as it stood just before the recovery.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from statistics import median

from whydown.domain.models import Call, CallStats, Change, Health, LogLine, Series, Service, ServiceState
from whydown.domain.ports import Telemetry
from whydown.telemetry.signals import over_time, state_from

_BAD = (Health.SLOW, Health.FAILING)
_SHORTEST = 3  # readings in a row; anything briefer is a blip
_PAUSE = 4  # good readings that may lie inside one outage


class AsItWas:
    """Implements the Telemetry port on top of another one, cut off at the end of the trouble."""

    def __init__(self, inner: Telemetry, first: int, last: int, step_seconds: int) -> None:
        self._inner, self._first, self._last = inner, first, last
        self.name = getattr(inner, "name", "")
        self.start_minute = round(first * step_seconds / 60, 1)
        self.end_minute = round((last + 1) * step_seconds / 60, 1)

    async def services(self) -> Sequence[Service]:
        return await self._inner.services()

    async def calls(self) -> Sequence[Call]:
        return await self._inner.calls()

    async def series(self, service: str) -> Sequence[Series]:
        return tuple(self._cut(s) for s in await self._inner.series(service))

    def _cut(self, s: Series) -> Series:
        before = [v for v in s.values[: max(self._first - 1, 0)] if v is not None]
        after = [v for v in s.values[self._last + 3 :] if v is not None]
        calm = before if len(before) >= 5 else after or before
        normal = s.normal if s.normal is not None else median(calm) if calm else None
        recent = min(s.recent, self._last - self._first + 1)
        return s.model_copy(update={"values": s.values[: self._last + 1], "normal": normal, "recent": recent})

    async def states(self) -> Sequence[ServiceState]:
        services = await self._inner.services()
        rows = await asyncio.gather(*(self.series(s.id) for s in services))
        return [state_from(s.id, r) for s, r in zip(services, rows, strict=True)]

    async def call_stats(self) -> Sequence[CallStats]:
        states = {s.service: s for s in await self.states()}
        return [
            c.model_copy(
                update={
                    "error_rate": max(c.error_rate, states[c.callee].error_rate),
                    "latency_ratio": max(c.latency_ratio, states[c.callee].latency_ratio),
                }
            )
            for c in await self._inner.call_stats()
        ]

    async def logs(self, service: str) -> Sequence[LogLine]:
        return [line for line in await self._inner.logs(service) if line.minute <= self.end_minute + 1]

    async def changes(self) -> Sequence[Change]:
        return [c for c in await self._inner.changes() if c.minute <= self.end_minute]


async def earlier_trouble(telemetry: Telemetry) -> AsItWas | None:
    """The latest outage that has ended, or None if something is wrong right now or nothing ever was."""
    states, services = await telemetry.states(), await telemetry.services()
    if any(s.health in _BAD for s in states) or any(c.kind in ("stopped", "slowed") for c in await telemetry.changes()):
        return None
    rows = await asyncio.gather(*(telemetry.series(s.id) for s in services))
    step = max((series[0].step_seconds for series in rows if series), default=60)
    lines = [over_time(series, range(len(series[0].values))) for series in rows if series]
    bad = _runs(lines, _BAD, _SHORTEST)
    if not bad and all(s.health in (Health.OK, Health.NO_DATA) for s in states):
        # Nobody saw errors, but something was full for a while. High CPU alone is not a problem.
        full = [[s for s in series if s.name in ("memory", "connections", "disk", "backlog")] for series in rows]
        lines = [over_time(series, range(len(series[0].values))) for series in full if series]
        bad = _runs(lines, (Health.STRAINED,), _SHORTEST * 2)
    if not bad:
        return None
    first = last = max(bad)
    for i in sorted(bad, reverse=True):
        if first - i > _PAUSE:
            break
        first = i
    return AsItWas(telemetry, first, last, step)


def _runs(lines: Sequence[Sequence[Health]], wanted: tuple[Health, ...], shortest: int) -> set[int]:
    """All moments that lie in a long enough unbroken stretch of these states, at any part."""
    found: set[int] = set()
    for line in lines:
        run: list[int] = []
        for i, health in enumerate([*line, None]):
            if health in wanted:
                run.append(i)
            else:
                found.update(run if len(run) >= shortest else ())
                run = []
    return found
