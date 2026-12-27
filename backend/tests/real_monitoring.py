"""Checks the live connection against real Prometheus and Loki programs, not stand-ins.

    python tests/real_monitoring.py /path/to/prometheus-folder /path/to/loki

Fills both with the last hour of a made-up company, using the same metric names OpenTelemetry uses,
then connects the way a real company would. Exits with an error if the answer is wrong.
"""

from __future__ import annotations

import asyncio
import json
import math
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import httpx

from whydown.companies import sample_files
from whydown.investigation.evidence_reasoner import EvidenceReasoner
from whydown.investigation.graph import Investigator
from whydown.telemetry.company import ChangeRow, CompanyTelemetry, _seconds, from_files
from whydown.telemetry.live import LiveConfig, snapshot

BUCKETS = (2, 4, 6, 8, 10, 50, 100, 200, 400, 800, 1000, 1400, 2000, 5000, 10000, 15000, math.inf)
EXPECTED = {
    "outfitters-order-database-jam": "orders-postgres",
    "outfitters-courier-outage": "courier-api",
    "outfitters-bad-price-update": "pricing",
    "clinics-roster-memory": "doctor-rosters",
}


def share_below(limit: float, typical: float) -> float:
    return 0.5 * (1 + math.erf(math.log(limit / typical) / (0.35 * math.sqrt(2)))) if limit < math.inf else 1.0


def openmetrics(sample: str, shift: float) -> str:
    """Turn the sample into counters and histograms, as a real collector would have recorded it."""
    bundle = from_files(sample_files(sample))
    rows: dict[str, dict[float, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for m in bundle.metrics:
        rows[m.service][_seconds(m.time) + shift][m.metric] = m.value
    partners = {s.id for s in bundle.services if s.kind == "partner"}
    out: dict[str, list[str]] = defaultdict(list)

    def emit(family: str, name: str, labels: str, value: float, at: float) -> None:
        out[family].append(f"{name}{{{labels}}} {value:.4f} {at:.0f}")

    targets = [(f'service_name="{s}",span_kind="SPAN_KIND_SERVER"', s, "span") for s in rows if s not in partners]
    targets += [(f'client="{c.caller}",server="{c.callee}"', c.callee, "call") for c in bundle.calls]
    for labels, service, shape in targets:
        good = bad = 0.0
        buckets = [0.0] * len(BUCKETS)
        for at, row in sorted(rows[service].items()):
            count = row["requests"] * 60
            good, bad = good + count * (1 - row["errors"] / 100), bad + count * row["errors"] / 100
            for i, limit in enumerate(BUCKETS):
                buckets[i] += count * share_below(limit, row["latency"] / 1.6)
            if shape == "span":
                emit(
                    "traces_span_metrics_calls",
                    "traces_span_metrics_calls_total",
                    f'{labels},status_code="STATUS_CODE_UNSET"',
                    good,
                    at,
                )
                emit(
                    "traces_span_metrics_calls",
                    "traces_span_metrics_calls_total",
                    f'{labels},status_code="STATUS_CODE_ERROR"',
                    bad,
                    at,
                )
                family, scale = "traces_span_metrics_duration_milliseconds", 1.0
                for gauge in row.keys() - {"requests", "errors", "latency"}:
                    emit(
                        f"service_{gauge}_percent",
                        f"service_{gauge}_percent",
                        f'service_name="{service}"',
                        row[gauge],
                        at,
                    )
            else:
                emit("traces_service_graph_request", "traces_service_graph_request_total", labels, good + bad, at)
                emit(
                    "traces_service_graph_request_failed", "traces_service_graph_request_failed_total", labels, bad, at
                )
                family, scale = "traces_service_graph_request_server_seconds", 1000.0
            for limit, value in zip(BUCKETS, buckets, strict=True):
                le = "+Inf" if limit == math.inf else str(limit / scale)
                emit(family, f"{family}_bucket", f'{labels},le="{le}"', value, at)
            emit(family, f"{family}_count", labels, good + bad, at)
            emit(family, f"{family}_sum", labels, good + bad, at)
    kinds = {
        f: "histogram" if "duration" in f or "seconds" in f else "gauge" if f.startswith("service_") else "counter"
        for f in out
    }
    return "".join(f"# TYPE {f} {kinds[f]}\n" + "\n".join(lines) + "\n" for f, lines in out.items()) + "# EOF\n"


async def wait_for(http: httpx.AsyncClient, url: str) -> None:
    for _ in range(120):
        try:
            if (await http.get(url)).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(0.5)
    raise SystemExit(f"{url} did not start")


async def check(sample: str, prometheus: Path, loki: Path, work: Path) -> bool:
    files = sample_files(sample)
    bundle = from_files(files)
    now = time.time()
    shift = now - max(_seconds(m.time) for m in bundle.metrics)
    (work / "data.txt").write_text(openmetrics(sample, shift))
    subprocess.run(
        [prometheus / "promtool", "tsdb", "create-blocks-from", "openmetrics", work / "data.txt", work / "prom"],
        check=True,
        capture_output=True,
    )  # noqa: S603, ASYNC221
    (work / "prometheus.yml").write_text("global: {}\n")
    (work / "loki.yml").write_text(json.dumps({
        "auth_enabled": False,
        "server": {"http_listen_port": 3199, "grpc_listen_address": "127.0.0.1", "grpc_listen_port": 9197, "log_level": "error"},
        "common": {"ring": {"instance_addr": "127.0.0.1", "kvstore": {"store": "inmemory"}}, "replication_factor": 1, "path_prefix": str(work / "loki")},
        "schema_config": {"configs": [{"from": "2024-01-01", "store": "tsdb", "object_store": "filesystem", "schema": "v13", "index": {"prefix": "i_", "period": "24h"}}]},
        "storage_config": {"filesystem": {"directory": str(work / "chunks")}},
        "frontend": {"address": "127.0.0.1"},
        "analytics": {"reporting_enabled": False},
    }))  # fmt: skip
    commands = [
        [
            prometheus / "prometheus",
            f"--config.file={work}/prometheus.yml",
            f"--storage.tsdb.path={work}/prom",
            "--web.listen-address=127.0.0.1:9199",
        ],
        [loki, f"-config.file={work}/loki.yml"],
    ]
    running = [
        subprocess.Popen(c, env={"PATH": "/usr/bin"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for c in commands
    ]  # noqa: S603, ASYNC220
    try:
        async with httpx.AsyncClient(timeout=60) as http:
            await wait_for(http, "http://127.0.0.1:9199/-/ready")
            await wait_for(http, "http://127.0.0.1:3199/ready")
            streams: dict[str, list[list[str]]] = defaultdict(list)
            for log in sorted(bundle.logs, key=lambda x: _seconds(x.time)):
                streams[log.service].append([str(int((_seconds(log.time) + shift) * 1e9)), log.message])
            body = {"streams": [{"stream": {"service_name": s}, "values": v} for s, v in streams.items()]}
            (await http.post("http://127.0.0.1:3199/loki/api/v1/push", json=body)).raise_for_status()
            config = LiveConfig(
                prometheus_url="http://127.0.0.1:9199", loki_url="http://127.0.0.1:3199", step_seconds=60,
                queries={g: f"service_{g}_percent" for g in ("cpu", "memory", "connections", "disk", "backlog")},
                services=bundle.services,
            )  # fmt: skip
            changes = [
                ChangeRow(time=str(_seconds(c.time) + shift), service=c.service, kind=c.kind, summary=c.summary)
                for c in bundle.changes
            ]
            started = time.perf_counter()
            live = CompanyTelemetry(await snapshot(http, config, now, changes))
            rules = EvidenceReasoner()
            steps = [s async for s in Investigator(rules, rules).run(live)]
            took = time.perf_counter() - started
        found = steps[-1].diagnosis
        assert found
        right = found.service == EXPECTED[sample]
        parts, calls = len(await live.services()), len(await live.calls())
        print(
            f"{'RIGHT' if right else 'WRONG'} {sample}: {found.headline} | {parts} parts, {calls} links, {took:.1f}s | {found.evidence_ids}"
        )
        return right
    finally:
        for process in running:
            process.kill()
            process.wait()


async def main() -> None:
    results = []
    for sample in EXPECTED:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
            results.append(await check(sample, Path(sys.argv[1]), Path(sys.argv[2]), Path(work)))
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    asyncio.run(main())
