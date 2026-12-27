"""Records real investigations so the public demo page can replay them without a server.

python -m whydown.evaluation.export_demo ../frontend/src/demo/recorded.json
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from whydown.analysis import chat
from whydown.analysis.ask import suggestions
from whydown.analysis.overview import overview, part_details
from whydown.analysis.report import as_html
from whydown.analysis.trends import EXAMPLE
from whydown.api.app import company_view
from whydown.api.insights import example_trends
from whydown.companies import answer_key, sample_files, sample_index
from whydown.domain.models import Incident, Memory
from whydown.domain.ports import Telemetry
from whydown.domain.scenarios import SCENARIOS
from whydown.domain.shop import CALLS, SERVICES
from whydown.insight import Insight
from whydown.investigation.evidence_reasoner import EvidenceReasoner
from whydown.investigation.graph import Investigator
from whydown.telemetry.company import KINDS, CompanyTelemetry, from_files
from whydown.telemetry.simulator import SimulatedShop

RECORDED_AT = datetime(2026, 12, 27, tzinfo=UTC).timestamp()


class _Nothing:
    """The demo keeps its own history in the page."""

    async def remember(self, workspace: str, memory: Memory) -> None: ...

    async def recall(self, incident: str) -> Memory | None:
        return None

    async def past(self, workspace: str, limit: int = 100) -> list[Memory]:
        return []


async def _run(telemetry: Telemetry, place: str) -> dict[str, object]:
    rules, insight = EvidenceReasoner(), Insight(_Nothing(), None)
    states = list(await telemetry.states())
    steps = [s async for s in Investigator(rules, rules).run(telemetry)]
    incident = Incident(
        id="demo",
        scenario="",
        seed=0,
        states=states,
        place=place,
        evidence=[e for s in steps for e in s.evidence],
        diagnosis=steps[-1].diagnosis,
        created_at=RECORDED_AT,
        updated_at=RECORDED_AT,
    )
    around = await insight.around(incident, telemetry)
    return {
        "states": states,
        "steps": steps,
        "insight": around,
        "asked": {q: await insight.ask(q, incident, telemetry) for q in suggestions(incident)},
        "report": as_html(incident, around),
        "overview": await overview(telemetry),
        "talk": await _talk(telemetry, incident) if isinstance(telemetry, CompanyTelemetry) else {},
        "parts": {s.id: await part_details(telemetry, s.id) for s in await telemetry.services()},
    }


async def _talk(telemetry: CompanyTelemetry, incident: Incident) -> dict[str, object]:
    """The assistant's answers to the questions it suggests, for a page that has no server."""
    past = []
    if d := incident.diagnosis:
        past = [
            Memory(
                incident="demo",
                at=RECORDED_AT,
                place=telemetry.name,
                service=d.service,
                cause=d.cause,
                headline=d.headline,
            )
        ]
    facts = await chat.gather(telemetry, False, {}, past)
    clues = {e.id: e.plain for e in incident.evidence}
    said: dict[str, object] = {}
    for question in chat.suggestions(facts):
        found = chat.general(question, facts)
        turn = {"text": found.text, "by": "rules", "clues": [], "links": found.links}
        if found.about_cause:
            reply = await Insight(_Nothing(), None).ask(question, incident, telemetry)
            turn["text"], turn["clues"] = reply.text, [clues[i] for i in reply.evidence_ids if i in clues]
        said[question] = turn
    return said


async def record(seed: int = 4) -> dict[str, object]:
    runs = {scenario.id: await _run(SimulatedShop(scenario.id, seed), "") for scenario in SCENARIOS}
    companies = {}
    after = {r["next"] for r in answer_key() if r["show"] and r["next"]}
    for entry in [*sample_index(), *(r for r in answer_key() if r["id"] in after and not r["show"])]:
        telemetry = CompanyTelemetry(from_files(sample_files(entry["id"]), entry["company"]))
        companies[entry["id"]] = {
            "company": await company_view(entry["id"], telemetry),
            **await _run(telemetry, entry["company"]),
        }
    return {
        "options": {"samples": sample_index(), "live": None, "kinds": KINDS},
        "companies": companies,
        "shop": {
            "services": [s.model_dump() for s in SERVICES],
            "calls": [c.model_dump() for c in CALLS],
            "scenarios": [{"id": s.id, "title": s.title, "story": s.story} for s in SCENARIOS],
        },
        "runs": runs,
        "trends": {
            f"{days} {part}": example_trends(days, part, RECORDED_AT)
            for days in (1, 7, 30, 90)
            for part in ("", *EXAMPLE["parts"])
        },
    }


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(
        json.dumps(asyncio.run(record()), separators=(",", ":"), default=lambda o: o.model_dump(mode="json")) + "\n"
    )
