"""Runs the shop, sends it customers, breaks it on purpose, and saves what its monitoring saw.

    python record.py <story> <output folder> [--port 9100] [--minutes 10]

Needs PostgreSQL (initdb and pg_ctl) and redis-server. Nothing in the saved files is written by
hand except the names of the parts and the notes about releases.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
import httpx
from redis.asyncio import Redis

HERE = Path(__file__).parent
STEP = 10
PARTS = ["website", "gateway", "catalog", "search", "basket", "checkout", "payments", "stock", "delivery", "card-company", "parcel-courier"]
SERVICES = [
    ("website", "Website", "website", "Where customers browse and buy.", "", "true"),
    ("gateway", "Front door", "gateway", "Sends every request to the right place.", "", ""),
    ("catalog", "Product shelf", "shelf", "Shows products and prices.", "", ""),
    ("search", "Search", "search", "Finds products by name.", "", ""),
    ("basket", "Basket", "cart", "Remembers what people want to buy.", "", ""),
    ("checkout", "Checkout", "checkout", "Turns a basket into an order.", "", ""),
    ("payments", "Payments", "payment", "Takes the money.", "", ""),
    ("stock", "Stock room", "stock", "Reserves the items of an order.", "", ""),
    ("delivery", "Delivery", "delivery", "Works out delivery dates and prices.", "", ""),
    ("emails", "Order emails", "message", "Sends a confirmation after each order.", "", ""),
    ("email-queue", "Email queue", "queue", "Holds emails until they are sent.", "", ""),
    ("orders-db", "Order database", "database", "Keeps every order and the stock count.", "", ""),
    ("cache", "Quick memory", "memory", "Keeps often-used answers close by.", "", ""),
    ("card-company", "Card company", "partner", "An outside company that charges cards.", "true", ""),
    ("parcel-courier", "Parcel courier", "partner", "An outside company that delivers.", "true", ""),
]
CALLS = [
    ("website", "gateway"), ("gateway", "catalog"), ("gateway", "search"), ("gateway", "basket"), ("gateway", "checkout"),
    ("catalog", "cache"), ("catalog", "orders-db"), ("basket", "cache"), ("checkout", "stock"), ("checkout", "payments"),
    ("checkout", "delivery"), ("stock", "orders-db"), ("payments", "card-company"), ("delivery", "parcel-courier"),
]  # fmt: skip
BACKGROUND = [("checkout", "email-queue"), ("emails", "email-queue")]

# story: (fault switches, release notes at the moment it breaks, visits per second before and after)
STORIES: dict[str, tuple[list[str], list[tuple[str, str, str]], int, int]] = {
    "healthy": ([], [("search", "release", "search 4.2.1: routine update")], 14, 14),
    "busy-day": ([], [("website", "release", "website 9.0: weekend sale banner")], 9, 20),
    "bad-release": (["bad-release"], [("catalog", "release", "catalog 7.3.0: show special offers on the shelf")], 14, 14),
    "leaky-release": (["leaky-release"], [("stock", "release", "stock 2.8.0: faster reservations")], 14, 14),
    "memory-leak": (["memory-leak"], [("delivery", "release", "delivery 3.1.4: routine update")], 14, 14),
    "slow-courier": (["slow-courier"], [("payments", "release", "payments 5.0.2: routine update")], 14, 14),
    "crash": (["kill:payments"], [], 14, 14),
    "stuck-emails": (["bad-message"], [], 14, 14),
    "rush": ([], [], 10, 130),
    "two-problems": (["bad-setting", "slow-courier"], [("search", "config", "search.index changed to products-v3")], 14, 14),
}


class Shop:
    def __init__(self, out: Path, port: int) -> None:
        self.out, self.port = out, port
        self.tmp = Path(tempfile.mkdtemp(prefix="fernhollow-"))
        self.tmp.chmod(0o777)
        (self.tmp / "faults").mkdir()
        (self.tmp / "seen").mkdir()
        self.running: dict[str, subprocess.Popen[bytes]] = {}
        self.db = f"postgresql://postgres@127.0.0.1:{port + 50}/postgres"
        self.redis = f"redis://127.0.0.1:{port + 51}/0"

    def _pg(self, command: str) -> None:
        folder = subprocess.run("ls -d /usr/lib/postgresql/*/bin | tail -1", shell=True, capture_output=True, text=True).stdout.strip()
        full = f"cd /tmp; PATH={folder}:$PATH {command}"
        subprocess.run(["su", "postgres", "-s", "/bin/bash", "-c", full] if os.geteuid() == 0 else ["bash", "-c", full], check=True, stdout=subprocess.DEVNULL)

    async def open(self) -> None:
        data = self.tmp / "db"
        self._pg(f"initdb -A trust -D {data}")
        self._pg(f"pg_ctl -w -D {data} -o '-p {self.port + 50} -k /tmp -c max_connections=60 -c fsync=off -c log_timezone=UTC' -l {self.tmp}/pg.log start")
        self.running["redis"] = subprocess.Popen(["redis-server", "--port", str(self.port + 51), "--save", ""], stdout=subprocess.DEVNULL)
        self.watch = await asyncpg.connect(self.db)
        await self.watch.execute("CREATE TABLE stock AS SELECT id, 1000000 AS left_over FROM generate_series(1, 50) id")
        self.r = Redis.from_url(self.redis, decode_responses=True)
        for part in PARTS:
            self.start(part)
        await asyncio.sleep(4)

    def start(self, part: str) -> None:
        env = os.environ | {"SHOP_DB": self.db, "SHOP_REDIS": self.redis, "NO_PROXY": "*", "no_proxy": "*", "MALLOC_ARENA_MAX": "1"}
        command = [sys.executable, str(HERE / "shop.py"), part, str(self.tmp / "seen"), str(self.port), str(self.tmp / "faults")]
        self.running[part] = subprocess.Popen(command, env=env)

    async def close(self) -> None:
        for each in self.running.values():
            with contextlib.suppress(ProcessLookupError):
                each.kill()
        with contextlib.suppress(Exception):
            await self.watch.close()
        with contextlib.suppress(subprocess.CalledProcessError):
            self._pg(f"pg_ctl -D {self.tmp}/db stop -m immediate")

    # ---- Customers, the email sender, and the monitoring of the database, cache and queue ------

    async def customers(self, rate: dict[str, float]) -> None:
        async with httpx.AsyncClient(limits=httpx.Limits(max_connections=1000), trust_env=False) as http:

            async def visit() -> None:
                what = random.choices(["browse", "search", "basket", "order"], [5, 2, 2, 1.5])[0]
                with contextlib.suppress(httpx.HTTPError):
                    await http.get(f"http://127.0.0.1:{self.port}/{what}", timeout=15)

            waiting: set[asyncio.Task[None]] = set()
            while True:
                task = asyncio.create_task(visit())
                waiting.add(task)
                task.add_done_callback(waiting.discard)
                await asyncio.sleep(random.expovariate(rate["visits"]))

    def write(self, name: str, rows: list[list[object]]) -> None:
        with (self.tmp / "seen" / name).open("a", newline="") as f:
            csv.writer(f).writerows(rows)

    async def emails(self) -> None:
        self.sent = 0
        while True:
            first = await self.r.lindex("emails", 0)
            if first == "bad":
                self.write("emails.log.csv", [[_now(), "emails", "ERROR", "poison message at the head of email-queue: cannot read address, consumer stopped"]])
                await asyncio.sleep(5)
            elif first:
                await self.r.lpop("emails")
                self.sent += 1
                await asyncio.sleep(0.05)
            else:
                await asyncio.sleep(0.1)

    async def watch_parts(self) -> None:
        """What a container system does: it notices when a program ends, and says so."""
        ended: set[str] = set()
        while True:
            for part, program in list(self.running.items()):
                if part in PARTS and part not in ended and program.poll() is not None:
                    ended.add(part)
                    self.write(f"{part}.log.csv", [[_now(), part, "ERROR", f"process ended unexpectedly, exit code {abs(program.returncode)}"]])
            await asyncio.sleep(1)

    async def measure(self) -> None:
        done = 0
        while True:
            await asyncio.sleep(STEP - time.time() % STEP)
            at = datetime.fromtimestamp(time.time() // STEP * STEP, UTC).isoformat().replace("+00:00", "Z")
            used = await self.watch.fetchval("SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'")
            total = await self.watch.fetchval("SELECT xact_commit FROM pg_stat_database WHERE datname = 'postgres'")
            info = await self.r.info()
            sent, self.sent = self.sent, 0
            self.write(
                "other.metrics.csv",
                [
                    [at, "orders-db", "connections", round(min(used / 60, 1) * 100, 1)],
                    [at, "orders-db", "requests", round((total - done) / STEP if done else 0, 2)],
                    [at, "cache", "requests", info["instantaneous_ops_per_sec"]],
                    [at, "email-queue", "backlog", round(min(await self.r.llen("emails") / 200 * 100, 100), 1)],
                    [at, "emails", "requests", sent / STEP],
                ],
            )
            done = total

    def database_log(self, since: float) -> list[list[object]]:
        """PostgreSQL's own log, exactly as it wrote it."""
        rows = []
        for line in (self.tmp / "pg.log").read_text().splitlines():
            parts = line.split(" ", 4)
            if len(parts) == 5 and ("FATAL" in line or "ERROR" in line):
                at = datetime.strptime(" ".join(parts[:2]), "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=UTC)
                if at.timestamp() >= since:
                    rows.append([at.isoformat().replace("+00:00", "Z"), "orders-db", "ERROR", line.split("] ", 1)[-1]])
        return rows[:300]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


async def record(story: str, out: Path, port: int, minutes: float) -> None:
    switches, notes, before, after = STORIES[story]
    shop, rate = Shop(out, port), {"visits": float(before)}
    changes: list[tuple[str, str, str, str]] = []
    tasks: list[asyncio.Task[None]] = []
    try:
        await shop.open()
        tasks = [asyncio.create_task(t) for t in (shop.customers(rate), shop.emails(), shop.watch_parts(), shop.measure())]
        await asyncio.sleep(30)  # let it warm up; these readings are dropped
        began = time.time()
        await asyncio.sleep(minutes * 60 * 0.5)
        changes += [(_now(), *note) for note in notes]
        rate["visits"] = after
        for switch in switches:
            if switch.startswith("kill:"):
                shop.running[switch[5:]].send_signal(signal.SIGKILL)
            else:
                (shop.tmp / "faults" / switch).touch()
        await asyncio.sleep(minutes * 60 * 0.5)
        save(shop, out, began, time.time(), changes)
        if story != "leaky-release":
            return
        # The main story goes on: roll the release back, watch it recover, and record a calm stretch.
        (shop.tmp / "faults" / "leaky-release").unlink()
        shop.running["stock"].kill()
        shop.start("stock")
        fixed = (_now(), "stock", "release", "stock 2.7.9: rolled back to the version before")
        await asyncio.sleep(minutes * 60 * 0.4)
        save(shop, out.with_name("just-recovered"), began + minutes * 60 * 0.3, time.time(), [*changes, fixed])
        await asyncio.sleep(minutes * 60 * 0.6)
        save(shop, out.with_name("after-the-fix"), time.time() - minutes * 60 * 0.9, time.time(), [fixed])
    finally:
        for task in tasks:
            task.cancel()
        await shop.close()
        shutil.rmtree(shop.tmp, ignore_errors=True)


def save(shop: Shop, out: Path, start: float, end: float, changes: list[tuple[str, str, str, str]]) -> None:
    out.mkdir(parents=True, exist_ok=True)

    def inside(row: list[str]) -> bool:
        return start <= datetime.fromisoformat(row[0]).timestamp() <= end

    def table(name: str, head: list[str], rows: list) -> None:
        with (out / name).open("w", newline="") as f:
            csv.writer(f).writerows([head, *rows])

    seen = shop.tmp / "seen"
    readings = [r for f in sorted(seen.glob("*.metrics.csv")) for r in csv.reader(f.open()) if inside(r)]
    lines = [r for f in sorted(seen.glob("*.log.csv")) for r in csv.reader(f.open()) if inside(r)]
    lines += [r for r in shop.database_log(start) if inside(r)]
    # Keep at most 60 lines a part, spread evenly, as log systems do when a part is very noisy.
    kept = []
    for part in sorted({r[1] for r in lines}):
        mine = sorted(r for r in lines if r[1] == part)
        kept += mine[:: max(1, -(-len(mine) // 60))]
    table("services.csv", ["id", "name", "kind", "role", "partner", "customers"], [list(s) for s in SERVICES])
    table("calls.csv", ["caller", "callee", "background"], [[*c, "false"] for c in CALLS] + [[*c, "true"] for c in BACKGROUND])
    table("metrics.csv", ["time", "service", "metric", "value"], sorted(readings))
    table("logs.csv", ["time", "service", "level", "message"], sorted(kept))
    table("changes.csv", ["time", "service", "kind", "summary"], [list(c) for c in changes])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("story", choices=STORIES)
    parser.add_argument("out", type=Path)
    parser.add_argument("--port", type=int, default=9100)
    parser.add_argument("--minutes", type=float, default=10)
    options = parser.parse_args()
    asyncio.run(record(options.story, options.out, options.port, options.minutes))
