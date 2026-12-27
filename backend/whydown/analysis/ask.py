"""Answers questions about one investigation, using only what it found.

This is a plain lookup, not a chatbot. If a question is about something it does not know, it says
so. A connected AI model can answer more freely, but its answers must quote real clues.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from whydown.domain.models import Call, CauseKind, Diagnosis, Incident, Service, Strength


class Answer(BaseModel):
    text: str
    evidence_ids: tuple[str, ...] = ()
    by: str = "rules"


_TOPICS: list[tuple[str, str]] = [
    ("sure", r"\b(sure|certain|confiden\w*|trust|reliable|proof|prove|know this)\b"),
    ("prevent", r"\b(prevent\w*|avoid|next time|again|in future|in the future)\b"),
    ("changes", r"\b(chang\w*|updates?|release\w*|deploy\w*|new version)\b"),
    ("before", r"\b(before|past|history|seen this|similar|last time)\b"),
    ("fix", r"\b(fix\w*|solve|repair|do now|should (we|i)|what do (we|i)|next step|help)\b"),
    ("other", r"\b(else|other|another|alternative\w*|instead|second)\b"),
    ("impact", r"\b(customers?|affect\w*|impact|how many|how bad|visitors?|cost|serious|money)\b"),
    ("start", r"\b(when|start\w*|began|begin|how long|since)\b"),
    ("why", r"\b(why|cause\w*|happen\w*|wrong|reason|problem|explain|down)\b"),
]


def suggestions(incident: Incident) -> list[str]:
    d = incident.diagnosis
    if d is None or d.cause == CauseKind.UNKNOWN:
        return ["What changed?", "Who was affected?"]
    if d.cause == CauseKind.HEALTHY:
        return ["How sure are you?", "What changed?"]
    return ["How sure are you?", "What changed before it?", "Who was affected?", "How do we prevent this?"]


def answer(
    question: str,
    incident: Incident,
    facts: dict[str, Any],
    services: dict[str, Service],
    calls: Sequence[Call],
) -> Answer:
    d = incident.diagnosis
    if d is None:
        return Answer(text="There is no answer yet. Ask again when the investigation has finished.")
    asked = question.lower()
    named = [s for s in services.values() if re.search(rf"\b({re.escape(s.name.lower())}|{re.escape(s.id)})\b", asked)]
    if named:
        return _about(max(named, key=lambda s: len(s.name)), incident, d, services, calls)
    topic = next((name for name, words in _TOPICS if re.search(words, asked)), "")
    if not topic:
        return Answer(
            text="I can only answer from this investigation. Try asking about the cause, what changed, when it "
            "started, who was affected, the fix, or one part by its name."
        )
    return _BY_TOPIC[topic](incident, d, facts, services)


_WORDS = {Strength.STRONG: "strong", Strength.SOME: "fair, but not strong", Strength.WEAK: "weak"}


def _sure(_: Incident, d: Diagnosis, __: dict[str, Any], ___: dict[str, Service]) -> Answer:
    text = f"The evidence is {_WORDS[d.strength]}. It rests on {len(d.evidence_ids)} clues."
    text += "".join(f" {n}" for n in d.notes)
    if d.alternatives:
        a = d.alternatives[0]
        text += f" The next best explanation is “{a.headline}”. {a.against[0]}"
    elif d.service:
        text += " No other explanation fitted the clues well."
    return Answer(text=text, evidence_ids=d.evidence_ids)


def _prevent(_: Incident, d: Diagnosis, __: dict[str, Any], ___: dict[str, Service]) -> Answer:
    return Answer(text=d.prevent or "There was no problem to prevent.")


def _before(_: Incident, d: Diagnosis, facts: dict[str, Any], __: dict[str, Service]) -> Answer:
    past = facts["similar"]
    if not past:
        return Answer(text="I have not seen trouble at this part before in this workspace.")
    m = past[0]
    text = f"Yes. Earlier I found: “{m.headline}”."
    if m.right is not None:
        text += " Someone confirmed it was right." if m.right else f" It was wrong. {m.actual}".rstrip()
    if m.note:
        text += f" They noted: “{m.note}”"
    return Answer(text=text)


def _fix(_: Incident, d: Diagnosis, __: dict[str, Any], ___: dict[str, Service]) -> Answer:
    if not d.fix:
        return Answer(text="I have no fix to suggest for this.")
    more = "".join(f" Then look at the second problem: {o.fix.title.lower()}." for o in d.other_causes if o.fix)
    return Answer(text=f"{d.fix.title}. {d.fix.detail} Risk: {d.fix.risk}{more}", evidence_ids=d.evidence_ids)


def _other(_: Incident, d: Diagnosis, __: dict[str, Any], ___: dict[str, Service]) -> Answer:
    text = " ".join(f"There is a second, separate problem: {o.headline}." for o in d.other_causes)
    text += " ".join(
        f" It could also be “{a.headline}”, but this is less likely. {a.against[0]}" for a in d.alternatives
    )
    ids = tuple(
        i for ids in (*(o.evidence_ids for o in d.other_causes), *(a.evidence_ids for a in d.alternatives)) for i in ids
    )
    return Answer(text=text.strip() or "Nothing else fitted the clues well.", evidence_ids=ids)


def _changes(_: Incident, d: Diagnosis, facts: dict[str, Any], services: dict[str, Service]) -> Answer:
    events = facts["timeline"]["events"]
    if not events:
        return Answer(text="No updates or changes were recorded in this time.")
    listed = "; ".join(
        f"minute {e['minute']:.0f}, {services[e['service']].name if e['service'] in services else e['service']}: "
        f"{e['text'].rstrip('.')}"
        for e in events[-5:]
    )
    linked = any(e["service"] == d.service for e in events) and d.cause in (CauseKind.BAD_RELEASE, CauseKind.BAD_CONFIG)
    end = (
        " The one at the broken part is the likely cause."
        if linked
        else " None of them explains the trouble by itself."
    )
    listed = listed[:1].upper() + listed[1:]
    return Answer(text=f"{listed}.{end if d.service else ''}")


def _impact(_: Incident, __: Diagnosis, facts: dict[str, Any], ___: dict[str, Service]) -> Answer:
    i = facts["impact"]
    if not i["failed"]:
        return Answer(text="I measured no failed requests at the parts customers use directly.")
    parts = ", ".join(p["name"] for p in i["parts"][:3])
    return Answer(
        text=f"{'At least' if i['at_least'] else 'About'} {i['failed']:,} requests from customers failed. That is {i['share']:.1%} of this time window. "
        f"The parts hit hardest: {parts}."
    )


def _start(_: Incident, d: Diagnosis, facts: dict[str, Any], __: dict[str, Service]) -> Answer:
    i = facts["impact"]
    if i["started_minute"] is None:
        return Answer(text="I could not see a clear start in the measurements.")
    return Answer(
        text="It began before your data starts, so I cannot say when."
        if i["began_earlier"]
        else f"Errors began to rise around minute {i['started_minute']:.0f}. "
        + (f"It ended around minute {i['ended_minute']:.0f}." if i["ended_minute"] else "It is still going on."),
        evidence_ids=d.evidence_ids[:1],
    )


def _why(_: Incident, d: Diagnosis, __: dict[str, Any], ___: dict[str, Service]) -> Answer:
    return Answer(text=f"{d.headline}. {d.explanation}", evidence_ids=d.evidence_ids)


_BY_TOPIC = {
    "sure": _sure,
    "prevent": _prevent,
    "before": _before,
    "fix": _fix,
    "other": _other,
    "changes": _changes,
    "impact": _impact,
    "start": _start,
    "why": _why,
}


def _about(
    part: Service, incident: Incident, d: Diagnosis, services: dict[str, Service], calls: Sequence[Call]
) -> Answer:
    clues = [e for e in incident.evidence if e.service == part.id]
    ids = tuple(e.id for e in clues[:4])
    if part.id == d.service:
        return Answer(text=f"This is where the trouble starts. {d.explanation}", evidence_ids=d.evidence_ids)
    if second := next((o for o in d.other_causes if o.service == part.id), None):
        return Answer(
            text=f"This is a second, separate problem. {second.explanation}", evidence_ids=second.evidence_ids
        )
    state = next((s for s in incident.states if s.service == part.id), None)
    unwell = state is not None and state.health not in ("ok", "strained")
    if not unwell:
        return Answer(text=f"{part.name} was working normally.", evidence_ids=ids)
    if d.service and _leads_to(part.id, d.service, calls):
        name = services[d.service].name
        return Answer(text=f"{part.name} is only feeling the effects. It relies on {name}.", evidence_ids=ids)
    return Answer(
        text=f"{part.name} was also not well, but its clues are weaker than the main cause.", evidence_ids=ids
    )


def _leads_to(start: str, goal: str, calls: Sequence[Call]) -> bool:
    waiting, seen = [start], {start}
    while waiting:
        here = waiting.pop()
        if here == goal:
            return True
        for c in calls:
            if c.caller == here and c.callee not in seen:
                seen.add(c.callee)
                waiting.append(c.callee)
    return False
