"""Small, explainable statistics: is this measurement abnormal, and since when?

Two rules run through this file. A missing reading is unknown, never zero. And "normal" is only
taken from a time that was normal, or from a healthy day the company sent along.
"""

from __future__ import annotations

from collections.abc import Sequence
from statistics import median

from whydown.domain.models import Health, Series, ServiceState

BASELINE_SHARE = 0.4  # the start of the window is treated as "normal", unless it was already bad
BAD_ERRORS = 4.0  # percent
GAUGES = ("cpu", "memory", "connections", "disk", "backlog")


def _clean(values: Sequence[float | None]) -> list[float]:
    return [v for v in values if v is not None]


def baseline(series: Series) -> float | None:
    """What this measurement looks like on a good day."""
    if series.normal is not None:
        return series.normal
    values = series.values
    early = _clean(values[: int(len(values) * BASELINE_SHARE)])
    if not early:
        return None
    normal = median(early)
    if series.name == "errors":
        # The trouble may have begun before the data did. Errors are never "too low", so the
        # calmest quarter of the window shows better what is normal.
        size = max(len(values) // 4, 5)
        parts = (_clean(values[i : i + size]) for i in range(0, len(values) - size + 1, max(size // 4, 1)))
        calm = min((median(p) for p in parts if len(p) >= 4), default=normal)
        return calm if normal - calm >= 3 else normal
    if series.name == "latency":
        first = _clean(values[: max(int(len(values) * 0.15), 4)])
        if len(first) >= 3 and normal >= median(first) * 1.5:
            return median(first)
    return normal


def current(series: Series) -> float | None:
    """The latest level. If readings stopped, the last level that was seen."""
    seen = _clean(series.values)
    if not seen:
        return None
    if any(v is not None for v in series.values[-4:]):
        return median(_clean(series.values[-series.recent :]))
    # Something that filled up and then died shows it only in its very last readings.
    return max(seen[-2:]) if series.name in GAUGES else median(seen[-3:])


def _spacing(series: Series) -> int:
    """How many slots usually lie between two readings. Some measurements arrive less often."""
    seen = [i for i, v in enumerate(series.values) if v is not None]
    gaps = sorted(b - a for a, b in zip(seen, seen[1:], strict=False))
    return gaps[len(gaps) // 2] if gaps else 1


def silent_since(series: Sequence[Series]) -> float | None:
    """The minute a part stopped reporting, or None if it still does. All its readings must have stopped."""
    last, patience, step = -1, 0, 1
    for s in series:
        seen = max((i for i, v in enumerate(s.values) if v is not None), default=-1)
        last, patience, step = max(last, seen), max(patience, 5, 4 * _spacing(s)), s.step_seconds
        if len(s.values) - 1 - seen < max(5, 4 * _spacing(s)):
            return None
    return round((last + 1) * step / 60, 1) if last >= 0 else None


def onset_minute(series: Series) -> float | None:
    """First minute of the lasting move away from normal, or None if there is none.

    The halfway point between normal and now is used as the threshold, and three readings in a
    row must cross it. That ignores single spikes, which are common in real monitoring data.
    """
    normal, now = baseline(series), current(series)
    if normal is None or now is None or abs(now - normal) < max(abs(normal) * 0.1, 0.5):
        return None
    half = (normal + now) / 2
    rising = now > normal
    run, began = 0, 0
    for index, value in enumerate(series.values):
        if value is None:
            continue
        crossed = (value > half) == rising
        began = index if crossed and run == 0 else began
        run = run + 1 if crossed else 0
        if run == 3:
            return round(began * series.step_seconds / 60, 1)
    return None


def state_from(service: str, series: Sequence[Series]) -> ServiceState:
    """Sum up one service: is it well, slow, failing, nearly full, or can nobody tell?"""
    by_name = {s.name: s for s in series}
    if not by_name:
        return ServiceState(
            service=service, health=Health.NO_DATA, error_rate=0, latency_ms=0, latency_ratio=1, blind=True, unsure=True
        )
    errors = (_now(by_name, "errors") or 0) / 100
    latency = _now(by_name, "latency") or 0
    normal = (baseline(by_name["latency"]) if "latency" in by_name else None) or latency or 1
    ratio = latency / normal if latency else 1.0
    pressure = max((_now(by_name, g) or 0 for g in GAUGES), default=0)
    health = classify(errors, ratio, pressure, _known_errors(by_name))
    silent = silent_since(series)
    if silent is not None and health == Health.OK:
        health = Health.NO_DATA  # it was fine when last seen, which says nothing about now
    return ServiceState(
        service=service,
        health=health,
        error_rate=round(errors, 4),
        latency_ms=latency,
        latency_ratio=round(ratio, 2),
        pressure=pressure,
        silent_since=silent,
        blind=silent is not None or "errors" not in by_name,
        unsure=health == Health.OK and not any(n in by_name for n in ("errors", "latency", *GAUGES)),
    )


def _now(series: dict[str, Series], name: str) -> float | None:
    return current(series[name]) if name in series else None


def _known_errors(by_name: dict[str, Series]) -> float:
    """Some parts always have a few errors, such as wrong passwords. Only trust that if a healthy day shows it."""
    return ((by_name["errors"].normal or 0) / 100) if "errors" in by_name else 0


def classify(error_rate: float, latency_ratio: float, pressure: float, usual_errors: float = 0) -> Health:
    if error_rate >= max(BAD_ERRORS / 100, usual_errors + 0.02 if usual_errors >= 0.02 else 0):
        return Health.FAILING
    if latency_ratio >= 1.5:
        return Health.SLOW
    return Health.STRAINED if pressure >= 90 else Health.OK


def over_time(rows: Sequence[Series], moments: Sequence[int]) -> list[Health]:
    """Health at each moment. A few missing readings are bridged; a longer silence shows as no data."""
    by_name = {s.name: s for s in rows}
    normal = (baseline(by_name["latency"]) if "latency" in by_name else None) or 0
    reach = {s.name: max(3, 4 * _spacing(s)) for s in rows}

    def at(name: str, index: int) -> float | None:
        found = by_name.get(name)
        recent = _clean(found.values[max(0, index - reach[name] + 1) : index + 1]) if found else []
        return median(recent[-3:]) if recent else None

    out = []
    for i in moments:
        seen = {name: at(name, i) for name in by_name}
        if all(v is None for v in seen.values()):
            out.append(Health.NO_DATA)
            continue
        latency = seen.get("latency")
        out.append(
            classify(
                (seen.get("errors") or 0) / 100,
                latency / normal if normal and latency else 1,
                max((seen.get(g) or 0 for g in GAUGES), default=0),
                _known_errors(by_name),
            )
        )
    return out
