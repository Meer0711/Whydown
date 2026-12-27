"""The free, offline reasoner. It follows the trail of failing calls to where the trouble starts.

It needs no AI model, so anyone can run the app at no cost, and it is a fair yardstick for the AI.
"""

from __future__ import annotations

from dataclasses import dataclass

from whydown.domain.models import Alternative, CauseKind, Diagnosis, Evidence, Finding, Health, ServiceState, Strength
from whydown.domain.ports import CaseFile
from whydown.investigation.plain import EXPLANATIONS, HEADLINES, PREVENT, fill, fix_for

# (cause, clues that point to it, clue that must be present). Earlier rows win a tie.
_RULES: tuple[tuple[CauseKind, dict[str, float], str | None], ...] = (
    (CauseKind.CERTIFICATE_EXPIRED, {"log_certificate": 5}, "log_certificate"),
    (
        CauseKind.TRAFFIC_SURGE,
        {"traffic_high": 3.5, "log_shedding": 2, "cpu_high": 1},
        "traffic_high",
    ),
    (CauseKind.DISK_FULL, {"disk_high": 3, "log_disk": 2.5}, None),
    (CauseKind.CONNECTIONS_FULL, {"connections_high": 3, "log_connections": 2.5}, None),
    (CauseKind.MEMORY_FULL, {"memory_high": 3, "log_memory": 2.5, "log_exit": 1.5}, None),
    (CauseKind.QUEUE_STUCK, {"backlog_high": 3, "log_queue": 2.5}, None),
    (CauseKind.CPU_OVERLOAD, {"cpu_high": 3, "log_busy": 2.5}, None),
    (CauseKind.BAD_CONFIG, {"change_config": 3, "log_config": 2.5}, None),
    (CauseKind.BAD_RELEASE, {"change_release": 2, "log_crash": 2.5}, None),
    (CauseKind.WENT_SILENT, {"went_silent": 3, "log_exit": 2.5}, "went_silent"),
    # A person's word counts, but strong machine evidence at another part outweighs it.
    (CauseKind.TEAM_REPORT, {"team_stopped": 3.5, "team_slowed": 2.5}, None),
)
_ENOUGH, _CLEAR, _STRONG = 2.0, 3.5, 4.5
# Clues that alone do not mean anything is broken.
HARMLESS = frozenset({"no_metrics", "team_note", "went_silent"})


def supports(clue: Evidence, service: str) -> bool:
    """Is this clue about this part? Its callers' complaints about it count too."""
    return clue.service == service or clue.code in (f"calls:{service}", f"blames:{service}") or clue.code == "log_reset"


def clues_for(cause: CauseKind, service: str) -> set[str]:
    """The clues that can support this kind of failure."""
    if cause in (CauseKind.PARTNER_OUTAGE, CauseKind.NETWORK_FAULT):
        return {f"calls:{service}", f"blames:{service}", "errors_high", "slow", "log_reset"}
    return next((set(weights) for kind, weights, _ in _RULES if kind == cause), set())


@dataclass(frozen=True, slots=True)
class _Suspect:
    service: str
    cause: CauseKind
    score: float
    evidence: tuple[Evidence, ...]
    proven: bool = False  # strong enough to be a separate cause, not just a side effect


class EvidenceReasoner:
    async def next_service(self, case: CaseFile) -> str | None:
        """Start where customers feel it, then keep stepping to the worst call below."""
        done = set(case.inspected)
        trail = [
            (max(stat.error_rate, min((stat.latency_ratio - 1) / 20, 0.5)), stat.callee)
            for stat in case.call_stats
            if stat.caller in done and stat.callee not in done and (stat.error_rate > 0.04 or stat.latency_ratio > 1.5)
        ]
        if trail:
            return max(trail)[1]
        unwell = [s for s in case.states.values() if s.health != Health.OK and s.service not in done]
        if unwell:
            return max(unwell, key=_severity).service
        # Last, look behind parts in trouble for ones nobody can measure. A cause can hide there.
        troubled = {s.service for s in case.states.values() if s.health in (Health.SLOW, Health.FAILING)}
        hidden = [
            c.callee
            for c in case.calls
            if c.caller in troubled and c.callee not in done and c.callee in case.states and case.states[c.callee].blind
        ]
        return hidden[0] if hidden else None

    async def conclude(self, case: CaseFile) -> Diagnosis:
        unseen = [s.service for s in case.states.values() if s.health == Health.NO_DATA]
        unseen = [case.services[s].name for s in unseen if s in case.services and not case.services[s].external]
        if all(e.code in HARMLESS for e in case.evidence):
            found = _diagnosis(None, "", CauseKind.HEALTHY, 0.4 if unseen else 0.95, tuple(case.evidence))
            if not unseen:
                return found.model_copy(update={"strength": Strength.STRONG})
            names = _listed(unseen)
            return found.model_copy(
                update={
                    "headline": "I found no problem, but I cannot see everything",
                    "explanation": f"The parts I can measure work normally. I have no current readings for {names}, "
                    "so I cannot say whether that is well.",
                    "strength": Strength.WEAK,
                }
            )

        ranked = [s for sid in case.inspected for s in self._judge(case, sid)]
        origins = self._unexplained(case, {s.service for s in ranked})
        if not ranked:
            unclear = _diagnosis(None, "", CauseKind.UNKNOWN, 0.2, tuple(case.evidence[:4]))
            notes = (f"I have no current readings for {_listed(unseen)}. The cause may be there.",) if unseen else ()
            if origins:
                name = case.services[origins[0]].name
                unclear = unclear.model_copy(
                    update={
                        "service": origins[0],
                        "headline": f"The trouble starts at {name}, but I cannot see why",
                        "explanation": f"{name} is not well, while everything it relies on works. Its data does not "
                        "show the reason. Look at its error messages and latest changes first.",
                    }
                )
            return unclear.model_copy(update={"strength": Strength.WEAK, "notes": notes})
        best = max(ranked, key=lambda s: s.score)
        effect = best
        if best.cause == CauseKind.CONNECTIONS_FULL and (source := self._who_filled(case, best, ranked)):
            best = source
        rest = sorted((s for s in ranked if s is not best), key=lambda s: -s.score)
        rivals = (s.score for s in rest if s.service not in (best.service, effect.service))
        margin = max(best.score - max(rivals, default=0), 0)
        certainty = min(0.55 + 0.05 * best.score + 0.04 * margin, 0.97)

        separate: list[_Suspect] = []
        for s in rest:
            known = {best.service, effect.service, *(o.service for o in separate)}
            if s.service not in known and (s.proven or self._explains_more(case, s, known)):
                separate.append(s)
        if separate:  # two real problems do not make the first one less certain
            certainty = max(certainty, min(0.55 + 0.05 * best.score, 0.9))
        suspected = {s.service for s in ranked}
        limits = [
            f"{case.services[s].name} is also not well, and nothing it relies on explains that. Check it too."
            for s in origins[:2]
        ]
        strength = _strength(best, certainty)
        if effect is not best:
            name = case.services[effect.service].name
            limits.insert(
                0,
                f"{name} filled up right after this update, which is probably an effect of it. If going back does not "
                f"help, look at {name} next.",
            )
            strength = Strength.SOME  # one thing following another is a good clue, but not proof
        diagnosis = _diagnosis(
            best.service,
            case.services[best.service].name,
            best.cause,
            round(certainty, 2),
            best.evidence,
            tuple(sid for sid in case.inspected if sid not in suspected),
        )
        return diagnosis.model_copy(
            update={
                "strength": strength,
                "notes": tuple(limits),
                "other_causes": tuple(self._finding(case, s) for s in separate[:3]),
                "alternatives": tuple(self._alternative(case, s, best) for s in rest if s not in separate)[:3],
            }
        )

    @staticmethod
    def _finding(case: CaseFile, s: _Suspect) -> Finding:
        name = case.services[s.service].name
        return Finding(
            service=s.service,
            cause=s.cause,
            headline=fill(HEADLINES[s.cause], name),
            explanation=fill(EXPLANATIONS[s.cause], name),
            score=round(min(0.55 + 0.05 * s.score, 0.95), 2),
            strength=_strength(s, 0.55 + 0.05 * s.score),
            evidence_ids=tuple(e.id for e in s.evidence),
            fix=fix_for(s.cause, name),
        )

    def _alternative(self, case: CaseFile, s: _Suspect, best: _Suspect) -> Alternative:
        """Say plainly why this explanation came second."""
        name, winner = case.services[s.service].name, case.services[best.service].name
        against = []
        if s.cause == CauseKind.CONNECTIONS_FULL and any(
            c.caller == best.service and c.callee == s.service for c in case.calls
        ):
            against.append(f"It filled up right after {winner} was changed, so this is probably the effect.")
        failing = [e for e in case.evidence if e.service == s.service and e.code.startswith("calls:")]
        if s.service != best.service and failing:
            against.append(f"{name} relies on other parts that are failing too, so it may only be feeling the effects.")
        starts = [_onset(s.evidence), _onset(best.evidence)]
        if starts[0] is not None and starts[1] is not None and starts[0] > starts[1] + 0.5:
            against.append(f"The trouble at {winner} began {starts[0] - starts[1]:.0f} minutes earlier.")
        if len({e.source for e in s.evidence}) < 2:
            against.append("Only one kind of clue points to it.")
        if not against:
            against.append(f"The clues for {winner} are stronger.")
        return Alternative(
            service=s.service,
            cause=s.cause,
            headline=fill(HEADLINES[s.cause], name),
            evidence_ids=tuple(e.id for e in s.evidence),
            against=tuple(against),
        )

    def _judge(self, case: CaseFile, service: str) -> list[_Suspect]:
        clues = {e.code: e for e in case.evidence if e.service == service}
        bad_callees = [code.split(":", 1)[1] for code in clues if code.startswith("calls:")]
        state = case.states.get(service)

        ranked: list[_Suspect] = []
        for cause, weights, required in _RULES:
            if required and required not in clues:
                continue
            blamed = tuple(e for e in case.evidence if e.code == f"blames:{service}")
            if cause == CauseKind.WENT_SILENT and (
                "memory_high" in clues
                or case.services[service].external
                or not (blamed or self._callers_in_trouble(case, service))
            ):
                continue  # the full memory explains it better, or everyone who needs it is fine
            hits = tuple(clues[c] for c in weights if c in clues)
            score = sum(weights[e.code] for e in hits)
            # Strong clues of two different kinds, found at this part itself, stand on their own.
            proven = score >= _STRONG and len({e.source for e in hits}) >= 2
            if score >= _ENOUGH:
                # Being unwell while everything below is fine is what a true source looks like.
                score += 0 if bad_callees else 1.5
                symptoms = tuple(
                    clues[c]
                    for c in ("errors_high", "slow", "team_stopped", "team_slowed", "team_note")
                    if c in clues and c not in weights
                )
                if cause == CauseKind.WENT_SILENT:
                    symptoms += blamed
                ranked.append(_Suspect(service, cause, score, hits + symptoms, proven))

        if case.services[service].external and (
            (state and state.health in (Health.SLOW, Health.FAILING)) or self._calls_to(case, service)
        ):
            ranked.append(_Suspect(service, CauseKind.PARTNER_OUTAGE, 4.5, self._calls_to(case, service), True))
        elif case.services[service].external and state and state.blind:
            blamed = tuple(e for e in case.evidence if e.code == f"blames:{service}")
            if blamed:
                ranked.append(_Suspect(service, CauseKind.PARTNER_OUTAGE, 4.0, blamed))
        for stat in case.call_stats:
            # The caller sees failures but the service itself is well: the line between them is bad.
            quiet = state is not None and state.health in (Health.OK, Health.STRAINED)
            if stat.callee == service and stat.error_rate > 0.1 and quiet:
                calls = self._calls_to(case, service)
                resets = tuple(e for e in case.evidence if e.service == stat.caller and e.code == "log_reset")
                ranked.append(
                    _Suspect(service, CauseKind.NETWORK_FAULT, 3.5 + len(resets), calls + resets, bool(resets))
                )
        return ranked

    @staticmethod
    def _explains_more(case: CaseFile, s: _Suspect, known: set[str]) -> bool:
        """True if a part that relies on this one is in trouble, and nothing already named could be the reason."""
        if s.score < _CLEAR:
            return False
        needs: dict[str, set[str]] = {}
        for c in case.calls:
            if not c.background:
                needs.setdefault(c.caller, set()).add(c.callee)

        def reaches(start: str) -> bool:
            waiting, seen = [start], {start}
            while waiting:
                here = waiting.pop()
                if here in known:
                    return True
                new = needs.get(here, set()) - seen
                seen |= new
                waiting += new
            return False

        unwell = {x.service for x in case.states.values() if x.health in (Health.SLOW, Health.FAILING)}
        return any(s.service in needs.get(u, set()) and not reaches(u) for u in unwell)

    @staticmethod
    def _who_filled(case: CaseFile, full: _Suspect, ranked: list[_Suspect]) -> _Suspect | None:
        """Connections are opened by callers. If one of them was changed just before they ran out, start there."""
        began = _onset(full.evidence)
        callers = {c.caller for c in case.calls if c.callee == full.service}
        changed = []
        for s in ranked:
            when = next((e.onset_minute for e in s.evidence if e.code in ("change_release", "change_config")), None)
            if (
                s.service in callers
                and s.proven
                and when is not None
                and began is not None
                and -1 <= began - when <= 10
            ):
                changed.append(s)
        return changed[0] if len(changed) == 1 else None  # with two changes, nobody can tell which it was

    @staticmethod
    def _unexplained(case: CaseFile, suspected: set[str]) -> list[str]:
        """Parts in trouble that rely on nothing broken, and that no suspect stands for."""
        unwell = {s.service for s in case.states.values() if s.health in (Health.SLOW, Health.FAILING)}
        shaky = unwell | suspected | {s.callee for s in case.call_stats if s.error_rate > 0.04 or s.latency_ratio > 1.5}
        needs = {(c.caller, c.callee) for c in case.calls}
        found = [
            s
            for s in case.inspected
            if s in unwell and s not in suspected and not any(a == s and b in shaky and b != s for a, b in needs)
        ]
        return sorted(found, key=lambda s: -_severity(case.states[s]))

    @staticmethod
    def _callers_in_trouble(case: CaseFile, service: str) -> bool:
        callers = {c.caller for c in case.calls if c.callee == service}
        return any(case.states[c].health in (Health.SLOW, Health.FAILING) for c in callers if c in case.states)

    @staticmethod
    def _calls_to(case: CaseFile, service: str) -> tuple[Evidence, ...]:
        return tuple(e for e in case.evidence if e.code == f"calls:{service}")


def _onset(evidence: tuple[Evidence, ...]) -> float | None:
    return min((e.onset_minute for e in evidence if e.onset_minute is not None and e.source == "metric"), default=None)


def _strength(s: _Suspect, score: float) -> Strength:
    """Strong needs clues of at least two different kinds, because one kind alone can mislead."""
    kinds = len({e.source for e in s.evidence})
    if score >= 0.85 and kinds >= 2:
        return Strength.STRONG
    return Strength.SOME if score >= 0.65 else Strength.WEAK


def _listed(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _severity(state: ServiceState) -> float:
    return state.error_rate * 10 + state.latency_ratio + (0.5 if state.health == Health.NO_DATA else 0)


def _diagnosis(
    service: str | None,
    name: str,
    cause: CauseKind,
    certainty: float,
    evidence: tuple[Evidence, ...],
    cleared: tuple[str, ...] = (),
) -> Diagnosis:
    return Diagnosis(
        service=service,
        cause=cause,
        score=certainty,
        headline=fill(HEADLINES[cause], name),
        explanation=fill(EXPLANATIONS[cause], name),
        evidence_ids=tuple(e.id for e in evidence),
        ruled_out=cleared,
        fix=fix_for(cause, name),
        prevent=fill(PREVENT.get(cause, ""), name),
    )
