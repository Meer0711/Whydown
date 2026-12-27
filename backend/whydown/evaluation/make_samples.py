"""Writes the monitoring data of two made-up companies as CSV files.

    python -m whydown.evaluation.make_samples whydown/samples

Both are invented. Their parts, message wording and fault behaviour are written separately from the
practice shop, so they check that Whydown works on data it was not designed around.
"""

from __future__ import annotations

import csv
import json
import math
import random
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

START = datetime(2026, 11, 17, 1, 0, tzinfo=UTC)
MINUTES = 60


@dataclass
class Part:
    id: str
    name: str
    kind: str
    role: str
    rps: float
    ms: float
    gauges: dict[str, float] = field(default_factory=dict)


@dataclass
class Story:
    id: str
    title: str
    at: int
    errors: dict[str, float]  # percent of failing requests once the trouble is in full swing
    slower: dict[str, float]
    gauges: dict[tuple[str, str], tuple[float, int]] = field(default_factory=dict)  # (level, minutes to get there)
    logs: list[tuple[int, str, str, str]] = field(default_factory=list)
    changes: list[tuple[int, str, str, str]] = field(default_factory=list)
    edges: dict[tuple[str, str], tuple[float, float]] = field(default_factory=dict)


@dataclass
class Company:
    name: str
    parts: list[Part]
    calls: list[tuple[str, str, bool]]
    stories: list[Story]


OUTFITTERS = Company(
    "Bluegum Outfitters",
    [
        Part("www", "Website", "website", "Where customers browse outdoor gear.", 310, 120),
        Part("mobile-api", "Phone app", "website", "Serves the iPhone and Android apps.", 540, 95),
        Part("edge-gateway", "Entrance", "gateway", "Checks every request and sends it on.", 850, 18),
        Part("identity", "Sign-in", "login", "Knows who each customer is.", 90, 42),
        Part("range-finder", "Gear finder", "search", "Helps people find the right tent or boot.", 210, 85),
        Part("pricing", "Pricing", "service", "Works out prices, sales and member discounts.", 460, 28),
        Part("basket", "Basket", "cart", "Holds what people plan to buy.", 130, 31),
        Part("orders", "Orders", "checkout", "Creates and tracks each order.", 38, 140),
        Part("payments-adapter", "Card payments", "payment", "Talks to the card company.", 36, 260),
        Part("fraud-check", "Fraud check", "service", "Spots suspicious orders.", 36, 75),
        Part("warehouse", "Warehouse", "stock", "Knows what is on the shelves in Botany.", 60, 66),
        Part("shipping-quotes", "Shipping", "delivery", "Finds the cheapest delivery.", 41, 180),
        Part("events-stream", "Event line", "queue", "Passes news between the parts.", 160, 9, {"backlog": 6}),
        Part("notifier", "Messages", "message", "Sends emails and texts.", 44, 210),
        Part(
            "orders-postgres",
            "Order database",
            "database",
            "Keeps every order safe.",
            230,
            7,
            {"connections": 41, "disk": 63},
        ),
        Part("gear-elastic", "Gear index", "database", "A fast index of all gear.", 380, 14, {"disk": 71}),
        Part("session-redis", "Quick memory", "memory", "Remembers visitors for a short time.", 720, 2),
        Part("card-network", "Card company", "partner", "Another company that approves cards.", 36, 190),
        Part("courier-api", "Courier", "partner", "Another company that delivers parcels.", 41, 130),
    ],
    [
        ("www", "edge-gateway", False),
        ("mobile-api", "edge-gateway", False),
        ("edge-gateway", "identity", False),
        ("edge-gateway", "range-finder", False),
        ("edge-gateway", "pricing", False),
        ("edge-gateway", "basket", False),
        ("edge-gateway", "orders", False),
        ("identity", "session-redis", False),
        ("basket", "session-redis", False),
        ("range-finder", "gear-elastic", False),
        ("basket", "pricing", False),
        ("orders", "payments-adapter", False),
        ("orders", "fraud-check", False),
        ("orders", "warehouse", False),
        ("orders", "shipping-quotes", False),
        ("orders", "events-stream", True),
        ("events-stream", "notifier", True),
        ("orders", "orders-postgres", False),
        ("warehouse", "orders-postgres", False),
        ("payments-adapter", "card-network", False),
        ("shipping-quotes", "courier-api", False),
    ],
    [
        Story(
            "order-database-jam",
            "Orders are failing",
            33,
            {"orders-postgres": 12, "warehouse": 17, "orders": 26, "edge-gateway": 5, "mobile-api": 5, "www": 5},
            {"orders-postgres": 14, "warehouse": 5, "orders": 6.5, "edge-gateway": 1.6, "mobile-api": 1.4, "www": 1.3},
            {("orders-postgres", "connections"): (99, 4)},
            [
                (
                    35,
                    "orders-postgres",
                    "FATAL",
                    "remaining connection slots are reserved for roles with the SUPERUSER attribute",
                ),
                (36, "orders", "ERROR", "HikariPool-1 - Connection is not available, request timed out after 30000ms."),
                (36, "warehouse", "ERROR", "upstream request timeout reserving stock"),
                (37, "edge-gateway", "WARN", "504 from orders after 15.0s"),
            ],
            [
                (12, "notifier", "release", "notifier 5.2.0: new text message layout"),
                (31, "pricing", "release", "pricing 11.4.1: rounding fix"),
            ],
        ),
        Story(
            "bad-price-update",
            "Prices will not load",
            28,
            {"pricing": 38, "basket": 31, "edge-gateway": 16, "mobile-api": 15, "www": 15},
            {"pricing": 1.1, "basket": 1.2},
            {},
            [
                (
                    28,
                    "pricing",
                    "ERROR",
                    "Traceback (most recent call last): KeyError: 'member_tier' in apply_discounts",
                ),
                (29, "basket", "ERROR", "price lookup returned 500"),
            ],
            [
                (27, "pricing", "release", "pricing 11.5.0: winter member sale"),
                (9, "warehouse", "release", "warehouse 3.0.2: routine update"),
            ],
        ),
        Story(
            "courier-outage",
            "Checkout is stuck on delivery",
            30,
            {
                "courier-api": 81,
                "shipping-quotes": 74,
                "orders": 58,
                "edge-gateway": 4.4,
                "mobile-api": 4.1,
                "www": 4.2,
            },
            {"courier-api": 22, "shipping-quotes": 12, "orders": 9, "edge-gateway": 1.5},
            {},
            [
                (31, "shipping-quotes", "ERROR", "GET https://courier-api.example/quotes: context deadline exceeded"),
                (32, "orders", "ERROR", "could not get a delivery price"),
            ],
            [(22, "range-finder", "release", "range-finder 8.1.3: synonyms for tarp")],
        ),
        Story(
            "two-problems",
            "Two things broke at once",
            29,
            {
                "pricing": 36,
                "basket": 29,
                "courier-api": 77,
                "shipping-quotes": 70,
                "orders": 55,
                "edge-gateway": 18,
                "mobile-api": 17,
                "www": 17,
            },
            {"courier-api": 18, "shipping-quotes": 10, "orders": 8, "edge-gateway": 1.4},
            {},
            [
                (29, "pricing", "ERROR", "Unhandled exception in apply_discounts: division by zero"),
                (30, "basket", "ERROR", "price lookup returned 500"),
                (31, "shipping-quotes", "ERROR", "GET https://courier-api.example/quotes: context deadline exceeded"),
            ],
            [(28, "pricing", "release", "pricing 11.6.0: bundle offers")],
        ),
        Story(
            "quiet-day",
            "Everything looks normal",
            30,
            {},
            {},
            changes=[(18, "pricing", "release", "pricing 11.4.2: routine update")],
        ),
    ],
)

CLINICS = Company(
    "Harbour Clinics",
    [
        Part("patient-portal", "Patient website", "website", "Where patients book and see results.", 85, 150),
        Part("reception-desk", "Reception screens", "website", "Used by staff at the front desks.", 40, 130),
        Part("front-proxy", "Entrance", "gateway", "Sends each request to the right place.", 125, 14),
        Part("sign-in", "Sign-in", "login", "Checks who is a patient and who is staff.", 30, 60),
        Part("appointments", "Appointments", "calendar", "Finds and books free times.", 55, 110),
        Part("doctor-rosters", "Doctor rosters", "calendar", "Knows which doctor works when.", 48, 45),
        Part("video-visits", "Video visits", "video", "Runs online consultations.", 12, 95),
        Part("test-results", "Test results", "files", "Shows blood tests and scans.", 22, 170),
        Part("reminders", "Reminders", "message", "Texts patients before a visit.", 18, 140),
        Part("reminder-queue", "Reminder line", "queue", "Reminders waiting to be sent.", 18, 6, {"backlog": 5}),
        Part("records-db", "Patient records", "database", "Keeps medical records safe.", 160, 9, {"connections": 33, "disk": 58}),
        Part("health-fund", "Health fund", "partner", "An outside insurer that confirms cover.", 25, 220),
    ],
    [
        ("patient-portal", "front-proxy", False), ("reception-desk", "front-proxy", False),
        ("front-proxy", "sign-in", False), ("front-proxy", "appointments", False), ("front-proxy", "video-visits", False),
        ("front-proxy", "test-results", False), ("appointments", "doctor-rosters", False),
        ("appointments", "health-fund", False), ("appointments", "reminder-queue", True),
        ("reminder-queue", "reminders", True), ("doctor-rosters", "records-db", False),
        ("test-results", "records-db", False), ("sign-in", "records-db", False),
    ],
    [
        Story(
            "roster-memory", "Patients cannot book", 24,
            {"doctor-rosters": 19, "appointments": 21, "front-proxy": 10, "patient-portal": 10, "reception-desk": 9},
            {"doctor-rosters": 11, "appointments": 5, "front-proxy": 3, "patient-portal": 1.4, "reception-desk": 1.5},
            {("doctor-rosters", "memory"): (97, 16)},
            [
                (38, "doctor-rosters", "ERROR", "FATAL ERROR: Reached heap limit Allocation failed - JavaScript heap out of memory"),
                (39, "appointments", "ERROR", "roster lookup timed out"),
            ],
            [(5, "video-visits", "release", "video-visits 2.9: clearer sound"),
             (21, "test-results", "release", "test-results 7.0.1: routine update")],
        ),
        Story(
            "filling-up",
            "All fine now, but filling up",
            6,
            {},
            {},
            {("records-db", "disk"): (90, 74)},
            [],
            [(12, "sign-in", "release", "sign-in 4.5: routine update")],
        ),
        Story(
            "reminders-blocked", "Patients get no reminders", 20, {}, {},
            {("reminder-queue", "backlog"): (96, 22)},
            [
                (23, "reminder-queue", "WARN", "consumer lag 1840 and rising on partition 2"),
                (34, "reminder-queue", "ERROR", "message stuck after 5 deliveries, id 90117"),
            ],
            [(48, "sign-in", "release", "sign-in 4.4: routine update")],
        ),
    ],
)  # fmt: skip


def write(folder: Path, company: Company, story: Story) -> None:
    rng = random.Random(f"{company.name}/{story.id}")  # noqa: S311
    folder.mkdir(parents=True, exist_ok=True)

    def at(minute: float) -> str:
        return (START + timedelta(minutes=minute)).isoformat().replace("+00:00", "Z")

    metrics: list[Iterable[object]] = []
    for part in company.parts:
        partner = part.kind == "partner"
        phase = rng.uniform(0, 6)
        for minute in range(MINUTES):
            if rng.random() < 0.03:
                continue  # a reading that never arrived
            ramp = min(max((minute - story.at) / 3, 0), 1)
            busy = 1 + 0.12 * math.sin(minute / 9 + phase)
            errors = max(rng.gauss(0.5, 0.25), 0) + story.errors.get(part.id, 0) * ramp * rng.gauss(1, 0.08)
            latency = part.ms * rng.gauss(1, 0.07) * (1 + (story.slower.get(part.id, 1) - 1) * ramp)
            row = {"requests": part.rps * busy * rng.gauss(1, 0.05), "errors": min(errors, 100), "latency": latency}
            if not partner:
                row |= {
                    "cpu": 31 + 14 * busy * rng.gauss(1, 0.12),
                    "memory": 48 + 6 * math.sin(phase) + rng.gauss(0, 1.5),
                }
                row |= {g: level + rng.gauss(0, 1.6) for g, level in part.gauges.items()}
                for (service, gauge), (level, takes) in story.gauges.items():
                    if service == part.id:
                        row[gauge] += (level - row[gauge]) * min(max((minute - story.at + 6) / takes, 0), 1)
            metrics += [
                (at(minute), part.id, k, round(min(v, 100) if k not in ("requests", "latency") else v, 2))
                for k, v in row.items()
            ]

    quiet = [p.id for p in company.parts if p.kind != "partner"]
    chatter = [
        "GET /health 200",
        "cache refreshed",
        "scheduled cleanup finished",
        "slow query sampled: 212ms",
        "token refreshed",
    ]
    logs = [(rng.uniform(0, 59), rng.choice(quiet), "INFO", rng.choice(chatter)) for _ in range(120)]
    logs += [
        (m + n * rng.uniform(1, 3), s, lv, text) for m, s, lv, text in story.logs for n in range(4) if m + n * 3 < 60
    ]

    tables: dict[str, tuple[tuple[str, ...], Iterable[Iterable[object]]]] = {
        "services": (("id", "name", "kind", "role"), [(p.id, p.name, p.kind, p.role) for p in company.parts]),
        "calls": (("caller", "callee", "background"), company.calls),
        "metrics": (("time", "service", "metric", "value"), metrics),
        "logs": (("time", "service", "level", "message"), [(at(m), s, lv, t) for m, s, lv, t in sorted(logs)]),
        "changes": (("time", "service", "kind", "summary"), [(at(m), *rest) for m, *rest in sorted(story.changes)]),
    }
    for table, (columns, rows) in tables.items():
        with (folder / f"{table}.csv").open("w", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(columns)
            writer.writerows(rows)


COMPANIES = {"outfitters": OUTFITTERS, "clinics": CLINICS}

if __name__ == "__main__":
    index = [
        {"id": f"{key}-{s.id}", "company": c.name, "title": s.title} for key, c in COMPANIES.items() for s in c.stories
    ]
    for key, company in COMPANIES.items():
        for story in company.stories:
            write(Path(sys.argv[1]) / f"{key}-{story.id}", company, story)
    (Path(sys.argv[1]) / "index.json").write_text(json.dumps(index, indent=2) + "\n")
