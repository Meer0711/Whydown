"""Use cases for company data: take it in, open it again, or fetch it from a live system."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections import OrderedDict
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from whydown.domain.models import Incident
from whydown.domain.ports import CompanyStore, Telemetry
from whydown.telemetry.company import (
    WINDOW_SECONDS,
    BadData,
    Bundle,
    ChangeRow,
    CompanyTelemetry,
    ServiceRow,
    from_files,
)
from whydown.telemetry.live import LiveConfig, snapshot
from whydown.telemetry.simulator import SimulatedShop

Source = tuple[httpx.AsyncClient, LiveConfig]
SAMPLES = Path(__file__).parent / "samples"
CACHED, MAX_CHANGES = 16, 2000
LIVE_SECONDS = 45
PUBLIC = "public"  # owns the example companies that anyone may open
ID_SHAPE = re.compile(r"[0-9a-f]{32}")


class CompanyNotFound(LookupError): ...


class NoLiveSystem(RuntimeError): ...


class Companies:
    def __init__(self, store: CompanyStore, most: int = 0) -> None:
        self._store, self._most = store, most
        self._open: OrderedDict[str, tuple[int, CompanyTelemetry]] = OrderedDict()

    async def add(self, bundle: Bundle, workspace: str = "") -> tuple[str, CompanyTelemetry]:
        # Checking a large upload takes real work, so it must not hold up other visitors.
        if self._most and workspace and await self._store.count(workspace) >= self._most:
            raise BadData(
                f"Your workspace already holds {self._most} sets of data. Delete one you no longer need first."
            )
        telemetry = await asyncio.to_thread(CompanyTelemetry, bundle)
        company_id = await self._store.keep(bundle.name, bundle.model_dump_json(), workspace)
        self._remember(company_id, 1, telemetry)
        return company_id, telemetry

    async def add_files(self, files: dict[str, str], name: str, workspace: str = "") -> tuple[str, CompanyTelemetry]:
        return await self.add(await asyncio.to_thread(from_files, files, name), workspace)

    async def add_sample(self, sample: str, workspace: str = "") -> tuple[str, CompanyTelemetry]:
        entry = next((e for e in (*sample_index(), *answer_key()) if e["id"] == sample), None)
        return await self.add_files(sample_files(sample), entry["company"] if entry else "", workspace)

    async def open_example(self, sample: str) -> tuple[str, CompanyTelemetry]:
        """For visitors without an account: one shared copy that nobody can change."""
        files = sample_files(sample)
        company_id = hashlib.sha256(json.dumps([sample, files]).encode()).hexdigest()[:32]
        if await self._store.owner(company_id) is None:
            entry = next((e for e in (*sample_index(), *answer_key()) if e["id"] == sample), None)
            bundle = await asyncio.to_thread(from_files, files, entry["company"] if entry else "")
            await self._store.keep_as(company_id, bundle.name, bundle.model_dump_json(), PUBLIC)
        return company_id, await self.open(company_id)

    async def of(self, workspace: str) -> Sequence[tuple[str, str, float]]:
        return await self._store.of(workspace)

    async def add_live(
        self, workspace: str, source: Source | None, changes_of: str = ""
    ) -> tuple[str, CompanyTelemetry]:
        return await self.add(await self._live(source, changes_of), workspace)

    async def look_live(self, workspace: str, source: Source | None) -> CompanyTelemetry:
        """Reads the live system without saving anything."""
        return await asyncio.to_thread(CompanyTelemetry, await self._live(source, workspace))

    async def _live(self, source: Source | None, workspace: str) -> Bundle:
        if not source:
            raise NoLiveSystem
        http, config = source
        now = time.time()
        changes = [
            ChangeRow(time=datetime.fromtimestamp(at, UTC).isoformat(), service=service, kind=kind, summary=summary)
            for at, service, kind, summary in await self._store.changes_since(now - WINDOW_SECONDS, workspace)
        ]
        try:
            async with asyncio.timeout(LIVE_SECONDS):
                return await snapshot(http, config, now, changes)
        except TimeoutError as error:
            raise BadData("The monitoring system took too long to answer.") from error

    async def note_change(self, service: str, kind: str, summary: str, workspace: str = "") -> None:
        await self._store.note_change(time.time(), service, kind, summary, workspace)

    async def open(self, company_id: str) -> CompanyTelemetry:
        version = await self._store.version(company_id) if ID_SHAPE.fullmatch(company_id) else None
        if version is None:
            raise CompanyNotFound(company_id)
        cached = self._open.get(company_id)
        if cached and cached[0] == version:  # another copy of the app may have changed the map
            self._open.move_to_end(company_id)
            return cached[1]
        telemetry = await asyncio.to_thread(CompanyTelemetry, await self._bundle(company_id))
        self._remember(company_id, version, telemetry)
        return telemetry

    async def owner(self, company_id: str) -> str:
        found = await self._store.owner(company_id) if ID_SHAPE.fullmatch(company_id) else None
        if found is None:
            raise CompanyNotFound(company_id)
        return found

    async def remove(self, company_id: str) -> None:
        await self._store.remove(company_id)
        self._open.pop(company_id, None)

    async def _bundle(self, company_id: str) -> Bundle:
        body = await self._store.open(company_id)
        if body is None:
            raise CompanyNotFound(company_id)
        return await asyncio.to_thread(Bundle.model_validate_json, body)

    async def change_part(self, company_id: str, part: ServiceRow) -> CompanyTelemetry:
        """Let a company name and draw each part its own way. The measurements stay untouched."""
        current = await self.open(company_id)
        before = next((s for s in await current.services() if s.id == part.id), None)
        if before is None:
            raise BadData("There is no such part on this map.")
        # Drawing an outside company as a truck does not make it part of this company.
        part.partner = before.external or part.kind == "partner"
        bundle = await self._bundle(company_id)
        rows = {s.id: s for s in bundle.services}
        rows[part.id] = part
        bundle.services = list(rows.values())
        telemetry = await asyncio.to_thread(CompanyTelemetry, bundle)
        await self._store.replace(company_id, bundle.model_dump_json())
        return telemetry

    async def add_update(self, company_id: str, service: str, kind: str, text: str, by: str) -> CompanyTelemetry:
        """A person tells the others what their part of the company is seeing."""
        current = await self.open(company_id)
        if service not in {s.id for s in await current.services()}:
            raise BadData("There is no such part on this map.")
        bundle = await self._bundle(company_id)
        if len(bundle.changes) >= MAX_CHANGES:
            raise BadData("This map already holds the most updates it can.")
        summary = f"{text} ({by})" if by else text
        bundle.changes.append(ChangeRow(time=str(current.end), service=service, kind=kind, summary=summary))
        telemetry = await asyncio.to_thread(CompanyTelemetry, bundle)
        await self._store.replace(company_id, bundle.model_dump_json())
        return telemetry

    def _remember(self, company_id: str, version: int, telemetry: CompanyTelemetry) -> None:
        self._open[company_id] = (version, telemetry)
        while len(self._open) > CACHED:
            self._open.popitem(last=False)

    async def telemetry_for(self, incident: Incident) -> Telemetry:
        """Where an investigation reads from: the practice shop or a company's saved data."""
        return (
            await self.open(incident.company) if incident.company else SimulatedShop(incident.scenario, incident.seed)
        )

    async def forget(self, created_before: float) -> int:
        return await self._store.forget(created_before)


def answer_key() -> list[dict[str, Any]]:
    """Recordings of a real, broken shop, with what was truly wrong. See demo-shop/."""
    found: list[dict[str, Any]] = json.loads((SAMPLES / "recorded.json").read_text())
    return found


def sample_index() -> list[dict[str, str]]:
    """The example companies that people can open: the recorded shop first, then the made-up ones."""
    recorded = [{k: r[k] for k in ("id", "company", "title", "next") if r.get(k)} for r in answer_key() if r["show"]]
    return [*recorded, *json.loads((SAMPLES / "index.json").read_text())]


def sample_files(sample: str) -> dict[str, str]:
    if sample not in {e["id"] for e in (*sample_index(), *answer_key())}:
        raise BadData("There is no such sample.")
    return {p.name: p.read_text() for p in sorted((SAMPLES / sample).glob("*.csv"))}
