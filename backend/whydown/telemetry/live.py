"""Reads a company's live monitoring: numbers from Prometheus, error messages from Loki.

Read-only: it sends queries and nothing else. The address comes from the server's own settings file,
or from a company's own connection. Those go through infrastructure/outside.py, which only reaches
public addresses, so nobody can use Whydown to look into a private network.

The default queries match the names OpenTelemetry's collector uses for its span metrics and service
graph. Companies with other names replace the queries in the settings file.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

import httpx
from pydantic import BaseModel, SecretStr

from whydown.analysis.trends import Hour
from whydown.telemetry.company import (
    WINDOW_SECONDS,
    BadData,
    Bundle,
    CallRow,
    ChangeRow,
    LogRow,
    MetricRow,
    NormalRow,
    ServiceRow,
)

log = logging.getLogger("whydown")
MOST_BYTES = 30_000_000  # one answer; a normal hour of data is far smaller
WEEKLY = ("requests", "errors", "latency")
_SPANS = "traces_span_metrics"
_GRAPH = "traces_service_graph_request"
_SERVER = 'span_kind="SPAN_KIND_SERVER"'
DEFAULT_QUERIES = {
    "requests": f"sum by (service_name) (rate({_SPANS}_calls_total{{{_SERVER}}}[2m]))",
    "errors": (
        f'100 * sum by (service_name) (rate({_SPANS}_calls_total{{{_SERVER},status_code="STATUS_CODE_ERROR"}}[2m]))'
        f" / sum by (service_name) (rate({_SPANS}_calls_total{{{_SERVER}}}[2m]))"
    ),
    "latency": (
        "histogram_quantile(0.95, sum by (service_name, le) "
        f"(rate({_SPANS}_duration_milliseconds_bucket{{{_SERVER}}}[2m])))"
    ),
}
_CALLS = f"sum by (client, server) (rate({_GRAPH}_total[5m]))"
_CALLS_FAILED = f"100 * sum by (client, server) (rate({_GRAPH}_failed_total[5m])) / {_CALLS}"
_CALLS_SLOW = f"histogram_quantile(0.95, sum by (client, server, le) (rate({_GRAPH}_server_seconds_bucket[5m])))"


class LiveConfig(BaseModel):
    """The settings file. Only `prometheus_url` is required."""

    name: str = "Live system"
    prometheus_url: str
    loki_url: str | None = None
    token: SecretStr | None = None  # sent as a bearer token to both
    service_label: str = "service_name"
    step_seconds: int = 30
    queries: dict[str, str] = {}  # extra or replacement queries, by metric name
    log_query: str = '{service_name=~".+"} |~ "(?i)error|fail|exception|panic|expired|denied|memory|exhausted|full|slot|timeout|timed out|refused|stuck|lag|overflow|throttl"'
    services: list[ServiceRow] = []  # friendlier names and descriptions

    @classmethod
    def from_file(cls, path: Path) -> LiveConfig:
        return cls.model_validate_json(path.read_text())


async def snapshot(http: httpx.AsyncClient, config: LiveConfig, end: float, changes: Sequence[ChangeRow]) -> Bundle:
    """The last hour of the live system as a bundle. Saved, so the evidence never shifts later."""
    api = _Api(http, config, end)
    queries = DEFAULT_QUERIES | config.queries
    try:
        async with asyncio.TaskGroup() as group:
            numbers = {name: group.create_task(api.over_time(query)) for name, query in queries.items()}
            calls, failed = group.create_task(api.now(_CALLS)), group.create_task(api.now(_CALLS_FAILED))
            slow, usual = (
                group.create_task(api.now(_CALLS_SLOW)),
                group.create_task(api.now(_CALLS_SLOW, before=WINDOW_SECONDS * 3 // 4)),
            )
            logs = group.create_task(api.logs())
            usual_week = {name: group.create_task(api.last_week(queries[name])) for name in WEEKLY if name in queries}
    except* (httpx.HTTPError, KeyError, ValueError, TypeError) as problem:
        for each in problem.exceptions:
            log.warning("live monitoring could not be read: %r at %s", each, getattr(each, "request", None))
        raise BadData("I could not read the monitoring system. Check its address and access key.") from problem

    metrics = [
        MetricRow(time=str(at), service=labels[config.service_label], metric=name, value=value)
        for name, task in numbers.items()
        for labels, points in task.result()
        if config.service_label in labels
        for at, value in points
        if value == value  # skip "not a number", which Prometheus sends when there was no traffic
    ]
    if not metrics:
        raise BadData("The monitoring system answered, but no numbers matched. Check the queries in the settings file.")
    broken, now_ms, before_ms = _by_call(failed.result()), _by_call(slow.result()), _by_call(usual.result())
    rows = []
    for labels, _ in calls.result():
        key = (labels.get("client", ""), labels.get("server", ""))
        if not all(key):
            continue
        ratio = now_ms[key] / before_ms[key] if now_ms.get(key) and before_ms.get(key) else None
        rows.append(CallRow(caller=key[0], callee=key[1], error_rate=min(broken.get(key, 0), 100), latency_ratio=ratio))
    return Bundle(
        name=config.name,
        services=config.services,
        calls=rows,
        metrics=metrics,
        logs=logs.result(),
        normal=_normal(usual_week, config.service_label),
        changes=list(changes),
    )


async def hourly(http: httpx.AsyncClient, config: LiveConfig, start: int, end: int) -> list[Hour]:
    """Averages for each full hour between two times. The monitoring system does the adding up."""
    api, queries = _Api(http, config, end), DEFAULT_QUERIES | config.queries
    # "x >= 0" leaves out "not a number", which would spoil the average of a whole hour.
    usual = {k: f"avg_over_time((({queries[k]}) >= 0)[1h:5m])" for k in ("requests", "errors", "latency")}
    lost = f"avg_over_time((({queries['requests']}) * ({queries['errors']}) / 100 >= 0)[1h:5m])"

    async def failed() -> Found:
        try:
            return await api.per_hour(lost, start, end)
        except (httpx.HTTPStatusError, KeyError, ValueError):
            return []  # a company's own queries may not fit together; the averages then have to do

    try:
        async with asyncio.TaskGroup() as group:
            tasks = {k: group.create_task(api.per_hour(q, start, end)) for k, q in usual.items()}
            together = group.create_task(failed())
    except* (httpx.HTTPError, KeyError, ValueError, TypeError) as problem:
        raise BadData(
            "I could not read the history. Your monitoring system may not allow such long questions."
        ) from problem
    label = config.service_label
    seen: dict[str, dict[tuple[str, int], float]] = {}
    for name, task in (*tasks.items(), ("failed", together)):
        seen[name] = {
            # The value at 10:00 describes the hour from 9:00 to 10:00.
            (labels[label], int(at) - 3600): value
            for labels, points in task.result()
            if label in labels
            for at, value in points
            if value == value
        }
    # With the usual queries, a part that never failed simply has no error numbers.
    counts_errors = queries["errors"] == DEFAULT_QUERIES["errors"].replace("service_name", label)
    measured = {service for service, _ in seen["errors"]}
    rows = []
    for service, at in {*seen["requests"], *seen["latency"]}:
        key, rate = (service, at), seen["requests"].get((service, at))
        lost_rate = seen["failed"].get(key)
        if lost_rate is None and rate is not None and key in seen["errors"]:
            lost_rate = rate * min(seen["errors"][key], 100) / 100
        if lost_rate is None and rate is not None and (counts_errors or service in measured):
            lost_rate = 0.0
        rows.append(
            Hour(
                at=at,
                service=service,
                requests=None if rate is None else rate * 3600,
                failed=None if lost_rate is None else lost_rate * 3600,
                latency=seen["latency"].get(key),
            )
        )
    return rows


Point = tuple[float, float]
Found = list[tuple[dict[str, str], list[Point]]]


def _normal(tasks: dict[str, asyncio.Task[Found]], label: str) -> list[NormalRow]:
    """The same hour a week ago shows what is normal for this time of the week, unless it was a bad hour too."""
    rows = []
    for name, task in tasks.items():
        for labels, points in task.result():
            values = [v for _, v in points if v == v]
            if label in labels and len(values) >= 10 and not (name == "errors" and median(values) >= 10):
                rows.append(NormalRow(service=labels[label], metric=name, value=median(values)))
    return rows


def _by_call(result: list[tuple[dict[str, str], list[Point]]]) -> dict[tuple[str, str], float]:
    return {
        (labels.get("client", ""), labels.get("server", "")): points[-1][1]
        for labels, points in result
        if points and points[-1][1] == points[-1][1]
    }


class _Api:
    def __init__(self, http: httpx.AsyncClient, config: LiveConfig, end: float) -> None:
        self._http, self._config, self._end = http, config, end
        token = config.token.get_secret_value() if config.token else ""
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}

    async def _get(self, url: str, params: dict[str, Any], wait: float = 20) -> list[Any]:
        size, pieces = 0, []
        async with self._http.stream("GET", url, params=params, headers=self._headers, timeout=wait) as reply:
            reply.raise_for_status()
            async for piece in reply.aiter_bytes():
                size += len(piece)
                if size > MOST_BYTES:
                    raise ValueError("the answer is too large")
                pieces.append(piece)
        found = json.loads(b"".join(pieces))
        result: list[Any] = found["data"]["result"]
        return result

    async def last_week(self, query: str) -> Found:
        try:
            return await self.over_time(query, before=7 * 86_400)
        except (httpx.HTTPError, KeyError, ValueError):
            return []  # a nice extra, and many systems keep less than a week

    async def over_time(self, query: str, before: int = 0) -> Found:
        url = f"{self._config.prometheus_url.rstrip('/')}/api/v1/query_range"
        window = {
            "start": self._end - before - WINDOW_SECONDS,
            "end": self._end - before,
            "step": self._config.step_seconds,
        }
        rows = await self._get(url, {"query": query, **window})
        return [(r["metric"], [(float(t), float(v)) for t, v in r["values"]]) for r in rows]

    async def per_hour(self, query: str, start: int, end: int) -> Found:
        url = f"{self._config.prometheus_url.rstrip('/')}/api/v1/query_range"
        rows = await self._get(url, {"query": query, "start": start + 3600, "end": end, "step": 3600}, wait=60)
        return [(r["metric"], [(float(t), float(v)) for t, v in r["values"]]) for r in rows]

    async def now(self, query: str, before: int = 0) -> list[tuple[dict[str, str], list[Point]]]:
        url = f"{self._config.prometheus_url.rstrip('/')}/api/v1/query"
        rows = await self._get(url, {"query": query, "time": self._end - before})
        return [(r["metric"], [(float(r["value"][0]), float(r["value"][1]))]) for r in rows]

    async def logs(self) -> list[LogRow]:
        if not self._config.loki_url:
            return []
        url = f"{self._config.loki_url.rstrip('/')}/loki/api/v1/query_range"
        window = {"start": int((self._end - WINDOW_SECONDS) * 1e9), "end": int(self._end * 1e9)}
        try:
            rows = await self._get(url, {"query": self._config.log_query, "limit": 5000, **window})
        except (httpx.HTTPError, KeyError, ValueError) as error:
            # During an outage the log system may be struggling too. Numbers alone still help.
            log.warning("continuing without logs: %r", error)
            return []
        return [
            LogRow(
                time=datetime.fromtimestamp(int(at) / 1e9, UTC).isoformat(),
                service=row["stream"].get(self._config.service_label, "unknown"),
                level=row["stream"].get("level", row["stream"].get("detected_level", "ERROR"))[:12],
                message=line,
            )
            for row in rows
            for at, line in row["values"]
        ]
