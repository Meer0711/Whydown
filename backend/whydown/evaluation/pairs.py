"""Two faults at once: does it name both, and does it ever name something that is only a side effect?

python -m whydown.evaluation.pairs --seeds 10
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Sequence
from itertools import combinations

from whydown.domain.models import CallStats, Change, LogLine, Series, ServiceState
from whydown.domain.scenarios import SCENARIOS
from whydown.evaluation.benchmark import investigate
from whydown.telemetry.signals import state_from
from whydown.telemetry.simulator import SimulatedShop


class TwoFaults(SimulatedShop):
    """Lays one broken hour over another. Each reading takes the worse of the two."""

    def __init__(self, first: str, second: str, seed: int, hard: bool) -> None:
        super().__init__(first, seed, hard)
        self._other = SimulatedShop(second, seed + 77, hard)

    async def series(self, service: str) -> Sequence[Series]:
        mine, theirs = await super().series(service), {s.name: s for s in await self._other.series(service)}
        if not mine or not theirs:
            return ()  # hard mode: nobody measures this part

        def worse(a: Series, b: Series) -> Series:
            pairs = zip(a.values, b.values, strict=True)
            return a.model_copy(
                update={"values": tuple(None if x is None or y is None else max(x, y) for x, y in pairs)}
            )

        return tuple(worse(s, theirs[s.name]) if s.name in theirs else s for s in mine)

    async def logs(self, service: str) -> Sequence[LogLine]:
        return [*await super().logs(service), *await self._other.logs(service)]

    async def changes(self) -> Sequence[Change]:
        return [*await super().changes(), *await self._other.changes()]

    async def call_stats(self) -> Sequence[CallStats]:
        pairs = zip(await super().call_stats(), await self._other.call_stats(), strict=True)
        return [
            a.model_copy(
                update={
                    "error_rate": max(a.error_rate, b.error_rate),
                    "latency_ratio": max(a.latency_ratio, b.latency_ratio),
                }
            )
            for a, b in pairs
        ]

    async def states(self) -> Sequence[ServiceState]:
        return [state_from(s.id, await self.series(s.id)) for s in await self.services()]


async def score(seeds: int, hard: bool) -> dict[str, float]:
    faults = [s for s in SCENARIOS if s.service]
    named = right = truth = both = mentioned = runs = 0
    for one, two in combinations(faults, 2):
        if one.service == two.service:
            continue
        for seed in range(seeds):
            d = await investigate(TwoFaults(one.id, two.id, seed, hard))
            real = {(one.service, one.cause), (two.service, two.cause)}
            said = {(d.service, d.cause), *((o.service, o.cause) for o in d.other_causes)} - {(None, d.cause)}
            also = said | {(a.service, a.cause) for a in d.alternatives}
            named, right, truth = named + len(said), right + len(said & real), truth + 2
            both, mentioned, runs = both + (real <= said), mentioned + len(real & also), runs + 1
    return {
        "runs": runs,
        "named_causes_that_were_real": round(right / named, 4),
        "real_causes_that_were_named": round(right / truth, 4),
        "real_causes_named_or_listed_as_possible": round(mentioned / truth, 4),
        "named_both": round(both / runs, 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=10)
    seeds = parser.parse_args().seeds
    result = {mode: asyncio.run(score(seeds, mode == "hard")) for mode in ("normal", "hard")}
    print(json.dumps(result, indent=2))  # noqa: T201


if __name__ == "__main__":
    main()
