"""The assistant page: questions about a whole company, not only about one investigation.

Like the smaller question box, the built-in part is a careful lookup. It says what it does not know.
With an AI model connected, the model gets the same facts and its numbers are checked against them.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from whydown.analysis.outlook import outlook
from whydown.analysis.overview import overview
from whydown.domain.models import Health, Memory, Service, ServiceState
from whydown.domain.ports import Telemetry

HELP = (
    "I can answer about how things are now, the last day, week or month, which part fails most, response times, "
    "past incidents, what is filling up, and any part by its name."
)


@dataclass(frozen=True)
class Facts:
    """Everything the assistant may use. If it is not in here, it must not be claimed."""

    name: str
    minutes: int
    live: bool
    services: dict[str, Service]
    states: Sequence[ServiceState]
    impact: dict[str, Any]
    outlook: Sequence[Any]
    trends: dict[int, dict[str, Any]]  # by number of days; only those with history
    past: Sequence[Memory]


async def gather(telemetry: Telemetry, live: bool, trends: dict[int, dict[str, Any]], past: Sequence[Memory]) -> Facts:
    seen, services, ahead = await asyncio.gather(overview(telemetry), telemetry.services(), outlook(telemetry))
    return Facts(
        name=getattr(telemetry, "name", "The practice shop"),
        minutes=getattr(telemetry, "minutes", 60),
        live=live,
        services={s.id: s for s in services},
        states=seen["states"],
        impact=seen["impact"],
        outlook=[w if isinstance(w, dict) else w.model_dump() for w in ahead],
        trends=trends,
        past=past,
    )


@dataclass(frozen=True)
class Said:
    text: str
    links: list[dict[str, str]] = field(default_factory=list)  # parts, incidents and pages to look at
    known: bool = True  # False when there is no answer
    about_cause: bool = False  # better answered from the latest investigation


_CAUSE = (
    r"\b(why|cause\w*|reason|fix\w*|solve|prevent\w*|evidence|clues?|how sure|certain|proof|explain|explanations?)\b"
)
_WORDS = {
    Health.OK: "working normally",
    Health.SLOW: "slower than usual",
    Health.STRAINED: "nearly full, or a team reported trouble there",
    Health.FAILING: "failing",
    Health.NO_DATA: "sending no data, so nobody can tell",
}


def suggestions(facts: Facts) -> list[str]:
    asks = ["How are things now?"]
    asks += ["How was the last month?", "Which part fails most?"] if facts.trends else []
    asks += ["What caused the last problem?"] if any(m.service for m in facts.past) else []
    return [*asks, "What will run out soon?", "Which parts send no data?"][:5]


def general(question: str, facts: Facts) -> Said:
    asked = question.lower()
    named = [
        s
        for s in facts.services.values()
        if re.search(rf"\b({re.escape(s.name.lower())}|{re.escape(s.id.lower())})\b", asked)
    ]
    if re.search(_CAUSE, asked) and (not named or facts.past):
        return Said("", about_cause=True)
    if named:
        return _part(max(named, key=lambda s: len(s.name)), facts, _days(asked))
    for words, reply in _TOPICS:
        if re.search(words, asked):
            return reply(facts, _days(asked))
    return Said(f"I do not have an answer to that. {HELP}", known=False)


def _days(asked: str) -> int:
    if re.search(r"\b(today|yesterday|24 hours|last day)\b", asked):
        return 1
    if re.search(r"\b(week|7 days)\b", asked):
        return 7
    return 90 if re.search(r"\b(quarter|90 days|three months|3 months)\b", asked) else 30


def _of(state: ServiceState) -> Health:
    return Health.NO_DATA if state.unsure else state.health


def _link(service: Service) -> dict[str, str]:
    return {"kind": "part", "id": service.id, "name": service.name}


def _names(parts: Sequence[Service]) -> str:
    names = [p.name for p in parts[:5]]
    more = f" and {len(parts) - 5} more" if len(parts) > 5 else ""
    return (", ".join(names[:-1]) + f" and {names[-1]}" if len(names) > 1 and not more else ", ".join(names)) + more


def _in(health: Health, facts: Facts) -> list[Service]:
    return [facts.services[s.service] for s in facts.states if _of(s) == health and s.service in facts.services]


def _now(facts: Facts, _: int) -> Said:
    failing, slow, full = (_in(h, facts) for h in (Health.FAILING, Health.SLOW, Health.STRAINED))
    silent = _in(Health.NO_DATA, facts)
    when = "Right now" if facts.live else "In the data you are looking at"
    said = []
    if failing:
        said.append(f"{_names(failing)} {'is' if len(failing) == 1 else 'are'} failing.")
    if slow:
        said.append(f"{_names(slow)} {'is' if len(slow) == 1 else 'are'} slow.")
    if full:
        said.append(f"{_names(full)} {'needs' if len(full) == 1 else 'need'} attention.")
    if not said:
        said.append("nothing that is measured looks wrong.")
    text = f"{when}: {' '.join(said)}"
    if facts.impact["failed"]:
        text += f" About {facts.impact['failed']:,} customer requests failed in these {facts.minutes} minutes, or {facts.impact['share']:.1%}."
    if silent:
        text += f" {len(silent)} {'part gives' if len(silent) == 1 else 'parts give'} no health data."
    return Said(text, [_link(s) for s in (*failing, *slow, *full)][:4])


def _need_history(days: int) -> Said:
    return Said(
        f"There is no history for the last {_span(days)} yet. Connect live monitoring, or upload data regularly, and it builds up by itself.",
        [{"kind": "page", "id": "bring", "name": "Add data"}],
    )


def _span(days: int) -> str:
    return "24 hours" if days == 1 else f"{days} days"


def _trend(facts: Facts, days: int) -> Said:
    t = facts.trends.get(days)
    if t is None or t["total"]["share"] is None:
        return _need_history(days)
    total, before = t["total"], t["before"]
    text = f"In the last {_span(days)}, {1 - total['share']:.2%} of customer requests worked. About {total['failed']:,} of {total['requests']:,} failed."
    if before and before["share"] is not None:
        change = total["share"] - before["share"]
        if abs(change) < 0.0005:
            text += " That is about the same as the period before."
        else:
            text += f" The period before, it was {1 - before['share']:.2%}, so it got {'worse' if change > 0 else 'better'}."
    hours = total["trouble_hours"]
    text += (
        f" {hours} {'hour' if hours == 1 else 'hours'} had serious trouble."
        if hours
        else " No hour had serious trouble."
    )
    missing = days * 24 - total["measured_hours"]
    if missing > days:
        text += f" {missing} hours were not measured, so they are not counted."
    return Said(text, [{"kind": "page", "id": "trends", "name": "Open the charts"}])


def _worst(facts: Facts, days: int) -> Said:
    t = facts.trends.get(days)
    if t is None:
        return _need_history(days)
    found = [(facts.services[w["id"]], w) for w in t["worst"] if w["id"] in facts.services and w["share"]]
    if not found:
        return Said(f"No part had failures worth mentioning in the last {_span(days)}.")
    listed = "; ".join(f"{s.name} with {w['failed']:,} failed requests ({w['share']:.1%})" for s, w in found[:3])
    return Said(
        f"In the last {_span(days)}: {listed}. A part near the top is not always to blame. It can suffer from a part it relies on.",
        [_link(s) for s, _ in found[:3]],
    )


def _speed(facts: Facts, days: int) -> Said:
    slow = _in(Health.SLOW, facts)
    text = (
        f"{_names(slow)} {'is' if len(slow) == 1 else 'are'} slower than usual."
        if slow
        else "No part is much slower than usual."
    )
    t = facts.trends.get(days)
    if t and t["total"]["latency"]:
        text += f" Over the last {_span(days)}, customers waited {t['total']['latency']:,.0f} milliseconds on average."
        if t["before"] and t["before"]["latency"]:
            text += f" The period before, it was {t['before']['latency']:,.0f}."
    return Said(text, [_link(s) for s in slow[:4]])


def _incidents(facts: Facts, _: int) -> Said:
    real = [m for m in facts.past if m.service]
    if not real:
        return Said("No problem was investigated here yet.")
    open_ = [m for m in real if m.state != "done"]
    text = f"{len(real)} {'problem was' if len(real) == 1 else 'problems were'} investigated here, and {len(open_)} {'is' if len(open_) == 1 else 'are'} still open."
    text += (
        " The latest: " + "; ".join(f"“{m.headline}”{f', with {m.owner}' if m.owner else ''}" for m in real[:3]) + "."
    )
    return Said(text, [{"kind": "incident", "id": m.incident, "name": m.headline} for m in real[:3]])


def _soon(facts: Facts, _: int) -> Said:
    if not facts.outlook:
        return Said(
            "Nothing I can see is steadily filling up. I only see the memory, storage and connections that are measured."
        )
    parts = [facts.services[w["service"]] for w in facts.outlook if w["service"] in facts.services]
    return Said(" ".join(w["text"] for w in facts.outlook[:3]), [_link(s) for s in parts[:3]])


def _missing(facts: Facts, _: int) -> Said:
    silent = _in(Health.NO_DATA, facts)
    if not silent:
        return Said("Every part sends health data.")
    return Said(
        f"{_names(silent)} {'sends' if len(silent) == 1 else 'send'} nothing that shows whether {'it is' if len(silent) == 1 else 'they are'} well. A problem can hide there.",
        [_link(s) for s in silent[:4]],
    )


def _part(part: Service, facts: Facts, days: int) -> Said:
    state = next((s for s in facts.states if s.service == part.id), None)
    text = f"{part.name}: {part.role} " if part.role else f"{part.name}. "
    text += f"It is {_WORDS[_of(state)]}." if state else ""
    if state and state.health == Health.FAILING:
        text += f" {state.error_rate:.0%} of its requests fail."
    t = facts.trends.get(days)
    mine = next((w for w in t["worst"] if w["id"] == part.id), None) if t else None
    if mine and mine["share"]:
        text += f" In the last {_span(days)}, {mine['failed']:,} of its requests failed ({mine['share']:.2%})."
    seen = [m for m in facts.past if m.service == part.id]
    if seen:
        text += f" It was the cause of {len(seen)} earlier {'problem' if len(seen) == 1 else 'problems'}."
    return Said(text, [_link(part), *({"kind": "incident", "id": m.incident, "name": m.headline} for m in seen[:2])])


def _hello(facts: Facts, _: int) -> Said:
    return Said(f"Hello. Ask me about {facts.name}. {HELP}")


_TOPICS = (
    (r"\b(no data|missing|not measured|blind|silent)\b", _missing),
    (r"\b(run(ning)? out|fill\w*|soon|coming|ahead|warn\w*|predict\w*)\b", _soon),
    (r"\b(which|what) (part|service|system)s?\b|\b(worst|most|least reliable|weakest)\b", _worst),
    (r"\b(incidents?|history|before|earlier|past|open|who is|owner|investigat\w*)\b", _incidents),
    (r"\b(slow\w*|speed|fast\w*|latency|response times?|wait\w*)\b", _speed),
    (r"\b(month\w*|weeks?|weekly|trend\w*|days?|today|yesterday|lately|quarter|reliab\w*|uptime|availab\w*|better|worse|compar\w*)\b", _trend),
    (r"\b(now|status|wrong|broken|down|failing|healthy|ok|okay|working|things|going|customers?|affected|problems?)\b", _now),
    (r"^\W*(hi|hello|hey|thanks|thank you|help|what can you do)\b", _hello),
)  # fmt: skip


def as_facts(facts: Facts) -> dict[str, Any]:
    """What an AI model gets to see: names, numbers and headlines, never raw logs."""
    keep = ("requests", "failed", "share", "latency", "trouble_hours", "measured_hours")
    return {
        "company": facts.name,
        "is_live": facts.live,
        "parts": [
            {
                "id": s.service,
                "name": facts.services[s.service].name,
                "role": facts.services[s.service].role,
                "health": _of(s),
                "failing_percent": round(s.error_rate * 100, 1),
            }
            for s in facts.states[:120]
            if s.service in facts.services
        ],
        "customers_now": {k: facts.impact[k] for k in ("failed", "requests", "share")},
        "last_days": {
            str(days): {
                "total": {k: t["total"][k] for k in keep},
                "period_before": t["before"] and {k: t["before"][k] for k in keep},
                "failing_most": [{k: w[k] for k in ("id", *keep)} for w in t["worst"][:5]],
            }
            for days, t in facts.trends.items()
        },
        "past_problems": [
            {"headline": m.headline, "state": m.state, "looked_after_by": m.owner, "confirmed_right": m.right}
            for m in facts.past[:15]
        ],
        "filling_up": [w["text"] for w in facts.outlook],
    }
