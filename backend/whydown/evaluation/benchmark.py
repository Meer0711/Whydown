"""Measures how often the investigator is right, against a simple baseline.

    python -m whydown.evaluation.benchmark --seeds 40

Correct means the right service AND the right cause. A healthy shop must be called healthy.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from pathlib import Path

from whydown.domain.models import CauseKind, Diagnosis
from whydown.domain.ports import Reasoner, Telemetry
from whydown.domain.scenarios import SCENARIOS, Scenario
from whydown.investigation.evidence_reasoner import EvidenceReasoner
from whydown.investigation.graph import Investigator
from whydown.telemetry.simulator import SimulatedShop

Answer = tuple[str | None, CauseKind, tuple[tuple[str, CauseKind], ...], int]


async def loudest_alarm(shop: SimulatedShop) -> Answer:
    """The baseline: blame whichever service looks worst, as a tired person at 3 am might."""
    worst = max(await shop.states(), key=lambda s: s.error_rate * 10 + s.latency_ratio)
    if worst.error_rate < 0.04 and worst.latency_ratio < 1.5:
        return None, CauseKind.HEALTHY, (), 0
    recent = [c for c in await shop.changes() if c.service == worst.service]
    if recent:
        return worst.service, CauseKind.BAD_CONFIG if recent[-1].kind == "config" else CauseKind.BAD_RELEASE, (), 0
    return worst.service, CauseKind.CPU_OVERLOAD, (), 0


async def investigate(shop: Telemetry, reasoner: Reasoner | None = None) -> Diagnosis:
    rules = EvidenceReasoner()
    last = [step async for step in Investigator(reasoner or rules, rules).run(shop)][-1]
    if last.diagnosis is None:
        raise RuntimeError("investigation ended without a diagnosis")
    return last.diagnosis


async def score(seeds: int, hard: bool) -> dict[str, object]:
    async def ours(shop: SimulatedShop) -> Answer:
        d = await investigate(shop)
        others = (
            *((o.service, o.cause) for o in d.other_causes),
            *((a.service, a.cause) for a in d.alternatives),
        )
        return d.service, d.cause, others[:2], len(d.other_causes)

    results: dict[str, object] = {}
    methods: dict[str, Callable[[SimulatedShop], Awaitable[Answer]]] = {
        "baseline": loudest_alarm,
        "whydown": ours,
    }
    for name, method in methods.items():
        top_three = extra = right_service = right_both = unsure = false_alarms = healthy = faults = 0
        per: dict[str, int] = defaultdict(int)
        started = time.perf_counter()
        for sc in SCENARIOS:
            for seed in range(seeds):
                service, cause, others, more = await method(SimulatedShop(sc.id, seed, hard))
                if sc.cause == CauseKind.HEALTHY:
                    healthy += 1
                    false_alarms += cause not in (CauseKind.HEALTHY, CauseKind.UNKNOWN)
                    continue
                faults += 1
                right_service += service == sc.service
                right_both += _correct(sc, service, cause)
                top_three += any(_correct(sc, s, c) for s, c in ((service, cause), *others))
                extra += more > 0
                unsure += cause == CauseKind.UNKNOWN
                per[sc.id] += _correct(sc, service, cause)
        total = faults + healthy
        results[name] = {
            "faults": faults,
            "right_service": round(right_service / faults, 4),
            "right_service_and_cause": round(right_both / faults, 4),
            "right_in_top_three": round(top_three / faults, 4),
            "claimed_a_second_cause_that_was_not_there": round(extra / faults, 4),
            "said_not_sure": round(unsure / faults, 4),
            "healthy_runs": healthy,
            "false_alarms": round(false_alarms / healthy, 4),
            "ms_per_run": round((time.perf_counter() - started) * 1000 / total, 2),
            "per_fault": {k: round(v / seeds, 3) for k, v in sorted(per.items())},
        }
    return results


def _correct(sc: Scenario, service: str | None, cause: CauseKind) -> bool:
    return service == sc.service and cause == sc.cause


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=40, help="runs per fault")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--min-accuracy", type=float, help="exit with an error below this (used in CI)")
    args = parser.parse_args()
    report = {mode: asyncio.run(score(args.seeds, mode == "hard")) for mode in ("normal", "hard")}
    text = json.dumps(report, indent=2)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)  # noqa: T201
    ours = report["hard"]["whydown"]
    if args.min_accuracy and isinstance(ours, dict) and ours["right_service_and_cause"] < args.min_accuracy:
        raise SystemExit("accuracy is below the required level")


if __name__ == "__main__":
    main()
