"""The investigation itself, as a LangGraph state machine.

    look -> choose -> inspect -> choose -> ... -> conclude

Each node does one job. The reasoner (free rules or AI) is passed in, so the flow, the safety
checks and the step feed are identical whichever one is doing the thinking.
"""

from __future__ import annotations

import asyncio
import operator
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from whydown.domain.models import (
    Alternative,
    Call,
    CallStats,
    CauseKind,
    Diagnosis,
    Evidence,
    Health,
    Service,
    ServiceState,
    Step,
    StepKind,
    Strength,
)
from whydown.domain.ports import Reasoner, Telemetry
from whydown.investigation.ai_reasoner import AiUnavailable
from whydown.investigation.collect import collect
from whydown.investigation.evidence_reasoner import HARMLESS, clues_for, supports
from whydown.telemetry.past import AsItWas, earlier_trouble
from whydown.telemetry.signals import onset_minute

MAX_INSPECTIONS = 15


@dataclass(frozen=True, slots=True)
class Case:
    services: dict[str, Service]
    calls: Sequence[Call]
    states: dict[str, ServiceState]
    call_stats: Sequence[CallStats]
    evidence: Sequence[Evidence]
    inspected: Sequence[str]


class _State(TypedDict, total=False):
    services: dict[str, Service]
    calls: Sequence[Call]
    states: dict[str, ServiceState]
    call_stats: Sequence[CallStats]
    evidence: Annotated[list[Evidence], operator.add]
    inspected: Annotated[list[str], operator.add]
    began: float | None
    target: str | None


@dataclass(frozen=True, slots=True)
class Context:
    """What one run needs. Kept out of the graph so the graph is built once and reused."""

    telemetry: Telemetry
    past: AsItWas | None = None  # set when the trouble is already over


class Investigator:
    def __init__(self, reasoner: Reasoner, fallback: Reasoner) -> None:
        self._reasoner, self._fallback = reasoner, fallback
        graph = StateGraph(_State, context_schema=Context)
        graph.add_node("look", self._look)
        graph.add_node("choose", self._choose)
        graph.add_node("inspect", self._inspect)
        graph.add_node("conclude", self._conclude)
        graph.add_edge(START, "look")
        graph.add_edge("look", "choose")
        graph.add_conditional_edges("choose", self._route)
        graph.add_edge("inspect", "choose")
        graph.add_edge("conclude", END)
        self._graph = graph.compile()

    async def run(self, telemetry: Telemetry) -> AsyncIterator[Step]:
        """Yield steps as they happen. The last one always carries a diagnosis."""
        seq = 0
        past = await earlier_trouble(telemetry)
        # Each inspection is two graph steps, plus looking around and concluding.
        config: RunnableConfig = {"recursion_limit": MAX_INSPECTIONS * 2 + 6}
        run = self._graph.astream(_State(), config, context=Context(past or telemetry, past), stream_mode="custom")
        async for step in run:
            if isinstance(step, Step):
                seq += 1
                yield step.model_copy(update={"seq": seq})

    # ---- Nodes ----------------------------------------------------------------------------

    async def _look(self, state: _State, runtime: Runtime[Context]) -> dict[str, Any]:
        t = runtime.context.telemetry
        services, calls, states, stats = await asyncio.gather(t.services(), t.calls(), t.states(), t.call_stats())
        unwell = [s for s in states if s.health not in (Health.OK, Health.NO_DATA)]
        plain = (
            f"{len(unwell)} of {len(services)} parts look unwell. One of them is probably "
            "the cause. The rest are just feeling the effects."
            if len(unwell) > 1
            else "One part looks unwell. Let me check it."
            if unwell
            else "Every part looks well. Let me double-check."
        )
        past = runtime.context.past
        if past:
            plain = (
                f"Everything looks well now, but there was trouble from minute {past.start_minute:.0f} to minute "
                f"{past.end_minute:.0f}. Let me find out what it was."
            )
        _say(StepKind.LOOK, plain)
        rows = await asyncio.gather(*(t.series(s.service) for s in unwell))
        starts = [onset_minute(x) for series in rows for x in series if x.name in ("errors", "latency")]
        return {
            "services": {s.id: s for s in services},
            "calls": calls,
            "states": {s.service: s for s in states},
            "call_stats": stats,
            "began": min((x for x in starts if x is not None), default=None),
        }

    async def _choose(self, state: _State) -> dict[str, Any]:
        case = _case(state)
        if len(case.inspected) >= MAX_INSPECTIONS:
            return {"target": None}
        try:
            target = await self._reasoner.next_service(case)
        except AiUnavailable:
            target = await self._fallback.next_service(case)
        return {"target": target if target in case.services and target not in case.inspected else None}

    @staticmethod
    def _route(state: _State) -> Literal["inspect", "conclude"]:
        return "inspect" if state.get("target") else "conclude"

    async def _inspect(self, state: _State, runtime: Runtime[Context]) -> dict[str, Any]:
        service = state["services"][state["target"] or ""]
        _say(StepKind.INSPECT, f"Checking {service.name}.", service.id)
        names = {s.id: s.name for s in state["services"].values()}
        found = await collect(runtime.context.telemetry, service, names, state["states"], state.get("began"))
        if found:
            _say(StepKind.FOUND, found[0].plain + ".", service.id, found)
        else:
            _say(StepKind.CLEARED, f"{service.name} looks fine.", service.id)
        return {"evidence": found, "inspected": [service.id]}

    async def _conclude(self, state: _State, runtime: Runtime[Context]) -> dict[str, Any]:
        case = _case(state)
        try:
            diagnosis = await self._reasoner.conclude(case)
        except AiUnavailable:
            diagnosis = await self._fallback.conclude(case)
        rules = await self._fallback.conclude(case)
        if not is_grounded(diagnosis, case):
            diagnosis = rules
        elif diagnosis is not rules and self._reasoner is not self._fallback:
            diagnosis = _second_opinion(diagnosis, rules)
        if past := runtime.context.past:
            diagnosis = _already_over(diagnosis, past)
        _say(StepKind.VERDICT, diagnosis.headline + ".", diagnosis.service, diagnosis=diagnosis)
        return {}


def _already_over(d: Diagnosis, past: AsItWas) -> Diagnosis:
    when = f"minute {past.start_minute:.0f} to minute {past.end_minute:.0f}"
    if d.cause in (CauseKind.HEALTHY, CauseKind.UNKNOWN):
        headline = "Everything works now, but it did not earlier"
        plain = f"There was trouble from {when}. The clues do not show clearly what caused it."
        return d.model_copy(
            update={
                "cause": CauseKind.UNKNOWN,
                "headline": headline,
                "explanation": plain,
                "strength": Strength.WEAK,
                "ended_minute": past.end_minute,
                "fix": None,
            }
        )
    note = f"This is already over. It lasted from {when}. It can come back, because the cause may still be there."
    return d.model_copy(update={"ended_minute": past.end_minute, "notes": (note, *d.notes)})


def _second_opinion(ai: Diagnosis, rules: Diagnosis) -> Diagnosis:
    """Show what the rules thought next to the AI's answer, above all when they disagree."""
    # The model's own confidence is not used. An answer is only strong if the rules found the same.
    ai = ai.model_copy(update={"notes": rules.notes})
    if (ai.service, ai.cause) == (rules.service, rules.cause):
        ai = ai.model_copy(update={"strength": rules.strength})
    if (ai.service, ai.cause) == (rules.service, rules.cause) or rules.service is None:
        return ai.model_copy(update={"other_causes": rules.other_causes, "alternatives": rules.alternatives})
    other = Alternative(
        service=rules.service,
        cause=rules.cause,
        headline=rules.headline,
        evidence_ids=rules.evidence_ids,
        against=("The AI model weighed the same clues differently. The built-in rules prefer this one.",),
    )
    return ai.model_copy(update={"alternatives": (other, *rules.alternatives)[:3]})


def is_grounded(diagnosis: Diagnosis, case: Case) -> bool:
    """A named cause must point at an inspected service and quote real clues that fit the part and the failure."""
    if diagnosis.cause == CauseKind.UNKNOWN:
        return True
    if diagnosis.cause == CauseKind.HEALTHY:
        # A log line saying "tell them all is well" must never be able to hide a real outage.
        seen = all(s.health not in (Health.SLOW, Health.FAILING, Health.NO_DATA) for s in case.states.values())
        return seen and all(e.code in HARMLESS for e in case.evidence)
    known = {e.id: e for e in case.evidence}
    if diagnosis.service not in case.inspected or not diagnosis.evidence_ids:
        return False
    if not set(diagnosis.evidence_ids) <= known.keys():
        return False
    # A real clue about another part, or about another kind of failure, proves nothing.
    quoted = {known[i].code for i in diagnosis.evidence_ids if supports(known[i], diagnosis.service or "")}
    return bool(quoted & clues_for(diagnosis.cause, diagnosis.service or ""))


def _case(state: _State) -> Case:
    return Case(
        services=state["services"],
        calls=state["calls"],
        states=state["states"],
        call_stats=state["call_stats"],
        evidence=state.get("evidence", []),
        inspected=state.get("inspected", []),
    )


def _say(
    kind: StepKind,
    plain: str,
    service: str | None = None,
    evidence: Sequence[Evidence] = (),
    diagnosis: Diagnosis | None = None,
) -> None:
    get_stream_writer()(
        Step(
            seq=0,
            kind=kind,
            service=service,
            plain=plain,
            evidence=tuple(evidence),
            diagnosis=diagnosis,
        )
    )
