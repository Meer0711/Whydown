"""Checks the 30-day charts against a real Prometheus that holds 40 days.

    python tests/real_month.py /path/to/prometheus-folder

Prints what Whydown found next to what was put in.
"""

import asyncio
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

import httpx

T = pathlib.Path(sys.argv[1])
w = pathlib.Path(tempfile.mkdtemp())
now = int(time.time()) // 300 * 300
out = ["# TYPE traces_span_metrics_calls counter"]
D = 40 * 86400
for svc, rate in (("web", 3.0), ("db", 7.0)):
    for code in ("UNSET", "ERROR"):
        if svc == "db" and code == "ERROR":
            continue
        total = 0.0
        for t in range(now - D, now + 1, 60):
            bad = 0.4 if svc == "web" and now - 10 * 86400 <= t < now - 10 * 86400 + 7200 else 0
            total += 60 * rate * (bad if code == "ERROR" else 1 - bad)
            if not (now - 20 * 86400 <= t < now - 20 * 86400 + 6 * 3600):
                out.append(
                    f'traces_span_metrics_calls_total{{service_name="{svc}",span_kind="SPAN_KIND_SERVER",status_code="STATUS_CODE_{code}"}} {total:.1f} {t}'
                )
(w / "d.txt").write_text("\n".join(out) + "\n# EOF\n")
subprocess.run(
    [T / "promtool", "tsdb", "create-blocks-from", "openmetrics", w / "d.txt", w / "p"], check=True, capture_output=True
)
(w / "c.yml").write_text("global: {}\n")
p = subprocess.Popen(
    [
        T / "prometheus",
        f"--config.file={w}/c.yml",
        f"--storage.tsdb.path={w}/p",
        "--storage.tsdb.retention.time=60d",
        "--web.listen-address=127.0.0.1:9599",
        "--log.level=error",
    ]
)


async def main():
    async with httpx.AsyncClient() as h:
        for _ in range(60):
            try:
                if (await h.get("http://127.0.0.1:9599/-/ready")).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
        live = w / "live.json"
        live.write_text(json.dumps({"name": "Month", "prometheus_url": "http://127.0.0.1:9599"}))
        env = {**os.environ, "WHYDOWN_LIVE_CONFIG": str(live), "WHYDOWN_DATABASE_URL": f"sqlite+aiosqlite:///{w}/m.db"}
        a = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "whydown.main:app", "--port", "8041", "--log-level", "warning"],
            env=env,
            cwd=pathlib.Path(__file__).parents[1],
        )
        try:
            t0 = time.time()
            while time.time() - t0 < 120:
                await asyncio.sleep(1)
                try:
                    r = (await h.get("http://127.0.0.1:8041/api/companies/live/trends?days=30", timeout=30)).json()
                except httpx.HTTPError:
                    continue
                if r.get("collecting") and (r["collecting"]["done"] or r["collecting"]["problem"]):
                    break
            print("filled in", round(time.time() - t0, 1), "s", r["collecting"], r["total"], "worst", r["worst"][:2])
            print("expected about", dict(requests=round((30 * 24 - 6) * 3600 * 3), failed=round(7200 * 3 * 0.4)))
            print(
                "gap buckets",
                [p["hours"] for p in r["points"]].count(0),
                "max failing",
                max(p["failing"] or 0 for p in r["points"]),
            )
            for q in ("How was the last month?", "Which part fails most?"):
                print(
                    (
                        await h.post(
                            "http://127.0.0.1:8041/api/chat", json={"question": q, "company": "live"}, timeout=30
                        )
                    ).json()["turn"]["text"]
                )
        finally:
            a.terminate()


asyncio.run(main())
p.terminate()
