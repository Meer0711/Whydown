"""A company's own monitoring data, however it arrives: files, the API, or a live connection.

Everything is turned into one `Bundle`. From there it is investigated exactly like the practice shop.
"""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from math import isfinite
from statistics import median
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from whydown.analysis.advice import advice
from whydown.domain.models import (
    Call,
    CallStats,
    Change,
    Health,
    LogLine,
    Series,
    Service,
    ServiceState,
)
from whydown.investigation.collect import TEAM_UPDATES
from whydown.redact import redact
from whydown.telemetry.signals import BAD_ERRORS, GAUGES, state_from

METRICS = ("requests", "errors", "latency", *GAUGES)
UNITS = {"requests": "per second", "latency": "ms"}
WINDOW_SECONDS = 3600
MIN_READINGS, MAX_READINGS, MAX_SERVICES = 10, 240, 500
_ID = r"^[A-Za-z0-9][A-Za-z0-9._/-]*$"
KINDS = (
    "website", "gateway", "login", "search", "shelf", "sign", "cart", "checkout", "payment", "stock", "delivery",
    "message", "calendar", "video", "files", "database", "memory", "queue", "service", "partner",
)  # fmt: skip
_KINDS: tuple[tuple[str, str], ...] = (
    (r"redis|cache|memcache|session", "memory"),
    (r"kafka|queue|rabbit|sqs|events?$|broker|nats", "queue"),
    (r"postgres|mysql|mongo|(^|-)db$|database|dynamo|records", "database"),
    (r"elastic|search|opensearch", "search"),
    (r"gateway|proxy|ingress|edge|balancer|bff", "gateway"),
    (r"^www|website|storefront|front-?end|web$|^web|mobile", "website"),
    (r"pay|billing|card|checkout", "payment"),
    (r"mail|notif|sms|message", "message"),
    (r"ship|deliver|courier|parcel|dispatch", "delivery"),
    (r"cart|basket", "cart"),
    (r"auth|login|sign-?in|identity|account|user", "login"),
    (r"stock|inventory|warehouse", "stock"),
    (r"book|calendar|appointment|roster|schedul", "calendar"),
    (r"video|stream|media", "video"),
    (r"file|document|report|storage|image", "files"),
    (r"catalog|product", "shelf"),
    (r"recommend|suggest", "sign"),
    (r"order", "checkout"),
)


class BadData(ValueError):
    """The message is shown to the person who sent the data, so it must say what to fix."""


class _Row(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True, coerce_numbers_to_str=True)


class ServiceRow(_Row):
    id: str = Field(pattern=_ID, max_length=60)
    name: str = Field(default="", max_length=40)
    role: str = Field(default="", max_length=200)
    kind: str = Field(default="", max_length=20)
    partner: bool | None = None  # run by another company; assumed when kind is "partner"
    customers: bool = False  # customers use this part directly, so failures are counted here


class CallRow(_Row):
    caller: str = Field(max_length=60)
    callee: str = Field(max_length=60)
    background: bool = False
    error_rate: float | None = Field(default=None, ge=0, le=100)  # percent of these calls that fail
    latency_ratio: float | None = Field(default=None, ge=0)  # 2 means twice as slow as normal


class MetricRow(_Row):
    time: str
    service: str = Field(max_length=60)
    metric: str
    value: float


class NormalRow(_Row):
    """A reading from a healthy day. The same columns as metrics; the time is not needed."""

    service: str = Field(max_length=60)
    metric: str
    value: float


class LogRow(_Row):
    time: str
    service: str = Field(max_length=60)
    level: str = Field(default="INFO", max_length=12)
    message: str


class ChangeRow(_Row):
    time: str
    service: str = Field(max_length=60)
    kind: str = "release"
    summary: str = Field(default="", max_length=300)


class Bundle(BaseModel):
    name: str = Field(default="Your company", max_length=60)
    services: list[ServiceRow] = []
    calls: list[CallRow] = []
    metrics: list[MetricRow]
    normal: list[NormalRow] = []
    logs: list[LogRow] = []
    changes: list[ChangeRow] = []


_TABLES: dict[str, type[_Row]] = {
    "services": ServiceRow,
    "calls": CallRow,
    "metrics": MetricRow,
    "normal": NormalRow,
    "logs": LogRow,
    "changes": ChangeRow,
}


def from_files(files: dict[str, str], name: str = "") -> Bundle:
    """Read CSV files named services, calls, metrics, normal, logs and changes, or one JSON file."""
    if len(files) == 1 and next(iter(files)).lower().endswith(".json"):
        try:
            return Bundle.model_validate_json(next(iter(files.values())))
        except ValidationError as error:
            raise BadData(f"The JSON file: {_first(error)}") from error
    tables: dict[str, list[Any]] = {}
    for filename, text in files.items():
        table = re.sub(r"\.csv$", "", filename.lower().rsplit("/", 1)[-1])
        if table not in _TABLES:
            raise BadData(
                f"I do not know the file '{filename}'. Use these names: {', '.join(_TABLES)}, each ending in .csv."
            )
        tables[table] = _read(filename, text, _TABLES[table])
    if not tables.get("metrics"):
        raise BadData(
            "I need metrics.csv with at least a few readings. The other files are optional but make answers better."
        )
    return Bundle(name=name or "Your company", **tables)


def _read(filename: str, text: str, shape: type[_Row]) -> list[_Row]:
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff")))
    columns = [(c or "").strip().lower() for c in reader.fieldnames or []]
    reader.fieldnames = columns
    missing = [n for n, f in shape.model_fields.items() if f.is_required() and n not in columns]
    if missing:
        raise BadData(f"{filename} needs a column called '{missing[0]}'. I found: {', '.join(columns) or 'nothing'}.")
    rows = []
    for number, raw in enumerate(reader, start=2):
        try:
            rows.append(shape.model_validate({k: v for k, v in raw.items() if k and v not in (None, "")}))
        except ValidationError as error:
            raise BadData(f"{filename}, line {number}: {_first(error)}") from error
    return rows


def _first(error: ValidationError) -> str:
    e = error.errors()[0]
    return f"{'.'.join(str(p) for p in e['loc']) or 'content'}: {e['msg'].lower()}"


def _seconds(text: str) -> float:
    """Accept 2027-01-15T09:30:00Z, Unix seconds, or Unix milliseconds."""
    try:
        number = float(text)
        return number / 1000 if number > 1e11 else number
    except ValueError:
        pass
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as error:
        raise BadData(f"I cannot read the time '{text[:40]}'. Use a form like 2027-01-15T09:30:00Z.") from error
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp()


class CompanyTelemetry:
    """Implements the Telemetry port on top of a bundle."""

    def __init__(self, bundle: Bundle) -> None:
        readings: dict[str, dict[str, dict[float, float]]] = defaultdict(lambda: defaultdict(dict))
        for row in bundle.metrics:
            metric = row.metric.lower()
            if metric not in METRICS:
                raise BadData(f"I do not know the metric '{row.metric}'. Use: {', '.join(METRICS)}.")
            if not isfinite(row.value) or row.value < 0:
                raise BadData(f"'{row.value}' is not a usable value for {row.metric} of {row.service}.")
            readings[row.service][metric][_seconds(row.time)] = row.value
        healthy: dict[tuple[str, str], list[float]] = defaultdict(list)
        for usual in bundle.normal:
            healthy[usual.service, usual.metric.lower()].append(usual.value)
        self._normal = {key: median(values) for key, values in healthy.items()}
        times = sorted({t for metrics in readings.values() for points in metrics.values() for t in points})
        end = times[-1]
        times = [t for t in times if t > end - WINDOW_SECONDS]
        gaps = [b - a for a, b in zip(times, times[1:], strict=False) if b - a >= 1]
        self._step = max(round(median(gaps)) if gaps else 60, round((end - times[0]) / MAX_READINGS), 1)
        self._start = times[0]
        self._count = round((end - times[0]) / self._step) + 1
        if self._count < MIN_READINGS:
            raise BadData(
                f"I need at least {MIN_READINGS} readings over time to know what is normal. I found {self._count}."
            )

        self._services = _services(bundle, set(readings))
        known = {s.id for s in self._services}
        self._series = {s: self._grid(s, readings.get(s, {})) for s in known}
        self._calls = tuple(
            Call(caller=c.caller, callee=c.callee, background=c.background)
            for c in {(c.caller, c.callee): c for c in bundle.calls if c.caller != c.callee}.values()
        )
        self._states = {s: state_from(s, self._series[s]) for s in known}
        self._stats = tuple(self._call_stats(c) for c in bundle.calls if c.caller != c.callee)
        self._logs: dict[str, list[LogLine]] = defaultdict(list)
        for log in bundle.logs:
            if log.service in known and (minute := self._minute(log.time)) is not None:
                self._logs[log.service].append(
                    LogLine(minute=minute, level=log.level.upper(), message=redact(log.message[:2000])[:500])
                )
        self._changes = tuple(
            Change(
                service=c.service,
                minute=m,
                kind=_change_kind(c.kind),
                summary=redact(c.summary),
            )
            for c in bundle.changes
            if c.service in known and (m := self._minute(c.time)) is not None
        )
        # A problem a team reported should show on the map even while its machines look fine.
        for change in self._changes:
            state = self._states[change.service]
            if change.kind in ("stopped", "slowed") and state.health in (Health.OK, Health.NO_DATA):
                self._states[change.service] = state.model_copy(update={"health": Health.STRAINED})
        self.start, self.end = self._start, end
        self.name = bundle.name
        self.minutes = round(self._count * self._step / 60)
        self.knows_normal = bool(self._normal)  # otherwise the start of the data is taken as normal
        self.advice = advice(self._services, self._calls, self._series, self._logs, self._changes, self.minutes)
        stamps = [(x.service, x.time) for x in bundle.logs if x.service in known]
        stamps += [(x.service, x.time) for x in bundle.changes if x.service in known]
        lost = sorted({names for names, at in stamps if self._minute(at) is None})
        missed = sum(self._minute(at) is None for _, at in stamps)
        if stamps and missed > len(stamps) * 0.1:
            self.advice.insert(
                0,
                f"{missed} messages or changes from {', '.join(lost[:3])} do not fall in the time of your measurements, "
                "so they are left out. Check that all files use the same time zone.",
            )
        failing_from_the_start = any(
            (first := [v for v in s.values[:3] if v is not None]) and median(first) >= BAD_ERRORS
            for rows in self._series.values()
            for s in rows
            if s.name == "errors"
        )
        if failing_from_the_start and not self._normal:
            self.advice.append(
                "Add normal.csv, the same readings from a healthy day. The trouble began before your data does."
            )

    def _minute(self, time: str) -> float | None:
        """Minutes since the first reading. None if it falls outside the data."""
        minute = (_seconds(time) - self._start) / 60
        return round(minute, 1) if -5 <= minute <= self._count * self._step / 60 + 5 else None

    def _grid(self, service: str, metrics: dict[str, dict[float, float]]) -> tuple[Series, ...]:
        """Place readings on one shared clock. Gaps stay gaps; nothing is invented."""
        out = []
        for name in METRICS:
            if name not in metrics:
                continue
            slots: list[float | None] = [None] * self._count
            for time, value in sorted(metrics[name].items()):
                index = round((time - self._start) / self._step)
                if 0 <= index < self._count:
                    slots[index] = value
            if any(v is not None for v in slots):
                unit = UNITS.get(name, "%")
                normal = self._normal.get((service, name))
                out.append(Series(name=name, unit=unit, step_seconds=self._step, values=tuple(slots), normal=normal))
        return tuple(out)

    def _call_stats(self, row: CallRow) -> CallStats:
        """Use measured call data if given. Otherwise the callee's own health is the best estimate."""
        below = self._states[row.callee]
        return CallStats(
            caller=row.caller,
            callee=row.callee,
            error_rate=below.error_rate if row.error_rate is None else row.error_rate / 100,
            latency_ratio=below.latency_ratio if row.latency_ratio is None else row.latency_ratio,
        )

    async def services(self) -> Sequence[Service]:
        return self._services

    async def calls(self) -> Sequence[Call]:
        return self._calls

    async def states(self) -> Sequence[ServiceState]:
        return [self._states[s.id] for s in self._services]

    async def series(self, service: str) -> Sequence[Series]:
        return self._series.get(service, ())

    async def logs(self, service: str) -> Sequence[LogLine]:
        return self._logs.get(service, ())

    async def call_stats(self) -> Sequence[CallStats]:
        return self._stats

    async def changes(self) -> Sequence[Change]:
        return self._changes


def _change_kind(kind: str) -> str:
    kind = kind.lower()
    return kind if kind in TEAM_UPDATES else "config" if "conf" in kind else "release"


def _kind(row: ServiceRow) -> str:
    kind = row.kind.lower()
    return kind if kind in KINDS else _guess_kind(row.id)


def _services(bundle: Bundle, measured: set[str]) -> tuple[Service, ...]:
    """Listed services first, then any that only appear in the other files."""
    rows = {s.id: s for s in bundle.services}
    mentioned = sorted(measured | {i for c in bundle.calls for i in (c.caller, c.callee)})
    for sid in mentioned:
        if sid not in rows:
            if not re.match(_ID, sid):
                raise BadData(f"'{sid[:40]}' is not a usable service name. Use letters, numbers and dashes.")
            rows[sid] = ServiceRow(id=sid)
    if len(rows) > MAX_SERVICES:
        raise BadData(
            f"That is {len(rows)} services. The map holds up to {MAX_SERVICES}, so send one product at a time."
        )
    return tuple(
        Service(
            id=r.id,
            name=r.name or re.sub(r"[-_./]+", " ", r.id).strip().capitalize(),
            role=r.role or "No description was given.",
            kind=_kind(r),
            customers=r.customers,
            external=r.partner if r.partner is not None else r.kind.lower() == "partner",
        )
        for r in rows.values()
    )


def _guess_kind(service: str) -> str:
    return next((kind for pattern, kind in _KINDS if re.search(pattern, service.lower())), "service")
