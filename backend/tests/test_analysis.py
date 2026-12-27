import json
import time

import httpx
import pytest
import respx

from whydown.analysis.ask import answer
from whydown.analysis.impact import impact
from whydown.analysis.outlook import outlook
from whydown.analysis.timeline import timeline
from whydown.companies import sample_files
from whydown.domain.models import CauseKind, Incident
from whydown.evaluation.benchmark import investigate
from whydown.insight import Insight
from whydown.investigation.ai_reasoner import AiReasoner
from whydown.investigation.evidence_reasoner import EvidenceReasoner
from whydown.investigation.graph import Investigator
from whydown.telemetry.company import Bundle, CompanyTelemetry, from_files
from whydown.telemetry.simulator import SimulatedShop


def company(
    measurements: dict[str, dict[str, list[float]]], calls: list[tuple[str, str]] | None = None
) -> CompanyTelemetry:
    rows = ["time,service,metric,value"]
    for service, series in measurements.items():
        for measure, values in series.items():
            rows += [f"2026-01-01T10:{i:02}:00Z,{service},{measure},{v}" for i, v in enumerate(values)]
    files = {"metrics.csv": "\n".join(rows)}
    if calls:
        files["calls.csv"] = "caller,callee\n" + "\n".join(f"{a},{b}" for a, b in calls)
    return CompanyTelemetry(from_files(files, "Test"))


async def sample_incident(name: str) -> tuple[Incident, CompanyTelemetry]:
    telemetry = CompanyTelemetry(from_files(sample_files(name)))
    rules = EvidenceReasoner()
    steps = [s async for s in Investigator(rules, rules).run(telemetry)]
    evidence = [e for s in steps for e in s.evidence]
    now = time.time()
    incident = Incident(
        id="1" * 32, scenario="", seed=0, company="2" * 32, created_at=now, updated_at=now,
        states=list(await telemetry.states()), evidence=evidence, diagnosis=steps[-1].diagnosis,
    )  # fmt: skip
    return incident, telemetry


async def test_two_separate_problems_are_both_found() -> None:
    d = await investigate(CompanyTelemetry(from_files(sample_files("outfitters-two-problems"))))
    assert (d.service, d.cause) == ("pricing", CauseKind.BAD_RELEASE)
    assert [(o.service, o.cause) for o in d.other_causes] == [("courier-api", CauseKind.PARTNER_OUTAGE)]
    assert d.other_causes[0].fix and d.prevent


async def test_a_side_effect_is_an_alternative_and_not_a_second_problem() -> None:
    d = await investigate(CompanyTelemetry(from_files(sample_files("outfitters-order-database-jam"))))
    assert d.other_causes == ()
    assert any("feeling the effects" in reason for a in d.alternatives for reason in a.against)


async def test_failed_requests_are_counted_once_and_only_above_normal() -> None:
    usual, broken = [1.0] * 40, [1.0] * 30 + [51.0] * 10
    both = {"requests": [10.0] * 40, "errors": broken}
    found = await impact(
        company(
            {"web": both, "orders": both, "calm": {"requests": [10.0] * 40, "errors": usual}},
            [("web", "orders"), ("web", "calm")],
        )
    )
    assert found["doors"] == ["web"]
    # Ten bad minutes, 600 requests a minute, half of them failing beyond the usual 1%.
    assert found["failed"] == pytest.approx(3000, rel=0.11)
    assert found["requests"] == 24_000
    assert found["started_minute"] == pytest.approx(30, abs=2)


async def test_the_replay_shows_trouble_spreading() -> None:
    found = await timeline(CompanyTelemetry(from_files(sample_files("clinics-roster-memory"))))
    rosters = found["health"]["doctor-rosters"]
    assert len(rosters) == len(found["minutes"]) <= 121
    assert rosters[2] == "o" and rosters[-1] in "sf"
    assert all(set(h) <= set("ostfn") for h in found["health"].values())


async def test_warns_only_about_a_steady_rise() -> None:
    async def warned(values: list[float]) -> list[dict]:
        return await outlook(company({"db": {"disk": values}}))

    rising = await warned([50 + i * 0.5 for i in range(60)])
    assert rising[0]["measure"] == "disk"
    assert rising[0]["soonest_minutes"] <= 42 <= rising[0]["latest_minutes"] + 2
    assert await warned([80.0] * 60) == []
    assert await warned([60 + (i % 7) * 4 for i in range(60)]) == []  # jumps around
    assert await warned([90 - i * 0.5 for i in range(60)]) == []
    assert await warned([20 + i * 0.02 for i in range(60)]) == []


async def test_advice_names_the_gaps() -> None:
    alone = company({"order-service": {"cpu": [1.0] * 20}, "orders-svc": {"cpu": [1.0] * 20}}).advice
    text = " ".join(alone)
    assert "which part calls which" in text and "error messages" in text and "same part under two names" in text
    assert CompanyTelemetry(from_files(sample_files("clinics-roster-memory"))).advice == []


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Why is it down?", "Pricing"),
        ("how sure are you", "evidence is strong"),
        ("what changed before it?", "11.6.0"),
        ("Who was affected?", "requests from customers failed"),
        ("When did it start?", "minute"),
        ("How do we prevent this next time?", "small share of visitors"),
        ("what should we do now", "Undo"),
        ("Is anything else broken?", "second, separate problem"),
        ("Is the Courier okay?", "second, separate problem"),
        ("Tell me about Basket", "relies on Pricing"),
        ("What is the capital of France?", "only answer from this investigation"),
    ],
)
async def test_answers_questions_from_the_findings(question: str, expected: str) -> None:
    incident, telemetry = await sample_incident("outfitters-two-problems")
    facts = {"timeline": await timeline(telemetry), "impact": await impact(telemetry), "similar": []}
    services = {s.id: s for s in await telemetry.services()}
    reply = answer(question, incident, facts, services, await telemetry.calls())
    assert expected.lower() in reply.text.lower(), reply.text
    assert set(reply.evidence_ids) <= {e.id for e in incident.evidence}


class NoMemory:
    async def remember(self, *_: object) -> None: ...
    async def recall(self, _: str) -> None: ...
    async def past(self, *_: object) -> list:
        return []


@pytest.mark.parametrize(("ids", "by"), [(["REAL"], "ai"), (["made-up"], "rules"), ([], "rules")])
async def test_an_ai_answer_must_quote_real_clues(ids: list[str], by: str) -> None:
    incident, telemetry = await sample_incident("clinics-roster-memory")
    ids = [incident.evidence[0].id if i == "REAL" else i for i in ids]
    content = json.dumps({"text": "It ran out of memory.", "evidence_ids": ids})
    with respx.mock:
        respx.post("http://ai.test/chat/completions").respond(json={"choices": [{"message": {"content": content}}]})
        async with httpx.AsyncClient() as http:
            insight = Insight(NoMemory(), AiReasoner(http, "http://ai.test", "k", "m"))
            assert (await insight.ask("why?", incident, telemetry)).by == by


async def test_a_big_company_is_still_quick() -> None:
    small = await SimulatedShop("order-disk-full", 1).services()
    assert small
    names = [f"part-{i}" for i in range(500)]
    times = [f"2026-01-01T10:{i:02}:00Z" for i in range(60)]
    bundle = Bundle.model_validate(
        {
            "name": "Big",
            "services": [{"id": n} for n in names],
            "calls": [{"caller": names[(i - 1) // 3], "callee": names[i]} for i in range(1, 500)],
            "metrics": [
                {"time": t, "service": n, "metric": m, "value": (60 if n in ("part-400", "part-133", "part-44", "part-14") and i > 30 else 0.1) if m == "errors" else 97 if n == "part-400" and i > 25 else 40}
                for n in names for i, t in enumerate(times) for m in ("errors", "memory")
            ],
            "logs": [{"time": times[31], "service": "part-400", "level": "ERROR", "message": "OutOfMemoryError: heap space"}],
        }
    )  # fmt: skip
    telemetry = CompanyTelemetry(bundle)
    started = time.perf_counter()
    d = await investigate(telemetry)
    await timeline(telemetry), await impact(telemetry), await outlook(telemetry)
    assert (d.service, d.cause) == ("part-400", CauseKind.MEMORY_FULL)
    assert time.perf_counter() - started < 8
