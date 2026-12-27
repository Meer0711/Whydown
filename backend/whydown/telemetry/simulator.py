"""A pretend online shop that produces realistic metrics, logs, call data and change history.

The same scenario and seed always give the same data, so every result can be reproduced.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from whydown.domain.models import (
    Call,
    CallStats,
    Change,
    LogLine,
    Series,
    Service,
    ServiceState,
)
from whydown.domain.scenarios import BY_ID, Scenario
from whydown.domain.shop import CALLS, SERVICES
from whydown.telemetry.signals import state_from

STEP_SECONDS = 30
POINTS = 60  # half an hour

_SELF_MS = {
    "storefront": 40,
    "gateway": 12,
    "search": 45,
    "catalog": 30,
    "recommend": 35,
    "cart": 15,
    "checkout": 40,
    "payments": 60,
    "stock": 25,
    "delivery": 80,
    "email": 30,
    "products-db": 8,
    "orders-db": 9,
    "cart-memory": 2,
    "bank": 180,
}
_RPS = {
    "storefront": 420,
    "gateway": 640,
    "search": 120,
    "catalog": 260,
    "recommend": 110,
    "cart": 90,
    "checkout": 24,
    "payments": 22,
    "stock": 26,
    "delivery": 24,
    "email": 20,
    "products-db": 410,
    "orders-db": 48,
    "cart-memory": 180,
    "bank": 22,
}
_GAUGES = {
    "products-db": ("connections", "disk"),
    "orders-db": ("connections", "disk"),
    "email": ("backlog",),
}
_GAUGE_NORMAL = {"cpu": 34.0, "memory": 52.0, "connections": 36.0, "disk": 58.0, "backlog": 3.0}
_ROUTINE_LOGS = (
    ("INFO", "health check passed"),
    ("INFO", "configuration reloaded, no changes"),
    ("WARN", "slow request logged for sampling"),
    ("INFO", "background cleanup finished"),
)


@dataclass(frozen=True, slots=True)
class _Impact:
    errors: float
    extra_ms: float


class SimulatedShop:
    """Implements the Telemetry port."""

    def __init__(self, scenario: str, seed: int = 0, hard: bool = False) -> None:
        self._scenario: Scenario = BY_ID[scenario]
        self._rng = random.Random(f"{scenario}:{seed}:{hard}")
        self._hard = hard
        self._start = self._rng.randint(28, 42)  # the reading where the fault begins
        self._impact = self._spread()
        self._series = {s.id: self._make_series(s) for s in SERVICES}
        self._changes = self._make_changes()
        self._logs = {s.id: self._make_logs(s) for s in SERVICES}
        self._stats = self._make_call_stats()
        if hard:
            self._remove_some_data()

    # ---- Telemetry port -------------------------------------------------------------------

    async def services(self) -> Sequence[Service]:
        return SERVICES

    async def calls(self) -> Sequence[Call]:
        return CALLS

    async def series(self, service: str) -> Sequence[Series]:
        return self._series.get(service, ())

    async def logs(self, service: str) -> Sequence[LogLine]:
        return self._logs.get(service, ())

    async def call_stats(self) -> Sequence[CallStats]:
        return self._stats

    async def changes(self) -> Sequence[Change]:
        return self._changes

    async def states(self) -> Sequence[ServiceState]:
        return [state_from(s.id, self._series[s.id]) for s in SERVICES]

    # ---- How a fault spreads --------------------------------------------------------------

    def _spread(self) -> dict[str, _Impact]:
        """Work outwards from the faulty service to everything that depends on it."""
        sc = self._scenario
        impact: dict[str, _Impact] = {}

        def visit(service: str) -> _Impact:
            if service in impact:
                return impact[service]
            errors = sc.errors if service == sc.service else 0.0
            extra = _SELF_MS[service] * (sc.slowdown - 1) if service == sc.service else 0.0
            for call in CALLS:
                if call.caller != service or call.background:
                    continue
                below = visit(call.callee)
                share = _RPS[call.callee] / _RPS[service] if service in ("gateway", "storefront") else 1.0
                share = min(share, 1.0)
                errors += below.errors * share * 0.92
                extra += max(below.extra_ms, 0.0) * max(share, 0.25)
                if sc.broken_call == (call.caller, call.callee):
                    errors += 0.34
            impact[service] = _Impact(min(errors, 0.97), extra)
            return impact[service]

        for s in SERVICES:
            visit(s.id)
        return impact

    def _progress(self, index: int) -> float:
        if index < self._start:
            return 0.0
        ramp = 9 if self._scenario.gradual else 2
        return min((index - self._start + 1) / ramp, 1.0)

    def _make_series(self, service: Service) -> tuple[Series, ...]:
        rng, sc, sid = self._rng, self._scenario, service.id
        impact = self._impact[sid]
        noise = 0.09 if self._hard else 0.05
        normal_ms = self._normal_ms(sid)
        busy = sc.traffic if sid in ("storefront", "gateway") else 1 + (sc.traffic - 1) * 0.2
        rows: dict[str, list[float]] = {"errors": [], "latency": [], "requests": []}
        gauges = () if service.external else ("cpu", "memory", *_GAUGES.get(sid, ()))
        rows |= {g: [] for g in gauges}
        decoy = self._hard and rng.random() < 0.12 and sid != sc.service
        # Resource use starts to climb a little before customers feel it, as in real leaks.
        lead = 3 if sc.gradual else 0
        for i in range(POINTS):
            p = self._progress(i)
            wobble = rng.gauss(1, noise)
            rows["errors"].append(round(min(max(rng.gauss(0.4, 0.15), 0) + 100 * impact.errors * p * wobble, 100), 2))
            rows["latency"].append(round(max(normal_ms * wobble + impact.extra_ms * p * rng.gauss(1, noise), 1), 1))
            rows["requests"].append(round(_RPS[sid] * (1 + (busy - 1) * p) * rng.gauss(1, noise), 1))
            for g in gauges:
                level = _GAUGE_NORMAL[g] + rng.gauss(0, 2.2)
                target = sc.gauges.get(g) if sid == sc.service else None
                if target is not None:
                    level += (target - level) * self._progress(i + lead)
                elif decoy and g == "cpu" and i > self._start - 6:
                    level = 78 + rng.gauss(0, 2)
                rows[g].append(round(min(max(level, 0), 100), 1))
        units = {"errors": "%", "latency": "ms", "requests": "per second"}
        return tuple(
            Series(name=k, unit=units.get(k, "%"), step_seconds=STEP_SECONDS, values=tuple(v)) for k, v in rows.items()
        )

    def _normal_ms(self, service: str) -> float:
        below = [self._normal_ms(c.callee) for c in CALLS if c.caller == service and not c.background]
        return _SELF_MS[service] + (max(below) if below else 0)

    # ---- Logs, changes and calls ----------------------------------------------------------

    def _minute(self, index: float) -> float:
        return round(index * STEP_SECONDS / 60, 1)

    def _make_logs(self, service: Service) -> tuple[LogLine, ...]:
        if service.external:
            return ()
        rng, sc = self._rng, self._scenario
        lines = [
            LogLine(minute=self._minute(rng.uniform(0, POINTS)), level=level, message=text)
            for level, text in rng.sample(_ROUTINE_LOGS, 2)
        ]
        if service.id == sc.service:
            for n, text in enumerate(sc.logs):
                lines.append(LogLine(minute=self._minute(self._start + n), level="ERROR", message=text))
        for call in CALLS:
            if call.caller != service.id or call.background:
                continue
            broken = sc.broken_call == (call.caller, call.callee)
            if broken:
                text = f"connection reset by peer while calling {call.callee}"
            elif self._impact[call.callee].errors > 0.04:
                text = f"call to {call.callee} failed or timed out"
            else:
                continue
            lines.append(LogLine(minute=self._minute(self._start + 1), level="ERROR", message=text))
        return tuple(sorted(lines, key=lambda line: line.minute))

    def _make_changes(self) -> tuple[Change, ...]:
        rng, sc = self._rng, self._scenario
        changes = []
        if sc.change and sc.service:
            kind, summary = sc.change
            changes.append(
                Change(
                    service=sc.service,
                    minute=self._minute(self._start - 1),
                    kind=kind,
                    summary=summary,
                )
            )
        # Unrelated releases happen all the time. A good investigator must not blame them.
        bystanders = [s.id for s in SERVICES if s.id != sc.service and not s.external]
        for other in rng.sample(bystanders, 2 if self._hard else 1):
            close = self._hard and rng.random() < 0.6
            at = self._start - rng.randint(1, 4) if close else rng.randint(1, 20)
            changes.append(
                Change(
                    service=other,
                    minute=self._minute(at),
                    kind="release",
                    summary=f"{other}: routine update",
                )
            )
        return tuple(sorted(changes, key=lambda c: c.minute))

    def _make_call_stats(self) -> tuple[CallStats, ...]:
        stats = []
        for call in CALLS:
            below = self._impact[call.callee]
            errors, ratio = below.errors, 1 + below.extra_ms / self._normal_ms(call.callee)
            if self._scenario.broken_call == (call.caller, call.callee):
                errors = 0.34
            errors = 0.004 + errors * self._rng.gauss(1, 0.04)
            stats.append(
                CallStats(
                    caller=call.caller,
                    callee=call.callee,
                    error_rate=round(min(max(errors, 0), 1), 4),
                    latency_ratio=round(ratio * self._rng.gauss(1, 0.04), 2),
                )
            )
        return tuple(stats)

    def _remove_some_data(self) -> None:
        """Real monitoring has holes: lost logs, gaps, and services nobody instrumented."""
        rng = self._rng
        for sid, series in self._series.items():
            self._series[sid] = tuple(
                s.model_copy(update={"values": tuple(None if rng.random() < 0.1 else v for v in s.values)})
                for s in series
            )
        if self._scenario.service and rng.random() < 0.3:
            self._logs[self._scenario.service] = ()
        if rng.random() < 0.25:
            self._series[rng.choice([s.id for s in SERVICES if s.id != "storefront"])] = ()
