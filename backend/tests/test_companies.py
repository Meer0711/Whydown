import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import respx

from whydown.api.app import create_app
from whydown.companies import sample_files, sample_index
from whydown.evaluation.benchmark import investigate
from whydown.settings import Settings
from whydown.telemetry.company import BadData, CompanyTelemetry, from_files

ANSWERS = {
    "outfitters-order-database-jam": ("orders-postgres", "connections_full"),
    "outfitters-bad-price-update": ("pricing", "bad_release"),
    "outfitters-courier-outage": ("courier-api", "partner_outage"),
    "outfitters-two-problems": ("pricing", "bad_release"),
    "clinics-filling-up": (None, "healthy"),
    "outfitters-quiet-day": (None, "healthy"),
    "clinics-roster-memory": ("doctor-rosters", "memory_full"),
    "clinics-reminders-blocked": ("reminder-queue", "queue_stuck"),
}
KEY = {"Authorization": "Bearer push-key"}


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    live = tmp_path / "live.json"
    live.write_text(json.dumps({"name": "Test live", "prometheus_url": "http://prom.test"}))
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path}/c.db", redis_url=None, live_config=live, push_token="push-key"
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            yield c


@pytest.mark.parametrize("sample", ANSWERS)
async def test_finds_the_cause_in_company_data(sample: str) -> None:
    d = await investigate(CompanyTelemetry(from_files(sample_files(sample))))
    assert (d.service, d.cause.value) == ANSWERS[sample]


async def test_the_map_holds_only_what_the_company_has(client: httpx.AsyncClient) -> None:
    assert {e["id"] for e in sample_index() if not e["id"].startswith("fernhollow")} == set(ANSWERS)
    clinic = (await client.post("/api/companies/samples/clinics-roster-memory")).json()
    names = {s["name"] for s in clinic["services"]}
    assert "Appointments" in names and not names & {"Payments", "Shopping cart", "Stock room", "Bank"}


async def test_a_company_can_rename_and_redraw_a_part(client: httpx.AsyncClient) -> None:
    company = (await client.post("/api/companies/samples/clinics-roster-memory")).json()
    url = f"/api/companies/{company['id']}"
    changed = await client.patch(f"{url}/parts/appointments", json={"name": "Bookings", "kind": "queue"})
    assert changed.status_code == 200
    part = next(s for s in (await client.get(url)).json()["services"] if s["id"] == "appointments")
    assert (part["name"], part["kind"]) == ("Bookings", "queue")
    drawn = await client.patch(f"{url}/parts/health-fund", json={"name": "Insurer", "kind": "files"})
    assert next(s for s in drawn.json()["services"] if s["id"] == "health-fund")["external"]
    assert (await client.patch(f"{url}/parts/nope", json={"name": "x", "kind": "queue"})).status_code == 422


async def test_company_files_from_upload_to_answer(client: httpx.AsyncClient) -> None:
    files = sample_files("outfitters-bad-price-update")
    company = (await client.post("/api/companies/files", json={"name": "Acme", "files": files})).json()
    assert company["name"] == "Acme"
    incident = (await client.post("/api/incidents", json={"company": company["id"]})).json()
    text = (await client.get(f"/api/incidents/{incident['id']}/steps")).text
    assert "A new update broke Pricing" in text


async def _answer(client: httpx.AsyncClient, company: str) -> str:
    incident = (await client.post("/api/incidents", json={"company": company})).json()
    return (await client.get(f"/api/incidents/{incident['id']}/steps")).text


async def test_a_team_can_report_what_machines_cannot_see(client: httpx.AsyncClient) -> None:
    company = (await client.post("/api/companies/samples/outfitters-quiet-day")).json()["id"]
    assert "Everything is working normally" in await _answer(client, company)
    note = {"service": "warehouse", "kind": "stopped", "text": "Conveyor belt is broken", "by": "Priya"}
    assert (await client.post(f"/api/companies/{company}/updates", json=note)).status_code == 201
    answer = await _answer(client, company)
    assert "The Warehouse team reported a problem" in answer and "Conveyor belt is broken (Priya)" in answer


async def test_a_team_report_does_not_hide_a_measured_cause(client: httpx.AsyncClient) -> None:
    company = (await client.post("/api/companies/samples/outfitters-order-database-jam")).json()["id"]
    note = {"service": "warehouse", "kind": "stopped", "text": "Orders are not reaching us"}
    await client.post(f"/api/companies/{company}/updates", json=note)
    assert "Order database has no free lines left" in await _answer(client, company)


async def test_a_plain_note_is_not_an_alarm(client: httpx.AsyncClient) -> None:
    company = (await client.post("/api/companies/samples/outfitters-quiet-day")).json()["id"]
    note = {"service": "warehouse", "kind": "note", "text": "Stocktake on Friday"}
    await client.post(f"/api/companies/{company}/updates", json=note)
    assert "Everything is working normally" in await _answer(client, company)


METRICS = "time,service,metric,value\n" + "".join(f"2027-01-01T10:{m:02}:00Z,api,errors,1\n" for m in range(30))


@pytest.mark.parametrize(
    ("files", "hint"),
    [
        ({"notes.csv": "a"}, "Use these names"),
        ({"services.csv": "id\napi\n"}, "I need metrics.csv"),
        ({"metrics.csv": "when,service\n1,a\n"}, "needs a column called 'time'"),
        ({"metrics.csv": METRICS + "2027-01-01T10:31:00Z,api,errors,lots\n"}, "line 32"),
        ({"metrics.csv": METRICS.replace("errors", "happiness")}, "do not know the metric 'happiness'"),
        ({"metrics.csv": METRICS.replace("2027-01-01T10:05:00Z", "yesterday")}, "cannot read the time 'yesterday'"),
        ({"metrics.csv": "\n".join(METRICS.split("\n")[:5])}, "at least 10 readings"),
        ({"company.json": "{"}, "The JSON file"),
    ],
)
async def test_bad_files_get_a_helpful_message(client: httpx.AsyncClient, files: dict[str, str], hint: str) -> None:
    reply = await client.post("/api/companies/files", json={"files": files})
    assert reply.status_code == 422 and hint in reply.json()["detail"]


def test_works_with_only_the_numbers() -> None:
    CompanyTelemetry(from_files({"metrics.csv": "\ufeff" + METRICS}))  # Excel adds the invisible first character


def test_too_many_services_is_explained() -> None:
    rows = "".join(f"{m * 60},s{n},errors,1\n" for n in range(501) for m in range(12))
    with pytest.raises(BadData, match="up to 500"):
        CompanyTelemetry(from_files({"metrics.csv": "time,service,metric,value\n" + rows}))


async def test_an_alarm_starts_an_investigation(client: httpx.AsyncClient) -> None:
    def numbers(request: httpx.Request) -> httpx.Response:
        query, now = request.url.params["query"], float(request.url.params.get("end", 0))
        if request.url.path.endswith("query_range"):
            bad = "ERROR" in query
            values = [[now - 60 * (40 - m), str(50 if bad and m > 30 else 1)] for m in range(41)]
            result = [{"metric": {"service_name": "api"}, "values": values}]
        else:
            result = []
        return httpx.Response(200, json={"data": {"result": result}})

    with respx.mock(assert_all_called=False) as fake:
        fake.get(url__startswith="http://prom.test").mock(side_effect=numbers)
        release = {"service": "api", "kind": "release", "summary": "api 2.0"}
        assert (await client.post("/api/live/changes", json=release)).status_code == 401
        assert (await client.post("/api/live/changes", json=release, headers=KEY)).status_code == 201
        assert (
            await client.post("/api/live/alert", json={}, headers={"Authorization": "Bearer no"})
        ).status_code == 401
        reply = await client.post("/api/live/alert", json={"status": "firing", "alerts": []}, headers=KEY)
    assert reply.status_code == 202
    assert reply.json()["link"].endswith(f"#incident-{reply.json()['incident']}")
    incident = (await client.get(f"/api/incidents/{reply.json()['incident']}")).json()
    assert incident["states"][0]["health"] == "failing"


async def test_an_unreachable_live_system_is_explained(client: httpx.AsyncClient) -> None:
    with respx.mock as fake:
        fake.get(url__startswith="http://prom.test").mock(side_effect=httpx.ConnectError("down"))
        reply = await client.post("/api/live/investigate")
    assert reply.status_code == 422 and "could not read the monitoring system" in reply.json()["detail"]


async def test_company_data_cannot_be_guessed(client: httpx.AsyncClient) -> None:
    for wrong in ("1", "0" * 32, "%00"):
        assert (await client.get(f"/api/companies/{wrong}")).status_code == 404
        assert (await client.post("/api/incidents", json={"company": wrong})).status_code == 404
