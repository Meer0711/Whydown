"""Everything around the answer: the replay, the impact, similar past problems, and what people said."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Sequence
from typing import Any, Protocol

from whydown.analysis.ask import Answer, answer, suggestions
from whydown.analysis.impact import impact
from whydown.analysis.outlook import outlook
from whydown.analysis.timeline import timeline
from whydown.domain.models import CauseKind, Incident, Memory, Strength
from whydown.domain.ports import Telemetry
from whydown.investigation.ai_reasoner import AiReasoner, AiUnavailable


class MemoryStore(Protocol):
    async def remember(self, workspace: str, memory: Memory) -> None: ...
    async def recall(self, incident: str) -> Memory | None: ...
    async def past(self, workspace: str, limit: int = 100) -> list[Memory]: ...


SHARED = ("", "public")


class NotKept(RuntimeError): ...


class Insight:
    def __init__(self, memories: MemoryStore, ai: AiReasoner | None) -> None:
        self._memories, self._ai = memories, ai

    async def around(self, incident: Incident, telemetry: Telemetry) -> dict[str, Any]:
        replay, cost, ahead, past, mine = await asyncio.gather(
            timeline(telemetry),
            impact(telemetry),
            outlook(telemetry),
            self._memories.past(incident.workspace),
            self._memories.recall(incident.id),
        )
        return {
            "timeline": replay,
            "impact": cost,
            "outlook": ahead,
            "similar": similar(incident, past),
            "outcome": mine if mine and mine.right is not None else None,
            "suggestions": suggestions(incident),
        }

    async def remember(self, incident: Incident) -> None:
        """Called once an answer is ready."""
        d = incident.diagnosis
        if incident.workspace in SHARED:
            return  # visitors without an account share these, so nothing one of them writes is shown to another
        if d is None or await self._memories.recall(incident.id):
            return
        memory = Memory(
            incident=incident.id,
            at=time.time(),
            place=incident.place,
            service=d.service,
            cause=d.cause,
            headline=d.headline,
            strength=d.strength,
            alarm=incident.alarm,
            state="done" if d.cause == CauseKind.HEALTHY else "open",
        )
        await self._memories.remember(incident.workspace, memory)

    async def judge(
        self, incident: Incident, right: bool, fixed: bool | None, actual: str, note: str, by: str
    ) -> Memory:
        """People say whether the answer was right. The next similar problem shows what they learned."""
        await self.remember(incident)
        memory = await self._memories.recall(incident.id)
        if memory is None:
            raise NotKept
        words = {"right": right, "fixed": fixed, "actual": actual, "note": note, "by": by}
        memory = memory.model_copy(update=words)
        await self._memories.remember(incident.workspace, memory)
        return memory

    async def follow(self, incident: Incident, state: str, owner: str | None) -> Memory:
        """The team keeps track of who is working on it."""
        await self.remember(incident)
        memory = await self._memories.recall(incident.id)
        if memory is None:
            raise NotKept
        memory = memory.model_copy(update={"state": state, "owner": memory.owner if owner is None else owner})
        await self._memories.remember(incident.workspace, memory)
        return memory

    async def history(self, workspace: str) -> dict[str, Any]:
        past = await self._memories.past(workspace)
        judged = [m for m in past if m.right is not None]
        # What people confirmed is the only honest measure of how far to trust "strong" and "weak".
        by_strength = {
            s.value: {"judged": len(group), "right": sum(bool(m.right) for m in group)}
            for s in Strength
            if (group := [m for m in judged if m.strength == s])
        }
        return {
            "past": past,
            "judged": len(judged),
            "right": sum(bool(m.right) for m in judged),
            "by_strength": by_strength,
        }

    async def ask(self, question: str, incident: Incident, telemetry: Telemetry, use_ai: bool = True) -> Answer:
        facts = await self.around(incident, telemetry)
        services = {s.id: s for s in await telemetry.services()}
        if self._ai and use_ai:
            try:
                text, ids = await self._ai.reply(question, incident, facts["impact"], list(services.values()))
                known = {e.id for e in incident.evidence}
                allowed = f"{incident.model_dump_json()} {json.dumps(facts, default=str)} {question}"
                if (
                    text and ids and set(ids) <= known and numbers(text) <= numbers(allowed)
                ):  # an answer without real clues is a guess
                    return Answer(text=text, evidence_ids=tuple(ids), by="ai")
            except AiUnavailable:
                pass
        return answer(question, incident, facts, services, await telemetry.calls())


def numbers(text: str, spoken: bool = False) -> set[str]:
    """Numbers an AI writes must come from the facts. Small ones such as "two parts" or "3 clues" are harmless.

    `spoken` also allows the ways people say a number: 0.0123 as 1.23, 1.2 or 98.77 percent, and 12345.6 as 12346.
    """
    plain = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    found = {n for n in re.findall(r"\d+(?:\.\d+)?", plain) if float(n) > 10 or spoken}
    if not spoken:
        return found
    ways = set(found)
    for n in found:
        value = float(n)
        for v in (value, value * 100, 100 - value * 100, 100 - value):
            ways |= {f"{v:.{d}f}" for d in range(3)} | {f"{v:.{d}f}".rstrip("0").rstrip(".") for d in (1, 2)}
    return ways


def similar(incident: Incident, past: Sequence[Memory]) -> list[Memory]:
    """Earlier problems at the same part of the same company, most alike first."""
    d = incident.diagnosis
    if d is None or d.cause in (CauseKind.HEALTHY, CauseKind.UNKNOWN):
        return []
    alike = [
        m
        for m in past
        if m.incident != incident.id and m.place == incident.place and m.at <= incident.created_at + 60
        if m.service == d.service and m.cause not in (CauseKind.HEALTHY, CauseKind.UNKNOWN)
    ]
    return sorted(alike, key=lambda m: (m.cause != d.cause, -m.at))[:3]
