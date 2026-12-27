"""The long charts, the assistant and the arrangement of the overview."""

import asyncio
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
from hypothesis import given
from hypothesis import strategies as st
from test_launch import OPEN, inbox, member  # noqa: F401  inbox is a fixture
from test_teamwork import PASSWORD, investigate, running

from whydown.analysis.trends import CUSTOMERS, HOUR, Hour, example_hours, from_readings, summarise
from whydown.api.insights import example_trends
from whydown.companies import sample_files
from whydown.insight import numbers
from whydown.telemetry.live import LiveConfig, hourly

NOW = 1_800_000_000.0
UNTIL = int(NOW // HOUR) * HOUR


def hours(back: int, count: int, asked: float = 100, bad: float = 0, part: str = CUSTOMERS) -> list[Hour]:
    return [Hour(UNTIL - (back - i) * HOUR, part, asked, bad, 50) for i in range(count)]


def test_a_month_adds_up() -> None:
    rows = [*hours(720, 700), *hours(20, 20, bad=50), *hours(1440, 720, bad=1)]
    t = summarise(rows, 30, NOW)
    assert (t["total"]["requests"], t["total"]["failed"], t["total"]["trouble_hours"]) == (72_000, 1000, 20)
    assert t["before"]["share"] == 0.01 and len(t["points"]) == 120
    assert t["points"][0]["failing"] == 0 and t["points"][-1]["failing"] == 50
    assert t["points"][-1]["at"] + 6 * HOUR == t["until"]


def test_a_gap_stays_a_gap() -> None:
    t = summarise(hours(24, 6), 1, NOW)
    assert [p["hours"] for p in t["points"]] == [1] * 6 + [0] * 18
    assert t["points"][10]["failing"] is None and t["points"][10]["per_minute"] is None
    assert t["total"]["measured_hours"] == 6
    assert t["before"] is None  # nothing to compare with, so nothing is claimed
    nothing = summarise([], 30, NOW)
    assert nothing["total"]["share"] is None and nothing["worst"] == []


def test_errors_that_nobody_measured_are_not_zero() -> None:
    t = summarise([Hour(UNTIL - HOUR, CUSTOMERS, 100, None, None)], 1, NOW)
    assert t["total"]["share"] is None and t["total"]["failed"] is None and t["total"]["requests"] == 100


@given(st.lists(st.tuples(st.integers(1, 24 * 200), st.floats(0, 1e6), st.floats(0, 1)), max_size=60))
def test_no_request_is_lost_or_counted_twice(raw: list[tuple[int, float, float]]) -> None:
    rows = [
        Hour(UNTIL - b * HOUR, CUSTOMERS, r, r * share, 10)
        for b, r, share in {b: (b, r, s) for b, r, s in raw}.values()
    ]
    for days in (1, 7, 30, 90):
        t = summarise(rows, days, NOW)
        inside = [h for h in rows if h.at >= UNTIL - days * 24 * HOUR]
        assert t["total"]["measured_hours"] == len(inside) == sum(p["hours"] for p in t["points"])
        assert (t["total"]["requests"] or 0) == pytest.approx(sum(h.requests or 0 for h in inside), abs=1)


def test_readings_become_hours_across_a_full_hour() -> None:
    start = UNTIL - 300  # five minutes before a full hour, for ten minutes
    series = {"web": {"requests": [2.0] * 10, "errors": [0.0] * 5 + [50.0] * 5, "latency": [100.0] * 10}}
    rows = {(h.at, h.service): h for h in from_readings(start, 60, series, ["web"])}
    first, second = rows[UNTIL - HOUR, "web"], rows[UNTIL, "web"]
    assert (first.requests, first.failed, first.minutes) == (600, 0, 5)
    assert (second.requests, second.failed, second.minutes) == (600, 300, 5)
    assert rows[UNTIL, CUSTOMERS].failed == 300


def test_the_example_is_marked_and_steady() -> None:
    one, two = example_trends(30, "", NOW), example_trends(30, "", NOW)
    assert one == two and one["example"] is True
    assert 0.95 < 1 - one["total"]["share"] < 1 and one["total"]["trouble_hours"] >= 5
    assert {i["headline"] for i in one["incidents"]} and all(i["incident"] is None for i in one["incidents"])
    assert any(p["hours"] == 0 for p in example_trends(90, "", NOW)["points"]) or len(example_hours(NOW)) > 0


async def test_uploads_build_a_history(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        c, other = browser(), browser()
        files, shifted = sample_files("fernhollow-leaky-release"), {}
        # The same outage, moved to two hours ago, because old uploads fall outside the last day.
        times = re.findall(r"2026-\d\d-\d\dT[\d:.]+Z", files["metrics.csv"])
        from datetime import UTC, datetime, timedelta

        newest = max(datetime.fromisoformat(t) for t in times)
        move = datetime.now(UTC) - timedelta(hours=2) - newest
        for name, text in files.items():
            shifted[name] = re.sub(
                r"2026-\d\d-\d\dT[\d:.]+Z", lambda m: (datetime.fromisoformat(m[0]) + move).isoformat(), text
            )
        for _ in range(2):  # sending the same file twice does not count anyone twice
            sent = await c.post("/api/companies/files", json={"files": shifted, "name": "Corner shop"})
        company = sent.json()["id"]
        t = (await c.get(f"/api/companies/{company}/trends?days=1")).json()
        impact = (await c.get(f"/api/companies/{company}/overview")).json()["impact"]
        assert t["total"]["requests"] == pytest.approx(impact["requests"], rel=0.02)
        assert t["total"]["failed"] == pytest.approx(impact["failed"], rel=0.02)
        assert t["worst"][0]["id"] in ("website", "gateway", "catalog") and t["example"] is False
        part = (await c.get(f"/api/companies/{company}/trends?days=1&part=stock")).json()
        assert part["total"]["failed"] == pytest.approx(535, rel=0.05)
        assert (await c.get(f"/api/companies/{company}/trends?days=5")).status_code == 422
        # Someone else with a company of the same name sees nothing of it.
        theirs = await other.post("/api/companies/files", json={"files": files, "name": "Corner shop"})
        seen = (await other.get(f"/api/companies/{theirs.json()['id']}/trends?days=1")).json()
        assert seen["total"]["requests"] in (None, pytest.approx(8401, rel=0.02))


# ---- Collecting from a live system ---------------------------------------------------------------


class Prometheus:
    """Answers hourly questions for two parts, from a month ago until now."""

    def __init__(self) -> None:
        self.asked: list[tuple[int, int]] = []
        self.broken = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        q = {k: v[0] for k, v in parse_qs(urlsplit(str(request.url)).query).items()}
        if self.broken:
            return httpx.Response(500)
        rows = []
        if "query_range" in request.url.path:
            start, end, step = float(q["start"]), float(q["end"]), int(q["step"])
            if step == 3600 and "duration" not in q["query"] and "STATUS_CODE_ERROR" not in q["query"]:
                self.asked.append((int(start), int(end)))
            times = [start + i * step for i in range(int((end - start) // step) + 1)]
            latency, both = "histogram_quantile" in q["query"], ") * (" in q["query"]
            errors = "STATUS_CODE_ERROR" in q["query"]
            for name, rate in (("web", 2.0), ("db", 4.0)):
                if errors and name == "db":
                    continue  # it never failed, so the usual queries return nothing for it
                value = 80.0 if latency else 0.2 if both else 10.0 if errors else rate
                rows.append({"metric": {"service_name": name}, "values": [[t, str(value)] for t in times]})
        return httpx.Response(200, json={"data": {"result": rows}})


@respx.mock
async def test_hours_from_prometheus() -> None:
    respx.get(url__startswith="http://prom.test").mock(side_effect=Prometheus())
    async with httpx.AsyncClient() as http:
        rows = await hourly(http, LiveConfig(prometheus_url="http://prom.test"), UNTIL - 3 * HOUR, UNTIL)
    web = [h for h in rows if h.service == "web"]
    assert sorted(h.at for h in web) == [UNTIL - 3 * HOUR, UNTIL - 2 * HOUR, UNTIL - HOUR]
    assert (web[0].requests, web[0].failed, web[0].latency) == (7200, 720, 80)
    db = next(h for h in rows if h.service == "db")
    assert (db.requests, db.failed) == (14_400, 0)


@respx.mock
async def test_a_connected_system_fills_the_past_month_and_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prometheus = Prometheus()
    respx.get(url__startswith="http://prom.test").mock(side_effect=prometheus)
    live = tmp_path / "live.json"
    live.write_text(json.dumps({"name": "Orchard", "prometheus_url": "http://prom.test"}))
    monkeypatch.setattr("whydown.collector.LOOK_SECONDS", 3600)  # the test decides when
    async with running(tmp_path, live_config=live) as browser:
        c = browser()
        collector = c._transport.app.state.collector  # type: ignore[attr-defined]
        for _ in range(100):
            t = (await c.get("/api/companies/live/trends?days=30")).json()
            if t["collecting"] and t["collecting"]["done"]:
                break
            await asyncio.sleep(0.05)
        assert t["total"]["measured_hours"] == 720 and t["live"] is True
        assert t["total"]["share"] == 0.1 and t["total"]["requests"] == 720 * 7200  # counted once, at the front
        assert [w["id"] for w in t["worst"]] == ["web"]

        # Nobody reads it twice in the same hour, however often it looks or however many workers there are.
        before = len(prometheus.asked)
        await asyncio.gather(collector.round(), collector.round())
        assert len(prometheus.asked) == before
        # An hour later it only asks for what is new.
        real = time.time
        monkeypatch.setattr(time, "time", lambda: real() + 7200)
        await asyncio.gather(collector.round(), collector.round())
        fresh = prometheus.asked[before:]
        assert len(fresh) == 1 and fresh[0][1] - fresh[0][0] <= 3 * HOUR

        prometheus.broken = True
        monkeypatch.setattr(time, "time", lambda: real() + 4 * 3600)
        await collector.round()
        told = await c._transport.app.state.history.collecting("")  # type: ignore[attr-defined]
        assert "could not read" in told["problem"]
        prometheus.broken = False
        monkeypatch.setattr(time, "time", lambda: real() + 5 * 3600)
        await collector.round()
        assert (await c._transport.app.state.history.collecting(""))["problem"] == ""  # type: ignore[attr-defined]


# ---- The assistant -------------------------------------------------------------------------------


async def ask(c: httpx.AsyncClient, question: str, **more: str | None) -> dict:
    reply = await c.post("/api/chat", json={"question": question, **more})
    assert reply.status_code == 200, reply.text
    return reply.json()


async def test_the_assistant_knows_the_company_and_says_what_it_does_not_know(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        c, other = browser(), browser()
        company, incident = await investigate(c, "fernhollow-leaky-release")
        start = (await c.get(f"/api/chat/start?company={company}")).json()
        assert start["ai"] is False and "How are things now?" in start["suggestions"]
        now = await ask(c, "How are things now?", company=company)
        assert "failing" in now["turn"]["text"] and "2,340" in now["turn"]["text"]
        why = await ask(c, "Why did it break?", company=company, chat=now["chat"])
        assert why["chat"] == now["chat"] and "update broke Stock room" in why["turn"]["text"]
        assert why["turn"]["clues"] and why["turn"]["links"][-1] == {
            "kind": "incident", "id": incident["id"], "name": "Open the investigation",
        }  # fmt: skip
        assert "no history" in (await ask(c, "How was the last month?", company=company))["turn"]["text"]
        assert "Quick memory" in (await ask(c, "Which parts send no data?", company=company))["turn"]["text"]
        assert "Checkout" in (await ask(c, "Tell me about Checkout", company=company))["turn"]["text"]
        unknown = (await ask(c, "Who won the football?", company=company))["turn"]
        assert "do not have an answer" in unknown["text"] and unknown["by"] == "none"
        turns = (await c.get(f"/api/chat/{now['chat']}")).json()
        assert [t["question"] for t in turns] == ["How are things now?", "Why did it break?"]
        assert (await other.get(f"/api/chat/{now['chat']}")).status_code == 404
        assert (await other.delete(f"/api/chat/{now['chat']}")).status_code == 404
        assert (await c.delete(f"/api/chat/{now['chat']}")).status_code == 204
        assert (await c.get(f"/api/chat/{now['chat']}")).status_code == 404


async def test_without_an_investigation_it_does_not_guess_a_cause(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        c = browser()
        company = (await c.post("/api/companies/samples/fernhollow-leaky-release")).json()["id"]
        turn = (await ask(c, "What is the cause?", company=company))["turn"]
        assert "Nobody has investigated" in turn["text"] and turn["links"][0]["id"] == "investigate"


def _model(*texts: tuple[str, list[str]]) -> respx.Route:
    replies = [
        httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"text": t, "evidence_ids": i})}}]})
        for t, i in texts
    ]
    return respx.post("http://ai.test/v1/chat/completions").mock(side_effect=replies)


@respx.mock
async def test_an_ai_model_is_checked_against_the_facts(tmp_path: Path, inbox: list) -> None:  # noqa: F811
    more = {"ai_model": "m", "ai_base_url": "http://ai.test/v1"}
    async with running(tmp_path, **OPEN, **more) as browser:
        c, guest = await member(browser, inbox), browser()
        route = _model()
        # Visitors never cause a call to the model, because each one costs money.
        example = (await guest.post("/api/companies/samples/fernhollow-leaky-release")).json()["id"]
        started = (await guest.post("/api/incidents", json={"company": example})).json()["id"]
        await guest.get(f"/api/incidents/{started}/steps")
        assert (await ask(guest, "Why?", company=example, incident=started))["turn"]["by"] == "rules"
        said = await guest.post(f"/api/incidents/{started}/ask", json={"question": "why?"})
        assert said.json()["by"] == "rules" and route.call_count == 0
        assert (await ask(guest, "How are things now?", company=example))["chat"] is None

        company = (await c.post("/api/companies/samples/fernhollow-leaky-release")).json()["id"]
        good = "Five parts are failing, and 2,340 customer requests failed, which is 27.9%."
        route = _model((good, []), ("About 9,999 requests failed.", []), ("It was the update.", ["made:up"]), ("", []))
        first = await ask(c, "How bad is it?", company=company)
        assert (first["turn"]["by"], first["turn"]["text"]) == ("ai", good)
        invented = await ask(c, "How are things now?", company=company, chat=first["chat"])
        assert invented["turn"]["by"] != "ai" and "9,999" not in invented["turn"]["text"]
        sent = json.loads(route.calls[1].request.content)["messages"][1]["content"]
        assert "How bad is it?" in sent  # it remembers the conversation
        assert (await ask(c, "Why?", company=company))["turn"]["by"] != "ai"
        assert (await ask(c, "How are things now?", company=company))["turn"]["by"] == "rules"


def test_ways_to_say_a_number() -> None:
    allowed = numbers('{"share": 0.0123, "failed": 12345.6}', spoken=True)
    for good in ("98.77%", "1.2%", "1.23%", "12,346 requests", "3 parts"):
        assert numbers(good) <= allowed, good
    assert not numbers("45% of them") <= allowed


# ---- Layout, and leaving -------------------------------------------------------------------------


async def test_layout_history_and_chats_belong_to_a_person_and_go_with_them(tmp_path: Path, inbox: list) -> None:  # noqa: F811
    async with running(tmp_path, **OPEN) as browser:
        one, two = await member(browser, inbox), await member(browser, inbox, "b@x.test")
        assert (await one.get("/api/account/layout")).json() == {"widgets": None}
        mine = [{"id": "map", "size": 3, "hidden": False}, {"id": "chart", "size": 1, "hidden": True}]
        assert (await one.put("/api/account/layout", json={"widgets": mine})).status_code == 200
        assert (await one.get("/api/account/layout")).json()["widgets"] == mine
        assert (await two.get("/api/account/layout")).json()["widgets"] is None
        bad = {"widgets": [{"id": "<script>", "size": 9}]}
        assert (await one.put("/api/account/layout", json=bad)).status_code == 422
        assert (await browser().get("/api/account/layout")).status_code == 401

        files = sample_files("fernhollow-leaky-release")
        sent = await one.post("/api/companies/files", json={"files": files, "name": "Shop"})
        chat = (await ask(one, "How are things now?", company=sent.json()["id"]))["chat"]
        assert (await two.get(f"/api/chat/{chat}")).status_code == 404
        import io
        import zipfile

        pack = zipfile.ZipFile(io.BytesIO((await one.get("/api/account/export")).content))
        assert "How are things now?" in pack.read("conversations.json").decode()
        assert pack.read("hours.csv").decode().startswith("system,hour_began,service")
        assert len(pack.read("hours.csv").decode().splitlines()) > 5
        await one.post("/api/account/delete", json={"password": PASSWORD})
        app = one._transport.app  # type: ignore[attr-defined]
        from sqlalchemy import text

        async with app.state.extras._session() as s:
            for table in ("hours", "chats", "layouts"):
                assert await s.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table  # noqa: S608
