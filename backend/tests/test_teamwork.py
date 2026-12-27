import json
import os
import re
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import respx
from redis.asyncio import Redis

from whydown.accounts import Accounts
from whydown.api.app import create_app
from whydown.infrastructure.store import Base, SqlIncidentStore
from whydown.settings import Settings

PASSWORD = "blue kettle 42"
Open = Callable[..., "httpx.AsyncClient"]


@asynccontextmanager
async def running(tmp_path: Path, **options: object) -> AsyncIterator[Open]:
    """One server, and as many separate browsers as a test needs."""
    postgres, redis = os.environ.get("TEST_POSTGRES_URL"), os.environ.get("TEST_REDIS_URL")
    if postgres:
        store = SqlIncidentStore.from_url(postgres)
        async with store._engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
        await store.close()
    if redis:
        async with Redis.from_url(redis) as r:
            await r.flushdb()
    settings = Settings(
        database_url=postgres or f"sqlite+aiosqlite:///{tmp_path}/t.db", redis_url=redis, run_worker=True, **options
    )
    app = create_app(settings)
    opened: list[httpx.AsyncClient] = []

    def browser() -> httpx.AsyncClient:
        opened.append(httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t"))
        return opened[-1]

    async with app.router.lifespan_context(app):
        yield browser
        for c in opened:
            await c.aclose()


async def join(c: httpx.AsyncClient, email: str, **more: str) -> httpx.Response:
    return await c.post("/api/account/join", json={"name": "Sam", "email": email, "password": PASSWORD, **more})


async def finish(c: httpx.AsyncClient, incident: str) -> dict:
    await c.get(f"/api/incidents/{incident}/steps")
    return (await c.get(f"/api/incidents/{incident}")).json()


async def investigate(c: httpx.AsyncClient, sample: str) -> tuple[str, dict]:
    company = (await c.post(f"/api/companies/samples/{sample}")).json()["id"]
    started = await c.post("/api/incidents", json={"company": company})
    assert started.status_code == 202, started.text
    return company, await finish(c, started.json()["id"])


async def test_workspaces_cannot_see_each_other(tmp_path: Path) -> None:
    async with running(tmp_path, accounts=True, setup_code="let me in") as browser:
        one, two, nobody = browser(), browser(), browser()
        assert (await join(one, "a@one.test", workspace="One", code="let me in")).status_code == 201
        assert (await join(two, "b@two.test", workspace="Two", code="let me in")).status_code == 201
        company, incident = await investigate(one, "clinics-roster-memory")

        # Walk every route that takes an id, so a new route cannot be forgotten here.
        app = one._transport.app  # type: ignore[attr-defined]
        paths = [
            (path, method.upper()) for path, item in app.openapi()["paths"].items() for method in item if "_id}" in path
        ]
        checked = 0
        bodies = {
            "ask": {"question": "why?"},
            "outcome": {"right": True},
            "updates": {"service": "appointments", "kind": "note", "text": "x"},
            "{part_id}": {"name": "x", "kind": "web"},
        }
        for path, method in paths:
            if "account" in path:
                continue
            url = path.replace("{company_id}", company).replace("{incident_id}", incident["id"])
            url = url.replace("{part_id}", "appointments").replace("{kind}", "md")
            body = next((b for end, b in bodies.items() if path.endswith(end)), None)
            assert (await two.request(method, url, json=body)).status_code == 404, (method, path)
            assert (await nobody.request(method, url, json=body)).status_code in (401, 404), (method, path)
            checked += 1
        assert checked >= 10
        started = await two.post("/api/incidents", json={"company": company})
        assert started.status_code == 404
        assert len((await one.get("/api/history")).json()["past"]) == 1
        assert (await two.get("/api/history")).json()["past"] == []
        assert (await one.get(f"/api/companies/{company}")).status_code == 200


async def test_data_from_before_sign_in_was_turned_on_stays_private(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        _, old = await investigate(browser(), "clinics-roster-memory")
    if "TEST_POSTGRES_URL" in os.environ:
        return
    async with running(tmp_path, accounts=True) as browser:
        c = browser()
        assert (await c.get(f"/api/incidents/{old['id']}")).status_code == 404
        await join(c, "a@x.test", workspace="W")
        assert (await c.get(f"/api/incidents/{old['id']}")).status_code == 404
        practice = (await browser().post("/api/incidents", json={"scenario": "bank-down"})).json()["id"]
        assert (await browser().get(f"/api/incidents/{practice}")).status_code == 200  # open to all


async def test_roles_and_invitations(tmp_path: Path) -> None:
    async with running(tmp_path, accounts=True) as browser:
        owner, viewer, stranger = browser(), browser(), browser()
        assert (await owner.get("/api/account")).json()["setup"] is True
        assert (await join(owner, "o@x.test", workspace="Shop")).json()["role"] == "owner"
        # Without a setup code only the first workspace can be made.
        assert (await join(stranger, "s@x.test", workspace="Mine")).status_code == 422

        link = (await owner.post("/api/account/invites", json={"role": "viewer"})).json()["link"]
        invite = link.split("#join-")[1]
        assert (await join(viewer, "v@x.test", invite=invite)).json()["role"] == "viewer"
        assert (await join(stranger, "s@x.test", invite=invite)).status_code == 422  # used only once

        company, incident = await investigate(owner, "clinics-roster-memory")
        assert (await viewer.get(f"/api/companies/{company}")).status_code == 200
        asked = await viewer.post(f"/api/incidents/{incident['id']}/ask", json={"question": "why?"})
        assert asked.status_code == 200
        assert (await viewer.post(f"/api/incidents/{incident['id']}/approve")).status_code == 403
        assert (await viewer.post("/api/incidents", json={"company": company})).status_code == 403
        assert (await viewer.delete(f"/api/companies/{company}")).status_code == 403
        assert (await viewer.post("/api/account/invites", json={"role": "owner"})).status_code == 403
        assert (await viewer.get("/api/account/activity")).status_code == 403

        people = {p["email"]: p["id"] for p in (await owner.get("/api/account/people")).json()}
        last = await owner.patch(f"/api/account/people/{people['o@x.test']}", json={"role": "viewer"})
        assert last.status_code == 422  # a workspace always keeps an owner
        await owner.patch(f"/api/account/people/{people['v@x.test']}", json={"role": "editor"})
        assert (await viewer.post(f"/api/incidents/{incident['id']}/approve")).status_code == 200
        await owner.delete(f"/api/account/people/{people['v@x.test']}")
        assert (await viewer.get(f"/api/companies/{company}")).status_code == 401  # signed out at once
        what = [n["what"] for n in (await owner.get("/api/account/activity")).json()]
        assert any("approved a fix" in w for w in what) and any("removed" in w for w in what)


async def test_passwords_and_sessions(tmp_path: Path) -> None:
    async with running(tmp_path, accounts=True) as browser:
        c, other = browser(), browser()
        weak = {"name": "Sam", "email": "a@x.test", "workspace": "W", "password": "short"}
        assert (await c.post("/api/account/join", json=weak)).status_code == 422
        joined = await join(c, "A@x.test", workspace="W")
        assert "HttpOnly" in joined.headers["set-cookie"] and "SameSite=lax" in joined.headers["set-cookie"]
        login = {"email": "a@X.test", "password": PASSWORD}
        assert (await other.post("/api/account/login", json=login)).status_code == 200
        wrong = [
            await browser().post("/api/account/login", json={**login, "password": "no no no no"}) for _ in range(2)
        ]
        unknown = await browser().post("/api/account/login", json={"email": "z@x.test", "password": "no no no no"})
        assert {r.text for r in wrong} == {unknown.text}  # does not reveal who has an account
        changed = await c.post("/api/account/password", json={"old": PASSWORD, "new": "green kettle 43"})
        assert changed.status_code == 200
        assert (await other.get("/api/account")).json()["signed_in"] is False  # other devices are signed out
        assert (await c.get("/api/account")).json()["signed_in"] is True
        await c.post("/api/account/logout")
        assert (await c.get("/api/account")).json()["signed_in"] is False

        if "TEST_POSTGRES_URL" in os.environ:
            return
        saved = (tmp_path / "t.db").read_bytes()  # noqa: ASYNC240
        assert PASSWORD.encode() not in saved


async def test_guessing_passwords_is_slowed_down(tmp_path: Path) -> None:
    async with running(tmp_path, accounts=True) as browser:
        c = browser()
        tries = [
            await c.post("/api/account/login", json={"email": "a@x.test", "password": "x" * 12}) for _ in range(12)
        ]
        assert tries[0].status_code == 422 and tries[-1].status_code == 429


async def test_other_websites_cannot_act_for_a_visitor(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        c, body = browser(), {"scenario": "bank-down"}
        evil = await c.post("/api/incidents", json=body, headers={"Origin": "https://evil.test"})
        assert evil.status_code == 403
        assert (await c.post("/api/incidents", json=body, headers={"Origin": "http://t"})).status_code == 202


async def test_without_accounts_each_browser_has_its_own_history(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        me, you = browser(), browser()
        _, incident = await investigate(me, "clinics-roster-memory")
        assert [m["incident"] for m in (await me.get("/api/history")).json()["past"]] == [incident["id"]]
        assert (await you.get("/api/history")).json()["past"] == []
        assert (await you.get(f"/api/incidents/{incident['id']}")).status_code == 200  # a shared link still works
        assert (await me.get("/api/account")).json() == {"accounts": False, "signed_in": False}
        assert (await me.post("/api/account/login", json={"email": "a", "password": "b"})).status_code == 404


async def test_it_remembers_what_people_learned(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        c = browser()
        _, first = await investigate(c, "clinics-roster-memory")
        said = {"right": True, "fixed": True, "note": "Restarted it <b>twice</b>"}
        assert (await c.post(f"/api/incidents/{first['id']}/outcome", json=said)).json()["right"] is True
        _, second = await investigate(c, "clinics-roster-memory")
        around = (await c.get(f"/api/incidents/{second['id']}/insight")).json()
        assert [m["incident"] for m in around["similar"]] == [first["id"]]
        assert around["outcome"] is None
        asked = await c.post(f"/api/incidents/{second['id']}/ask", json={"question": "Has this happened before?"})
        assert "Restarted it" in asked.json()["text"]
        history = (await c.get("/api/history")).json()
        assert (history["judged"], history["right"]) == (1, 1)


async def test_deleted_data_is_gone(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        c = browser()
        company, _ = await investigate(c, "clinics-roster-memory")
        assert (await c.delete(f"/api/companies/{company}")).status_code == 204
        assert (await c.get(f"/api/companies/{company}")).status_code == 404


@pytest.mark.parametrize(
    ("address", "shape"), [("https://hooks.slack.com/services/x", "text"), ("https://teams.test/hook", "attachments")]
)
async def test_the_team_gets_a_message_after_an_alarm(tmp_path: Path, address: str, shape: str) -> None:
    live = tmp_path / "live.json"
    live.write_text(json.dumps({"name": "Live", "prometheus_url": "http://prom.test"}))
    async with running(tmp_path, live_config=live, push_token="k", notify_url=address) as browser:
        with respx.mock(assert_all_called=False) as web:
            now = int(time.time())
            series = {"metric": {"service_name": "web"}, "values": [[now - i * 60, "1"] for i in range(59, -1, -1)]}

            def numbers(request: httpx.Request) -> httpx.Response:
                found = [series] if request.url.path.endswith("query_range") else []
                return httpx.Response(200, json={"data": {"result": found}})

            web.get(url__startswith="http://prom.test").mock(side_effect=numbers)
            hook = web.post(address).mock(side_effect=[httpx.Response(500), httpx.Response(200)])
            c = browser()
            sent = await c.post("/api/live/alert", headers={"Authorization": "Bearer k"})
            assert sent.status_code == 202, sent.text
            await finish(c, sent.json()["incident"])
            assert hook.call_count == 2  # the first try failed, so it tried again
            assert shape in json.loads(hook.calls.last.request.content)
            assert sent.json()["incident"] in hook.calls.last.request.content.decode()


@pytest.mark.skipif("TEST_POSTGRES_URL" in os.environ, reason="uses a SQLite file")
async def test_an_older_database_is_upgraded(tmp_path: Path) -> None:
    with sqlite3.connect(tmp_path / "t.db") as old:
        old.execute(
            "CREATE TABLE companies (id VARCHAR(32) PRIMARY KEY, name VARCHAR(80), version INTEGER, created_at FLOAT, body TEXT)"
        )
    async with running(tmp_path) as browser:
        await investigate(browser(), "clinics-roster-memory")


async def test_reports_escape_text_from_outside(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        c = browser()
        company = (await c.post("/api/companies/samples/clinics-roster-memory")).json()["id"]
        bad = {"name": "<script>alert(1)</script>", "kind": "web"}
        assert (await c.patch(f"/api/companies/{company}/parts/doctor-rosters", json=bad)).status_code == 200
        note = {"service": "appointments", "kind": "note", "text": '=HYPERLINK("http://evil.test")'}
        assert (await c.post(f"/api/companies/{company}/updates", json=note)).status_code == 201
        incident = (await c.post("/api/incidents", json={"company": company})).json()["id"]
        await finish(c, incident)
        page = await c.get(f"/api/incidents/{incident}/report.html")
        assert "<script" not in page.text and "&lt;script&gt;" in page.text
        assert "Suggested fix" in page.text and "How to prevent it" in page.text
        assert "<script>" not in (await c.get(f"/api/incidents/{incident}/report.md")).text.replace("\\<", "")
        table = (await c.get(f"/api/incidents/{incident}/report.csv")).text
        assert not re.search(r'(^|,)"?=', table, re.M)


def test_password_hashes_are_salted() -> None:
    import asyncio
    from typing import Any, cast

    accounts = Accounts(cast(Any, None), "")

    async def twice() -> set[str]:
        return {await accounts._hash(PASSWORD), await accounts._hash(PASSWORD)}

    assert len(asyncio.run(twice())) == 2
