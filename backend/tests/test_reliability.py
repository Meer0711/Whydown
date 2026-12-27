"""Damages good data the way real life does, and checks that the answer stays honest."""

import csv
import io
from collections.abc import Callable

import pytest
from pydantic import SecretStr

from whydown.analysis.impact import impact
from whydown.companies import answer_key, sample_files
from whydown.domain.models import CauseKind, Diagnosis, Evidence, Strength
from whydown.evaluation.benchmark import investigate
from whydown.evaluation.pairs import score
from whydown.investigation.evidence_reasoner import EvidenceReasoner
from whydown.redact import redact
from whydown.settings import Settings
from whydown.telemetry.company import CompanyTelemetry, from_files

CASES = {
    "outfitters-order-database-jam": ("orders-postgres", CauseKind.CONNECTIONS_FULL),
    "outfitters-bad-price-update": ("pricing", CauseKind.BAD_RELEASE),
    "outfitters-courier-outage": ("courier-api", CauseKind.PARTNER_OUTAGE),
    "clinics-roster-memory": ("doctor-rosters", CauseKind.MEMORY_FULL),
    "clinics-reminders-blocked": ("reminder-queue", CauseKind.QUEUE_STUCK),
}
Row = dict[str, str]


@pytest.mark.parametrize("truth", answer_key(), ids=lambda t: t["id"])
async def test_real_recordings(truth: dict) -> None:
    d = await investigate(CompanyTelemetry(from_files(sample_files(truth["id"]))))
    named = {(d.service, d.cause.value), *((o.service, o.cause.value) for o in d.other_causes)}
    assert named == ({(c["service"], c["cause"]) for c in truth["causes"]} or {(None, "healthy")})
    assert (d.ended_minute is not None) == truth["over"]


def damaged(sample: str, keep: Callable[[Row, float], bool], values_from: float = 0) -> CompanyTelemetry:
    """Keep some readings. `values_from` copies calm early values over everything after that share of the hour."""
    files = dict(sample_files(sample))
    rows = list(csv.DictReader(io.StringIO(files["metrics.csv"])))
    times = {t: i for i, t in enumerate(sorted({r["time"] for r in rows}))}
    by_place = {(r["service"], r["metric"], times[r["time"]]): r["value"] for r in rows}
    out = io.StringIO()
    table = csv.DictWriter(out, ["time", "service", "metric", "value"])
    table.writeheader()
    for r in rows:
        share = times[r["time"]] / len(times)
        if not keep(r, share):
            continue
        if values_from and share > values_from:
            calm = (r["service"], r["metric"], times[r["time"]] - int(len(times) * values_from))
            r = {**r, "value": by_place.get(calm, r["value"])}
        table.writerow(r)
    files["metrics.csv"] = out.getvalue()
    return CompanyTelemetry(from_files(files))


@pytest.mark.parametrize("sample", CASES)
async def test_an_outage_that_is_over_is_still_explained(sample: str) -> None:
    telemetry = damaged(sample, lambda r, s: True, values_from=0.8)
    d = await investigate(telemetry)
    assert (d.service, d.cause) == CASES[sample]
    assert d.ended_minute is not None and "already over" in d.notes[0]
    if sample != "clinics-reminders-blocked":  # that one never touches customers
        cost = await impact(telemetry)
        assert cost["failed"] > 0 and cost["ended_minute"] is not None


@pytest.mark.parametrize("sample", CASES)
@pytest.mark.parametrize("missing", ["everything", "the end", "errors"])
async def test_a_cause_that_stops_reporting_is_still_found(sample: str, missing: str) -> None:
    cause = CASES[sample][0]
    keep = {
        "everything": lambda r, s: r["service"] != cause,
        "the end": lambda r, s: r["service"] != cause or s < 0.8,
        "errors": lambda r, s: r["service"] != cause or r["metric"] != "errors",
    }[missing]
    d = await investigate(damaged(sample, keep))
    assert (d.service, d.cause) == CASES[sample]
    assert d.ended_minute is None  # silence is not recovery


@pytest.mark.parametrize("sample", CASES)
@pytest.mark.parametrize("share", [0.35, 0.5, 0.6])
async def test_an_outage_older_than_the_data(sample: str, share: float) -> None:
    telemetry = damaged(sample, lambda r, s: s >= share)
    d = await investigate(telemetry)
    assert (d.service, d.cause) == CASES[sample]
    if sample != "clinics-reminders-blocked":
        cost = await impact(telemetry)
        assert cost["failed"] > 0
        assert cost["at_least"] or share < 0.6  # it says that the true number is higher


async def test_a_quiet_day_with_a_silent_part_is_not_called_healthy() -> None:
    d = await investigate(damaged("outfitters-quiet-day", lambda r, s: r["service"] != "pricing" or s < 0.8))
    assert d.strength == Strength.WEAK and "cannot see everything" in d.headline and "Pricing" in d.explanation


async def test_a_crash_that_only_shows_as_silence() -> None:
    rows = ["time,service,metric,value"]
    for m in range(40):
        for service in ("web", "stock"):
            if service == "stock" and m > 20:
                continue
            errors = 45 if service == "web" and m > 20 else 0.2
            rows += [
                f"2026-01-01T10:{m:02}:00Z,{service},errors,{errors}",
                f"2026-01-01T10:{m:02}:00Z,{service},requests,9",
            ]
    d = await investigate(
        CompanyTelemetry(from_files({"metrics.csv": "\n".join(rows), "calls.csv": "caller,callee\nweb,stock"}))
    )
    assert (d.service, d.cause) == ("stock", CauseKind.WENT_SILENT)


async def test_a_healthy_day_shows_that_some_errors_are_normal() -> None:
    lines = [f"2026-01-01T10:{m:02}:00Z,login,errors,{6 + m % 2}" for m in range(40)]
    files = {"metrics.csv": "time,service,metric,value\n" + "\n".join(lines)}
    assert (await investigate(CompanyTelemetry(from_files(files)))).cause != CauseKind.HEALTHY
    files["normal.csv"] = "service,metric,value\nlogin,errors,6\nlogin,errors,7"
    assert (await investigate(CompanyTelemetry(from_files(files)))).cause == CauseKind.HEALTHY


async def test_a_full_database_is_traced_to_the_update_that_filled_it() -> None:
    files = dict(sample_files("fernhollow-leaky-release"))
    d = await investigate(CompanyTelemetry(from_files(files)))
    assert (d.service, d.cause) == ("stock", CauseKind.BAD_RELEASE)
    assert d.strength == Strength.SOME and "Order database filled up right after" in d.notes[0]
    # Without an update just before, the database itself is the best place to start.
    del files["changes.csv"]
    d = await investigate(CompanyTelemetry(from_files(files)))
    assert (d.service, d.cause) == ("orders-db", CauseKind.CONNECTIONS_FULL)


def test_messages_in_another_time_zone_are_noticed() -> None:
    files = dict(sample_files("fernhollow-leaky-release"))
    assert not any("time zone" in tip for tip in CompanyTelemetry(from_files(files)).advice)
    hour = files["metrics.csv"].splitlines()[1][11:13]
    files["logs.csv"] = files["logs.csv"].replace(f"T{hour}:", "T18:")
    assert "time zone" in CompanyTelemetry(from_files(files)).advice[0]


async def test_a_part_that_reports_rarely_is_not_called_silent() -> None:
    rows = ["time,service,metric,value"]
    for m in range(50):
        rows.append(f"2026-01-01T10:{m:02}:00Z,web,errors,0.1")
        if m % 7 == 0:
            rows.append(f"2026-01-01T10:{m:02}:00Z,backup,disk,40")
    d = await investigate(CompanyTelemetry(from_files({"metrics.csv": "\n".join(rows)})))
    assert d.strength == Strength.STRONG and d.cause == CauseKind.HEALTHY


async def test_two_faults_at_once_never_name_a_side_effect() -> None:
    found = await score(1, hard=False)
    assert found["named_causes_that_were_real"] >= 0.99
    assert found["real_causes_named_or_listed_as_possible"] >= 0.97


@pytest.mark.parametrize("mistake", ["other part", "wrong kind", "one kind of clue only"])
async def test_an_ai_must_quote_clues_that_fit(mistake: str) -> None:
    class Model(EvidenceReasoner):
        async def conclude(self, case):  # type: ignore[no-untyped-def]
            def pick(test: Callable[[Evidence], bool]) -> tuple[str, ...]:
                return tuple(e.id for e in case.evidence if test(e))[:1]

            victim = next(s for s in case.inspected if s != "doctor-rosters")
            service, cause, ids = {
                "other part": (victim, CauseKind.MEMORY_FULL, pick(lambda e: e.code == "memory_high")),
                "wrong kind": (
                    "doctor-rosters",
                    CauseKind.CERTIFICATE_EXPIRED,
                    pick(lambda e: e.service == "doctor-rosters"),
                ),
                "one kind of clue only": (victim, CauseKind.BAD_RELEASE, pick(lambda e: e.service == victim)),
            }[mistake]
            return Diagnosis(
                service=service, cause=cause, headline="x", explanation="x", strength=Strength.STRONG, evidence_ids=ids
            )

    d = await investigate(CompanyTelemetry(from_files(sample_files("clinics-roster-memory"))), Model())
    assert (d.service, d.cause) == ("doctor-rosters", CauseKind.MEMORY_FULL)


@pytest.mark.parametrize(
    ("text", "gone"),
    [
        ("login failed password=Hunter22!x for bob", "Hunter22"),
        ('{"api_key": "abc-123-def-456"}', "abc-123"),
        ("Authorization: Bearer abcdef1234567890", "abcdef1234567890"),
        ("postgres://shop:s3cretpw@db/orders refused", "s3cretpw"),
        ("mail to jane.doe@example.com bounced", "jane.doe"),
        ("card 4111 1111 1111 1111 declined", "4111"),
        ("call +61 412 345 678 failed", "412 345"),
        ("token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abc", "eyJhbGci"),
        ("key AKIAABCDEFGHIJKLMNOP used", "AKIAABCD"),
    ],
)
def test_secrets_are_removed(text: str, gone: str) -> None:
    assert gone not in redact(text)


@pytest.mark.parametrize(
    "text",
    [
        "OOMKilled: container exceeded 512Mi",
        "2026-12-27T10:11:12.123456Z worker 1735297872000 finished order 20261227001",
        "connect to 10.0.12.7:5432 timed out after 30000ms",
        "FATAL: remaining connection slots are reserved",
        "consumer lag 4123456789 messages",
    ],
)
def test_useful_text_survives(text: str) -> None:
    assert redact(text) == text


SAFE = {
    "mode": "production",
    "accounts": True,
    "setup_code": SecretStr("a1b2c3d4e5f6a7b8c9"),
    "public_url": "https://whydown.test",
    "database_url": "postgresql+asyncpg://w:a1b2c3d4e5f6a7b8c9@db/w",
    "redis_url": "redis://:a1b2c3d4e5f6a7b8c9@redis/0",
    "secret_key": SecretStr("a1b2c3d4e5f6a7b8c9" * 2),
    "smtp_host": "mail.test",
    "mail_from": "hi@whydown.test",
    "operator": "Test",
    "contact_email": "host@whydown.test",
}


def test_production_starts_with_safe_settings() -> None:
    assert Settings(**SAFE).unsafe() == []


@pytest.mark.parametrize(
    "change",
    [
        {"accounts": False},
        {"setup_code": SecretStr("short")},
        {"public_url": "http://whydown.test"},
        {"database_url": "sqlite+aiosqlite:///./w.db"},
        {"database_url": "postgresql+asyncpg://whydown:local-only@db/w"},
        {"redis_url": None},
        {"redis_url": "redis://redis/0"},
        {"push_token": SecretStr("tiny")},
        {"secret_key": SecretStr("short")},
        {"smtp_host": ""},
        {"operator": ""},
    ],
)
def test_production_refuses_unsafe_settings(change: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="will not start in production"):
        Settings(**{**SAFE, **change})
