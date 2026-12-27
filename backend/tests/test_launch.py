"""What must hold before strangers may use it: accounts by email, private live connections, and leaving."""

import asyncio
import io
import json
import os
import re
import sqlite3
import ssl
import time
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import trustme
from test_teamwork import PASSWORD, finish, investigate, join, running

from whydown.api.app import create_app
from whydown.connections import LiveRequest
from whydown.infrastructure import mail
from whydown.infrastructure.outside import public_client
from whydown.infrastructure.store import SqlIncidentStore
from whydown.settings import Settings
from whydown.vault import CannotOpen, Vault

OPEN = {
    "accounts": True, "signup": "open", "smtp_host": "mail.test", "mail_from": "Whydown <hi@w.test>",
    "public_url": "http://t", "secret_key": "k" * 40, "contact_email": "host@w.test", "operator": "Test",
}  # fmt: skip


@pytest.fixture
def inbox(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    letters: list[tuple[str, str, str]] = []

    async def send(self: object, to: str, subject: str, text: str) -> bool:
        letters.append((to, subject, text))
        return True

    monkeypatch.setattr(mail.Mailer, "send", send)
    return letters


async def link(inbox: list[tuple[str, str, str]], purpose: str) -> str:
    await asyncio.sleep(0.05)
    return re.search(rf"#{purpose}-([\w-]+)", inbox[-1][2])[1]  # type: ignore[index]


async def member(browser: object, inbox: list, email: str = "a@x.test") -> httpx.AsyncClient:
    c = browser()  # type: ignore[operator]
    await join(c, email, workspace=email)
    assert (await c.post("/api/account/confirm", json={"token": await link(inbox, "confirm")})).status_code == 200
    return c


async def test_signing_up_needs_the_email(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN) as browser:
        c, thief = browser(), browser()
        about = (await c.get("/api/account")).json()
        assert about["open"] and about["mail"]
        sent = await join(c, "New@x.test", workspace="Mine")
        assert sent.status_code == 202 and sent.json()["check_email"] and not c.cookies.get("whydown_session")
        login = {"email": "new@x.test", "password": PASSWORD}
        assert (await c.post("/api/account/login", json=login)).status_code == 202  # sends a fresh link
        assert (await thief.post("/api/account/confirm", json={"token": "x" * 43})).status_code == 422
        token = await link(inbox, "confirm")
        assert (await c.post("/api/account/confirm", json={"token": token})).json()["signed_in"]
        assert (await thief.post("/api/account/confirm", json={"token": token})).status_code == 422  # once only
        assert (await thief.post("/api/account/login", json=login)).status_code == 200


async def test_nobody_can_find_out_who_has_an_account(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN) as browser:
        await member(browser, inbox)
        c = browser()
        known, unknown = await join(c, "a@x.test", workspace="W"), await join(c, "b@x.test", workspace="W")
        assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
        await asyncio.sleep(0.05)
        assert any(to == "a@x.test" and "already have" in subject for to, subject, _ in inbox)
        one = await c.post("/api/account/forgot", json={"email": "a@x.test"})
        two = await c.post("/api/account/forgot", json={"email": "nobody@x.test"})
        assert (one.status_code, one.json()) == (two.status_code, two.json())
        await asyncio.sleep(0.05)
        assert not any(to == "nobody@x.test" for to, _, _ in inbox)


async def test_a_forgotten_password(tmp_path: Path, inbox: list, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("whydown.accounts.QUIET_SECONDS", 0)
    async with running(tmp_path, **OPEN) as browser:
        c, other = await member(browser, inbox), browser()
        await other.post("/api/account/forgot", json={"email": "A@x.test"})
        first = await link(inbox, "reset")
        await other.post("/api/account/forgot", json={"email": "a@x.test"})
        token = await link(inbox, "reset")
        assert token != first
        old = await other.post("/api/account/reset", json={"token": first, "password": "green kettle 43"})
        assert old.status_code == 422  # a newer link replaces the older one
        short = await other.post("/api/account/reset", json={"token": token, "password": "short"})
        assert short.status_code == 422  # and does not use up the link
        good = await other.post("/api/account/reset", json={"token": token, "password": "green kettle 43"})
        assert good.json()["signed_in"]
        assert (await other.post("/api/account/reset", json={"token": token, "password": "x" * 12})).status_code == 422
        assert (await c.get("/api/account")).json()["signed_in"] is False  # every other device was signed out
        login = {"email": "a@x.test", "password": PASSWORD}
        assert (await browser().post("/api/account/login", json=login)).status_code == 422


async def test_an_inbox_cannot_be_flooded(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN) as browser:
        c = await member(browser, inbox)
        before = len(inbox)
        for _ in range(4):
            await c.post("/api/account/forgot", json={"email": "a@x.test"})
            await join(browser(), "a@x.test", workspace="W")
        await asyncio.sleep(0.05)
        assert len(inbox) - before == 2  # one of each kind


async def test_old_links_stop_working(tmp_path: Path, inbox: list, monkeypatch: pytest.MonkeyPatch) -> None:
    async with running(tmp_path, **OPEN) as browser:
        c = await member(browser, inbox)
        await c.post("/api/account/forgot", json={"email": "a@x.test"})
        token, now = await link(inbox, "reset"), time.time()
        monkeypatch.setattr(time, "time", lambda: now + 3700)
        late = await browser().post("/api/account/reset", json={"token": token, "password": "green kettle 43"})
        assert late.status_code == 422


async def test_devices_and_an_invited_company(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **{**OPEN, "signup": "invited"}) as browser:
        app = browser()._transport.app
        start = (await app.state.accounts.invite_company()).split("#start-")[1]
        refused = await join(browser(), "s@x.test", workspace="S", code="guess")
        assert refused.status_code == 422
        a, b = browser(), browser()
        assert (await join(a, "o@x.test", invite=start, workspace="Orchard")).status_code == 202
        me = (await a.post("/api/account/confirm", json={"token": await link(inbox, "confirm")})).json()
        assert (me["workspace"], me["role"]) == ("Orchard", "owner")
        login = {"email": "o@x.test", "password": PASSWORD}
        await b.post("/api/account/login", json=login, headers={"User-Agent": "Mozilla Macintosh; Mac OS X Firefox/1"})
        devices = (await a.get("/api/account/devices")).json()
        assert len(devices) == 2 and devices[0]["device"] == "Firefox on Mac" and devices[1]["here"]
        assert (await a.post("/api/account/devices/end")).json()["signed_in"]
        assert (await b.get("/api/account")).json()["signed_in"] is False
        assert (await a.get("/api/account")).json()["signed_in"] is True


async def test_visitors_try_examples_but_cannot_leave_traces(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN) as browser:
        guest, other = browser(), browser()
        opened = (await guest.post("/api/companies/samples/fernhollow-leaky-release")).json()
        assert opened["example"] is True
        company = opened["id"]
        assert (await other.post("/api/companies/samples/fernhollow-leaky-release")).json()["id"] == company
        assert (await guest.get(f"/api/companies/{company}/overview")).status_code == 200
        done = await finish(guest, (await guest.post("/api/incidents", json={"company": company})).json()["id"])
        assert done["diagnosis"]["service"] == "stock"
        one = f"/api/incidents/{done['id']}"
        assert (await guest.post(f"{one}/approve")).status_code == 200
        assert (await guest.post(f"{one}/ask", json={"question": "why?"})).status_code == 200
        said = {"right": False, "actual": "rude words", "note": "rude words"}
        assert (await guest.post(f"{one}/outcome", json=said)).status_code == 409
        assert (await guest.post(f"{one}/follow", json={"state": "done", "owner": "x"})).status_code == 409
        part = {"name": "Rude", "kind": "stock"}
        for c in (guest, await member(browser, inbox)):
            assert (await c.patch(f"/api/companies/{company}/parts/stock", json=part)).status_code in (401, 404)
            assert (await c.delete(f"/api/companies/{company}")).status_code in (401, 404)
        assert (await guest.post("/api/companies/files", json={"files": {"metrics.csv": "x"}})).status_code == 401
        assert (await guest.get("/api/history")).json()["past"] == []
        assert (await guest.get("/api/companies/live/overview")).status_code == 401
        practice = (await guest.post("/api/incidents", json={"scenario": "bank-down"})).json()["id"]
        await finish(guest, practice)
        assert (await guest.post(f"/api/incidents/{practice}/outcome", json=said)).status_code == 409


# ---- Live connections ----------------------------------------------------------------------------


@asynccontextmanager
async def monitoring(seen: list[str]) -> AsyncIterator[tuple[int, ssl.SSLContext]]:
    """A tiny Prometheus with a real certificate, so the whole path is tested, not a stand-in."""
    authority = trustme.CA()
    server_side, client_side = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH), ssl.create_default_context()
    authority.issue_cert("prom.example").configure_cert(server_side)
    authority.configure_trust(client_side)

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        seen.append(head)
        rows: list = []
        if "query_range" in head and "calls_total" in head and "STATUS_CODE_ERROR" not in head:
            start = float(re.search(r"start=([\d.]+)", head)[1])  # type: ignore[index]
            rows = [
                {"metric": {"service_name": s}, "values": [[start + 30 * i, "5"] for i in range(120)]}
                for s in ("web", "db")
            ]
        body = json.dumps({"data": {"result": rows}}).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0, ssl=server_side)
    async with server:
        yield server.sockets[0].getsockname()[1], client_side


async def test_each_company_has_its_own_live_connection(
    tmp_path: Path, inbox: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    async def here(host: str, port: int) -> list[str]:
        assert host == "prom.example"
        return ["127.0.0.1"]

    async with monitoring(seen) as (port, trust):
        monkeypatch.setattr("whydown.infrastructure.outside.is_public", lambda ip: ip == "127.0.0.1")
        monkeypatch.setattr("whydown.api.app.public_client", lambda: public_client(here, trust))
        async with running(tmp_path, **OPEN) as browser:
            one, two = await member(browser, inbox), await member(browser, inbox, "b@x.test")
            wanted = {"name": "Orchard", "prometheus_url": f"https://prom.example:{port}", "token": "top secret"}
            found = await one.post("/api/live/test", json=wanted)
            assert found.json()["parts"] == 2, found.text
            assert "authorization: bearer top secret" in seen[0].lower()
            saved = (await one.put("/api/live", json=wanted)).json()
            key = saved["key"]
            assert key.startswith("wd_") and "top secret" not in json.dumps(saved)
            assert "top secret" not in (await one.get("/api/live")).text
            assert (await one.get("/api/options")).json()["live"] == "Orchard"
            assert (await two.get("/api/options")).json()["live"] is None
            assert (await two.get("/api/companies/live")).status_code == 409

            # The live view reads again only when it is old, however many people look.
            before = len(seen)
            views = await asyncio.gather(*(one.get("/api/companies/live/overview") for _ in range(5)))
            assert {v.status_code for v in views} == {200} and len(seen) - before < 15
            assert (await one.get("/api/companies/live")).json()["live"] is True
            changed = await one.patch("/api/companies/live/parts/web", json={"name": "x", "kind": "website"})
            assert changed.status_code == 422
            started = await one.post("/api/incidents", json={"company": "live"})
            assert started.status_code == 202 and started.json()["company"] != "live"

            # Programs use the key, and reach only that company.
            program = browser()
            sign = {"Authorization": f"Bearer {key}"}
            release = {"service": "web", "summary": "web 2"}
            assert (await program.post("/api/live/changes", json=release)).status_code == 401
            assert (await program.post("/api/live/changes", json=release, headers=sign)).status_code == 201
            alarm = await program.post("/api/live/alert", json={}, headers=sign)
            incident = alarm.json()["incident"]
            assert (await finish(one, incident))["alarm"] is True
            assert (await two.get(f"/api/incidents/{incident}")).status_code == 404
            assert any(m["alarm"] for m in (await one.get("/api/history")).json()["past"])
            fresh = (await one.post("/api/live/key")).json()["key"]
            assert (await program.post("/api/live/alert", json={}, headers=sign)).status_code == 401
            sign = {"Authorization": f"Bearer {fresh}"}
            assert (await program.post("/api/live/alert", json={}, headers=sign)).status_code == 202

            # A saved key is never sent to a new address.
            moved = {**wanted, "prometheus_url": "https://evil.example", "token": None}
            refused = await one.put("/api/live", json=moved)
            assert refused.status_code == 422 and "enter the access key again" in refused.text
            assert (await one.delete("/api/live")).json()["connected"] is False
            assert (await one.get("/api/companies/live")).status_code == 409
        if "TEST_POSTGRES_URL" not in os.environ:
            assert b"top secret" not in (tmp_path / "t.db").read_bytes()


@pytest.mark.parametrize("address", ["http://prom.example", "https://u:p@prom.example", "ftp://x", "https://", "x"])
async def test_only_encrypted_addresses(tmp_path: Path, inbox: list, address: str) -> None:
    async with running(tmp_path, **OPEN) as browser:
        c = await member(browser, inbox)
        assert (await c.put("/api/live", json={"prometheus_url": address})).status_code == 422


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "::ffff:10.0.0.1", "100.64.0.1"])
async def test_live_connections_cannot_reach_a_private_network(ip: str) -> None:
    async def look_up(_: str, __: int) -> list[str]:
        return ["8.8.8.8", ip]  # one good address does not excuse a bad one

    async with public_client(look_up) as http:
        with pytest.raises(httpx.ConnectError):
            await http.get("https://innocent.example/")


async def test_only_real_channels_get_messages(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN) as browser:
        c = await member(browser, inbox)
        base = {"prometheus_url": "https://prom.example"}
        for bad in (
            "https://evil.example/hooks.slack.com",
            "http://hooks.slack.com/x",
            "https://slack.com.evil.example",
        ):
            assert (await c.put("/api/live", json={**base, "notify_url": bad})).status_code == 422, bad
        for good in ("https://hooks.slack.com/services/x", "https://prod.westus.logic.azure.com/w?sig=abc"):
            assert (await c.put("/api/live", json={**base, "notify_url": good})).status_code == 200, good
        assert "sig=abc" not in (await c.get("/api/live")).text


def test_the_vault() -> None:
    locked = Vault("a").lock("secret")
    assert "secret" not in locked and Vault("a").open(locked) == "secret"
    with pytest.raises(CannotOpen):
        Vault("b").open(locked)


async def test_without_a_secret_key_live_is_off(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **{**OPEN, "secret_key": ""}) as browser:
        c = await member(browser, inbox)
        assert (await c.get("/api/live")).json() == {"possible": False, "connected": False}
        assert (await c.put("/api/live", json={"prometheus_url": "https://prom.example"})).status_code == 422


# ---- Leaving, feedback, limits -------------------------------------------------------------------


async def test_taking_data_along_and_erasing_it(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN) as browser:
        one, two = await member(browser, inbox), await member(browser, inbox, "b@x.test")
        company, incident = await investigate(one, "clinics-roster-memory")
        other, theirs = await investigate(two, "clinics-roster-memory")
        pack = zipfile.ZipFile(io.BytesIO((await one.get("/api/account/export")).content))
        names = set(pack.namelist())
        assert {f"data/{company}.json", f"investigations/{incident['id']}.json", "history.json", "people.txt"} <= names
        assert not any(other in n or theirs["id"] in n for n in names)
        assert "a@x.test" in pack.read("people.txt").decode()
        assert [c["id"] for c in (await one.get("/api/companies")).json()] == [company]

        assert (await one.post("/api/account/delete", json={"password": "wrong"})).status_code == 422
        assert (await one.post("/api/account/delete", json={"password": PASSWORD})).status_code == 200
        assert (await one.get("/api/account")).json()["signed_in"] is False
        login = {"email": "a@x.test", "password": PASSWORD}
        assert (await browser().post("/api/account/login", json=login)).status_code == 422
        assert (await two.get(f"/api/companies/{other}")).status_code == 200
        assert (await two.get(f"/api/incidents/{theirs['id']}")).status_code == 200
        if "TEST_POSTGRES_URL" not in os.environ:
            left = "\n".join(sqlite3.connect(tmp_path / "t.db").iterdump())
            assert "a@x.test" not in left and company not in left and incident["id"] not in left


async def test_feedback_reaches_the_host_only(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN) as browser:
        host, two, guest = await member(browser, inbox), await member(browser, inbox, "b@x.test"), browser()
        assert (await guest.post("/api/feedback", json={})).status_code == 422
        said = {"stars": 4, "text": "Nice <b>map</b>", "email": "g@x.test\nBcc: x@y.test", "page": "overview"}
        assert (await guest.post("/api/feedback", json=said)).status_code == 201
        assert (await host.get("/api/feedback")).json()[0]["stars"] == 4
        assert (await two.get("/api/feedback")).status_code == 404
        assert (await guest.get("/api/feedback")).status_code == 401
        await asyncio.sleep(0.05)
        assert inbox[-1][0] == "host@w.test" and "Nice" in inbox[-1][2]


async def test_a_workspace_cannot_fill_the_disk(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN, most_datasets=2) as browser:
        c = await member(browser, inbox)
        first = (await c.post("/api/companies/samples/outfitters-quiet-day")).json()["id"]
        await c.post("/api/companies/samples/outfitters-quiet-day")
        full = await c.post("/api/companies/samples/outfitters-quiet-day")
        assert full.status_code == 422 and "already holds 2" in full.text
        await c.delete(f"/api/companies/{first}")
        assert (await c.post("/api/companies/samples/outfitters-quiet-day")).status_code == 201


async def test_a_team_follows_an_incident(tmp_path: Path, inbox: list) -> None:
    async with running(tmp_path, **OPEN) as browser:
        c = await member(browser, inbox)
        _, incident = await investigate(c, "clinics-roster-memory")
        url = f"/api/incidents/{incident['id']}/follow"
        assert (await c.post(url, json={"state": "working", "owner": "Meg"})).json()["owner"] == "Meg"
        done = (await c.post(url, json={"state": "done"})).json()  # without a name, the name stays
        assert (done["state"], done["owner"]) == ("done", "Meg")
        await c.post(url, json={"state": "working"})
        assert (await c.post(url, json={"state": "nonsense"})).status_code == 422
        assert (await c.get("/api/history")).json()["past"][0]["state"] == "working"


async def test_status_tells_an_outside_watcher(tmp_path: Path) -> None:
    async with running(tmp_path) as browser:
        c = browser()
        await asyncio.sleep(0.1)
        assert (await c.get("/status")).json() == {"status": "working"}


# ---- Email and upgrades --------------------------------------------------------------------------


async def test_an_email_really_goes_out() -> None:
    """Against a small mail server that speaks the real protocol."""
    got: list[str] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"220 hi\r\n")
        body = False
        while line := (await reader.readline()).decode():
            got.append(line)
            if body:
                if line == ".\r\n":
                    body = False
                    writer.write(b"250 ok\r\n")
                continue
            word = line[:4].upper()
            if word == "DATA":
                body = True
            writer.write({"DATA": b"354 go\r\n", "QUIT": b"221 bye\r\n"}.get(word, b"250 ok\r\n"))
            await writer.drain()
            if word == "QUIT":
                break
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        original = mail.Mailer._deliver

        def plain(self: mail.Mailer, letter: object) -> None:  # the test server has no encryption
            import smtplib

            with smtplib.SMTP("127.0.0.1", port, timeout=5) as s:
                self._hand_over(s, letter)  # type: ignore[arg-type]

        mail.Mailer._deliver = plain  # type: ignore[method-assign]
        try:
            sent = await mail.Mailer("127.0.0.1", port, "", "", "Whydown <hi@w.test>").send(
                "a@x.test", "Hello\r\nBcc: everyone@x.test", "Open http://t/#reset-abc\n"
            )
        finally:
            mail.Mailer._deliver = original  # type: ignore[method-assign]
    text = "".join(got)
    assert sent and "#reset-abc" in text and "rcpt to:<a@x.test>" in text.lower()
    assert "\r\nBcc:" not in text


async def test_a_database_from_an_earlier_version_is_brought_up_to_date(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE investigations (id VARCHAR(32) PRIMARY KEY, idempotency_key VARCHAR(80) UNIQUE,
          updated_at FLOAT NOT NULL, status VARCHAR(16) NOT NULL, created_at FLOAT NOT NULL, body TEXT NOT NULL);
        CREATE TABLE companies (id VARCHAR(32) PRIMARY KEY, name VARCHAR(80) NOT NULL, version INTEGER NOT NULL,
          created_at FLOAT NOT NULL, body TEXT NOT NULL);
        CREATE TABLE changes (id VARCHAR(32) PRIMARY KEY, at FLOAT NOT NULL, service VARCHAR(60) NOT NULL,
          kind VARCHAR(20) NOT NULL, summary TEXT NOT NULL);
        CREATE TABLE workspaces (id VARCHAR(64) PRIMARY KEY, name VARCHAR(80) NOT NULL, created_at FLOAT NOT NULL);
        CREATE TABLE users (id VARCHAR(32) PRIMARY KEY, workspace VARCHAR(64) NOT NULL, name VARCHAR(60) NOT NULL,
          email VARCHAR(200) NOT NULL UNIQUE, password VARCHAR(200) NOT NULL, role INTEGER NOT NULL);
        CREATE TABLE sessions (key VARCHAR(64) PRIMARY KEY, user VARCHAR(32) NOT NULL, until FLOAT NOT NULL);
        INSERT INTO workspaces VALUES ('w1', 'Old', 1);
    """)
    body = json.dumps({"id": "a" * 32, "scenario": "x", "seed": 0, "workspace": "w1", "created_at": 1, "updated_at": 1})
    old.execute("INSERT INTO investigations VALUES (?, NULL, 1, 'diagnosed', ?, ?)", ("a" * 32, time.time(), body))
    old.execute("INSERT INTO users VALUES ('u1', 'w1', 'Meg', 'm@x.test', 'aa:bb', 3)")
    old.commit()
    old.close()
    for _ in range(2):  # starting again changes nothing
        store = SqlIncidentStore.from_url(f"sqlite+aiosqlite:///{path}")
        await store.create_tables()
        await store.close()
    new = sqlite3.connect(path)
    assert new.execute("SELECT workspace FROM investigations").fetchone() == ("w1",)
    assert new.execute("SELECT confirmed FROM users").fetchone() == (1,)
    assert new.execute("SELECT count(*) FROM upgrades").fetchone() == (3,)
    new.execute("INSERT INTO upgrades VALUES (99, 1)")
    new.commit()
    new.close()
    app = create_app(Settings(database_url=f"sqlite+aiosqlite:///{path}"))
    with pytest.raises(RuntimeError, match="newer Whydown"):  # an older program must not damage newer data
        async with app.router.lifespan_context(app):
            pass


def test_requests_have_sensible_limits() -> None:
    with pytest.raises(ValueError):
        LiveRequest(prometheus_url="https://x.example", service_label='a"} or vector(1) #')


async def test_visitors_cannot_read_the_server_numbers(tmp_path: Path) -> None:
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/m.db")
    settings.mode = "production"
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.get("/metrics")).status_code == 200
            assert (await c.get("/metrics", headers={"X-Forwarded-For": "1.2.3.4"})).status_code == 404
