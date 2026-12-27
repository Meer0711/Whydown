"""One command that tells you whether this copy of Whydown works.

    python -m whydown.check                                  tests the investigator itself
    python -m whydown.check --url http://localhost:8000      also tests a running server from the outside

It uses recordings of a small shop that was really running and really broken, where the true cause
is known. Exits with an error if anything fails, so a build system can use it too.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import time
from typing import Any

import httpx

from whydown.companies import answer_key, sample_files
from whydown.evaluation.benchmark import investigate
from whydown.telemetry.company import CompanyTelemetry, from_files

_results: list[bool] = []


def _say(good: bool, what: str, more: str = "") -> bool:
    _results.append(good)
    print(f"  {'ok  ' if good else 'FAIL'}  {what}{f'  ({more})' if more else ''}")  # noqa: T201
    return good


def _right(found: dict[str, Any], truth: dict[str, Any]) -> bool:
    """The main cause, and the second one where two things were broken."""
    named = {(found["service"], found["cause"]), *((o["service"], o["cause"]) for o in found["other_causes"])}
    wanted = {(c["service"], c["cause"]) for c in truth["causes"]} or {(None, "healthy")}
    return named == wanted and (found["ended_minute"] is not None) == truth["over"]


async def check_answers() -> None:
    print("\nReal recordings with a known cause")  # noqa: T201
    for truth in answer_key():
        d = await investigate(CompanyTelemetry(from_files(sample_files(truth["id"]), truth["company"])))
        _say(_right(d.model_dump(mode="json"), truth), truth["title"], f"{d.headline}; {d.strength} evidence")


async def check_server(url: str, email: str) -> None:
    print(f"\nThe server at {url}")  # noqa: T201
    async with httpx.AsyncClient(base_url=url, timeout=60, headers={"Origin": url}) as http:
        try:
            ready = await http.get("/readyz")
        except httpx.HTTPError as error:
            _say(False, "The server answers", type(error).__name__)
            return
        if not _say(ready.status_code == 200, "The server, its database and its queue answer"):
            return
        alive = await http.get("/status")
        _say(alive.status_code == 200, "A worker is taking investigations", alive.json()["status"])
        page = await http.get("/")
        _say(page.status_code == 200 and "Whydown" in page.text, "The website loads")
        account = (await http.get("/api/account")).json()
        if account["accounts"]:
            nobody = await http.post("/api/companies/files", json={"files": {"metrics.csv": "a"}})
            _say(nobody.status_code == 401, "Strangers cannot add company data")
            if not email:
                _say(False, "Signed in", "add --email you@company.com to test the rest")
                return
            login = {"email": email, "password": getpass.getpass(f"Password for {email}: ")}
            if not _say((await http.post("/api/account/login", json=login)).status_code == 200, "Signing in works"):
                return
        else:
            print("  note  Sign-in is off. Fine on your own computer, not on the internet.")  # noqa: T201
        wrong = await http.post("/api/companies/files", json={"files": {"metrics.csv": "a,b\n1,2"}})
        _say(wrong.status_code == 422, "A wrong file is explained", str(wrong.json().get("detail"))[:70])
        truth = answer_key()[0]
        sent = await http.post("/api/companies/files", json={"files": sample_files(truth["id"]), "name": "Self check"})
        if not _say(sent.status_code == 201, "CSV files can be uploaded", "" if sent.is_success else sent.text[:80]):
            return
        company = sent.json()["id"]
        try:
            await _investigate(http, company, truth)
        finally:
            gone = await http.delete(f"/api/companies/{company}")
            _say(gone.status_code == 204, "The test data was deleted again")


async def _investigate(http: httpx.AsyncClient, company: str, truth: dict[str, Any]) -> None:
    started, began = await http.post("/api/incidents", json={"company": company}), time.perf_counter()
    if not _say(started.status_code == 202, "An investigation starts"):
        return
    incident = started.json()["id"]
    found: dict[str, Any] = {}
    while time.perf_counter() - began < 60 and not found.get("diagnosis"):
        await asyncio.sleep(0.2)
        found = (await http.get(f"/api/incidents/{incident}")).json()
    d: dict[str, Any] = found.get("diagnosis") or {}
    if not _say(bool(d), "A worker finishes it", f"{time.perf_counter() - began:.1f} seconds"):
        return
    _say(_right(d, truth), "The answer is right", d["headline"])
    insight = (await http.get(f"/api/incidents/{incident}/insight")).json()
    _say(insight["impact"]["failed"] > 0, "The impact is counted", f"{insight['impact']['failed']:,} failed requests")
    asked = await http.post(f"/api/incidents/{incident}/ask", json={"question": "What changed before it?"})
    _say(asked.status_code == 200 and "stock 2.8.0" in asked.json()["text"], "Questions get an answer")
    report = await http.get(f"/api/incidents/{incident}/report.html")
    _say(report.status_code == 200 and d["headline"] in report.text, "The report opens")
    async with http.stream("GET", f"/api/incidents/{incident}/steps") as steps:
        seen = [line async for line in steps.aiter_lines() if line.startswith("data:")]
    _say(len(seen) > 2, "The live view of the steps works", f"{len(seen)} steps")


async def main(url: str, email: str) -> int:
    await check_answers()
    if url:
        await check_server(url.rstrip("/"), email)
    bad = _results.count(False)
    print(f"\n{'Everything works.' if not bad else f'{bad} of {len(_results)} checks failed.'}")  # noqa: T201
    return 1 if bad else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="", help="the address of a running server")
    parser.add_argument("--email", default="", help="your account there, if sign-in is on")
    options = parser.parse_args()
    sys.exit(asyncio.run(main(options.url, options.email)))
