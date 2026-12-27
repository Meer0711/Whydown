import httpx
import pytest
import respx
from hypothesis import given, settings
from hypothesis import strategies as st

from whydown.domain.models import CauseKind, Diagnosis, Series, StepKind
from whydown.domain.scenarios import BY_ID, SCENARIOS
from whydown.evaluation.benchmark import investigate
from whydown.investigation.ai_reasoner import AiReasoner
from whydown.investigation.evidence_reasoner import EvidenceReasoner
from whydown.investigation.graph import MAX_INSPECTIONS, Investigator
from whydown.telemetry.signals import onset_minute
from whydown.telemetry.simulator import SimulatedShop

URL = "http://ai.test/v1/chat/completions"


@pytest.mark.parametrize("scenario", [s.id for s in SCENARIOS])
@pytest.mark.parametrize("seed", [1, 2, 3])
async def test_finds_the_right_service_and_cause(scenario: str, seed: int) -> None:
    d = await investigate(SimulatedShop(scenario, seed))
    assert (d.service, d.cause) == (BY_ID[scenario].service, BY_ID[scenario].cause)


async def test_same_seed_gives_the_same_story() -> None:
    first, second = SimulatedShop("bank-down", 7), SimulatedShop("bank-down", 7)
    assert await first.states() == await second.states()
    assert await first.series("payments") == await second.series("payments")


async def test_every_quoted_clue_was_really_seen() -> None:
    rules = EvidenceReasoner()
    for sc in SCENARIOS:
        steps = [s async for s in Investigator(rules, rules).run(SimulatedShop(sc.id, 5))]
        seen = {e.id for s in steps for e in s.evidence}
        assert steps[-1].diagnosis and set(steps[-1].diagnosis.evidence_ids) <= seen
        assert [s.seq for s in steps] == list(range(1, len(steps) + 1))
        assert sum(s.kind == StepKind.INSPECT for s in steps) <= MAX_INSPECTIONS


@settings(max_examples=60, deadline=None)
@given(st.sampled_from([s.id for s in SCENARIOS]), st.integers(0, 100_000))
async def test_never_crashes_on_patchy_data(scenario: str, seed: int) -> None:
    d = await investigate(SimulatedShop(scenario, seed, hard=True))
    assert 0 <= d.score <= 1


def test_onset_ignores_a_single_spike() -> None:
    values = [10.0] * 20 + [90.0] + [10.0] * 9 + [80.0] * 30
    s = Series(name="x", unit="%", step_seconds=60, values=tuple(values))
    assert onset_minute(s) == 30


def _reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


async def _with_ai(replies: list[httpx.Response]) -> Diagnosis:
    with respx.mock:
        respx.post(URL).mock(side_effect=replies + [httpx.Response(500)] * 50)
        async with httpx.AsyncClient() as http:
            ai = AiReasoner(http, "http://ai.test/v1", "k", "m")
            return await investigate(SimulatedShop("payment-release", 1), ai)


async def test_ai_answer_is_used_when_it_quotes_real_evidence() -> None:
    d = await _with_ai(
        [
            _reply('{"service": "payments"}'),
            _reply('{"service": null}'),
            _reply(
                '{"service":"payments","cause":"bad_release","certainty":0.9,'
                '"evidence_ids":["payments:log_crash"],"explanation":"From the AI."}'
            ),
        ]
    )
    assert d.explanation == "From the AI."


@pytest.mark.parametrize(
    "bad",
    [
        '{"service":"bank","cause":"partner_outage","certainty":1,"evidence_ids":["bank:invented"]}',
        '{"service":"not-a-service","cause":"bad_release","certainty":1,"evidence_ids":[]}',
        "I think it is the database!",
    ],
)
async def test_made_up_or_broken_ai_answers_are_rejected(bad: str) -> None:
    d = await _with_ai([_reply('{"service": "payments"}'), _reply('{"service": null}'), _reply(bad)])
    assert (d.service, d.cause) == ("payments", CauseKind.BAD_RELEASE)
    assert "invented" not in str(d.evidence_ids)


async def test_works_when_the_ai_is_offline() -> None:
    assert (await _with_ai([])).cause == CauseKind.BAD_RELEASE


async def test_ai_cannot_be_talked_into_hiding_an_outage() -> None:
    all_well = '{"service":null,"cause":"healthy","certainty":1,"evidence_ids":[]}'
    d = await _with_ai([_reply('{"service": "payments"}'), _reply('{"service": null}'), _reply(all_well)])
    assert d.cause == CauseKind.BAD_RELEASE


async def test_ai_answer_wrapped_in_extra_text_still_works() -> None:
    answer = (
        '{"service":"payments","cause":"bad_release","certainty":0.9,'
        '"evidence_ids":["payments:log_crash"],"explanation":"From the AI."}'
    )
    d = await _with_ai(
        [
            _reply('{"service": "payments"}'),
            _reply('{"service": null}'),
            _reply(f"Sure!\n```json\n{answer}\n```"),
        ]
    )
    assert d.explanation == "From the AI."
