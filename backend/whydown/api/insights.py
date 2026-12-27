"""Routes for the long charts, the assistant, and how a person arranged the overview."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from whydown.accounts import Visitor
from whydown.analysis import chat
from whydown.analysis.trends import EXAMPLE, HOUR, example_hours, example_incidents, summarise
from whydown.api.visitors import (
    LIVE,
    Anyone,
    Member,
    SeenCompany,
    companies,
    seen_company,
    seen_incident,
    settings,
)
from whydown.collector import LIVE_SYSTEM
from whydown.domain.models import Memory
from whydown.infrastructure.history import SqlHistoryStore
from whydown.insight import Insight, numbers
from whydown.investigation.ai_reasoner import AiReasoner, AiUnavailable
from whydown.telemetry.company import CompanyTelemetry

router = APIRouter()
Days = Literal["1", "7", "30", "90"]
MOST_TURNS, REMEMBERED = 60, 6


def history(request: Request) -> SqlHistoryStore:
    found: SqlHistoryStore = request.app.state.history
    return found


Kept = Annotated[SqlHistoryStore, Depends(history)]


async def chat_limit(request: Request) -> None:
    visitor = request.client.host if request.client else "unknown"
    if not await request.app.state.chat_limiter.allow(f"chat:{visitor}"):
        raise HTTPException(429, "That was a lot of questions. Please wait a minute.", {"Retry-After": "60"})


# ---- Long charts ---------------------------------------------------------------------------------


async def _system(request: Request, visitor: Visitor, company_id: str, telemetry: CompanyTelemetry) -> tuple[str, str]:
    """Where this company's history is kept: under its own live system, or under the name of its uploads."""
    place = visitor.workspace if settings(request).accounts else ""
    if company_id == LIVE:
        return place, LIVE_SYSTEM
    store: SqlHistoryStore = request.app.state.history
    if await store.span(visitor.workspace, telemetry.name):
        return visitor.workspace, telemetry.name
    live = await request.app.state.connections.source(place, True)
    # A saved copy of the live system, made for an investigation, belongs to the same history.
    return (place, LIVE_SYSTEM) if live and live[1].name == telemetry.name else (visitor.workspace, telemetry.name)


async def _past(request: Request, visitor: Visitor, name: str) -> list[Memory]:
    if settings(request).accounts and not visitor.user:
        return []
    found: list[Memory] = (await request.app.state.insight.history(visitor.workspace))["past"]
    return [m for m in found if m.place == name]


@router.get("/api/companies/{company_id}/trends")
async def trends(
    request: Request,
    company_id: str,
    company: SeenCompany,
    visitor: Anyone,
    store: Kept,
    days: Days = "30",
    part: str = "",
) -> dict[str, Any]:
    length, now = int(days), time.time()
    place, system = await _system(request, visitor, company_id, company)
    # Asked first: if the past was read completely by now, the hours below are complete as well.
    collecting = await store.collecting(place) if system == LIVE_SYSTEM else None
    # Everything for the time shown, but only the chosen line for the period before it.
    start = int(now // HOUR) * HOUR - length * 24 * HOUR
    rows, earlier, span, past = await asyncio.gather(
        store.hours(place, system, start),
        store.hours(place, system, start - length * 24 * HOUR, part[:200]),
        store.span(place, system),
        _past(request, visitor, company.name),
    )
    found = summarise([*rows, *(h for h in earlier if h.at < start)], length, now, part[:200])
    return {
        **found,
        "since": span[0] if span else None,
        "example": False,
        "live": system == LIVE_SYSTEM,
        "collecting": collecting,
        "incidents": [
            {"at": m.at, "headline": m.headline, "incident": m.incident} for m in past if m.service and m.at >= start
        ],
    }


@router.get("/api/trends/example")
async def example(days: Days = "30", part: str = "") -> dict[str, Any]:
    """A made-up shop, clearly marked, so the page can be tried before there is any history."""
    return example_trends(int(days), part, time.time())


def example_trends(days: int, part: str, now: float) -> dict[str, Any]:
    rows = example_hours(now)
    names: dict[str, Any] = EXAMPLE["parts"]  # type: ignore[assignment]
    start = int(now // HOUR) * HOUR - days * 24 * HOUR
    return {
        **summarise(rows, days, now, part),
        "since": rows[0].at,
        "example": True,
        "live": False,
        "collecting": None,
        "name": EXAMPLE["name"],
        "parts": [{"id": i, "name": n[0]} for i, n in names.items()],
        "incidents": [i for i in example_incidents(now) if i["at"] >= start],
    }


# ---- The assistant -------------------------------------------------------------------------------


class ChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    company: str | None = Field(default=None, max_length=32)
    incident: str | None = Field(default=None, max_length=32)
    chat: str | None = Field(default=None, max_length=32)


async def _facts(request: Request, visitor: Visitor, company_id: str) -> tuple[chat.Facts, CompanyTelemetry]:
    telemetry = await seen_company(request, visitor, company_id)
    place, system = await _system(request, visitor, company_id, telemetry)
    store: SqlHistoryStore = request.app.state.history
    now = time.time()
    past, span = await asyncio.gather(_past(request, visitor, telemetry.name), store.span(place, system))
    found = {}
    if span:
        rows = await store.hours(place, system, int(now) - 2 * 90 * 24 * HOUR)
        for days in (1, 7, 30, 90):
            t = summarise(rows, days, now)
            if t["total"]["measured_hours"]:
                found[days] = t
    facts = await chat.gather(telemetry, company_id == LIVE, found, past)
    return facts, telemetry


@router.get("/api/chat/start")
async def start_chat(request: Request, visitor: Anyone, store: Kept, company: str = "") -> dict[str, Any]:
    """What the empty page shows: who answers, what to ask, and earlier conversations."""
    ai: AiReasoner | None = request.app.state.ai
    guest = settings(request).accounts and not visitor.user
    return {
        "ai": bool(ai) and not guest,
        "saved": not guest,
        "suggestions": chat.suggestions((await _facts(request, visitor, company))[0]) if company else [],
        "chats": [] if guest else await store.chats(visitor.workspace, visitor.user),
    }


@router.get("/api/chat/{chat_id}")
async def read_chat(request: Request, chat_id: str, visitor: Anyone, store: Kept) -> list[dict[str, Any]]:
    _signed_in(request, visitor)
    turns = await store.chat(chat_id, visitor.workspace, visitor.user)
    if turns is None:
        raise HTTPException(404, "This conversation does not exist.")
    return turns


@router.delete("/api/chat/{chat_id}", status_code=204)
async def drop_chat(request: Request, chat_id: str, visitor: Anyone, store: Kept) -> None:
    _signed_in(request, visitor)
    if not await store.drop_chat(chat_id, visitor.workspace, visitor.user):
        raise HTTPException(404, "This conversation does not exist.")


def _signed_in(request: Request, visitor: Visitor) -> None:
    if settings(request).accounts and not visitor.user:
        raise HTTPException(401, "Please sign in first.")


@router.post("/api/chat", dependencies=[Depends(chat_limit)])
async def ask(request: Request, body: ChatRequest, visitor: Anyone, store: Kept) -> dict[str, Any]:
    guest = settings(request).accounts and not visitor.user
    earlier: list[dict[str, Any]] = []
    if body.chat and not guest:
        earlier = await store.chat(body.chat, visitor.workspace, visitor.user) or []
        if len(earlier) >= MOST_TURNS:
            raise HTTPException(422, "This conversation is full. Please start a new one.")
    turn = {"question": body.question, "at": time.time(), **await _answer(request, visitor, body, earlier, guest)}
    known = body.chat if earlier else None
    title = earlier[0]["question"] if earlier else body.question
    saved = None
    if not guest:
        saved = await store.save_chat(known, visitor.workspace, visitor.user, title, [*earlier, turn])
    return {"chat": saved, "turn": turn}


async def _answer(
    request: Request, visitor: Visitor, body: ChatRequest, earlier: list[dict[str, Any]], guest: bool
) -> dict[str, Any]:
    insight: Insight = request.app.state.insight
    ai: AiReasoner | None = None if guest else request.app.state.ai
    facts = telemetry = None
    if body.company:
        facts, telemetry = await _facts(request, visitor, body.company)
    chosen = body.incident or next((m.incident for m in facts.past if m.service), None) if facts else body.incident
    incident = await seen_incident(request, visitor, chosen) if chosen else None
    clues = {e.id: e.plain for e in incident.evidence} if incident else {}
    if ai and facts:
        try:
            shown = chat.as_facts(facts)
            talk = [{"question": t["question"], "answer": t["text"]} for t in earlier[-REMEMBERED:]]
            text, ids = await ai.converse(body.question, talk, shown, incident)
            allowed = (
                f"{json.dumps(shown, default=str)} {incident.model_dump_json() if incident else ''} {body.question}"
            )
            if text and set(ids) <= clues.keys() and numbers(text) <= numbers(allowed, spoken=True):
                return _turn(text, "ai", ids, clues, incident.id if incident and ids else None)
        except AiUnavailable:
            pass  # the built-in answers are always there
    said = chat.general(body.question, facts) if facts else chat.Said("", about_cause=True)
    if not said.about_cause:
        return _turn(said.text, "rules" if said.known else "none", (), {}, None, said.links)
    if incident is None:
        links = [{"kind": "page", "id": "investigate", "name": "Find out what is wrong"}] if facts else []
        return _turn(
            "Nobody has investigated this yet, so I cannot say. Start an investigation first.",
            "none",
            (),
            {},
            None,
            links,
        )
    # An answer about a cause always comes from an investigation, with its clues.
    data = (
        telemetry
        if telemetry and incident.company == body.company
        else await companies(request).telemetry_for(incident)
    )
    found = await insight.ask(body.question, incident, data, use_ai=False)
    headline = incident.diagnosis.headline if incident.diagnosis else ""
    # Say which problem is meant, unless the answer already starts with it.
    about = f"About “{headline}”: " if headline and not body.incident and not found.text.startswith(headline) else ""
    return _turn(about + found.text, "rules", found.evidence_ids, clues, incident.id)


def _turn(
    text: str, by: str, ids: Any, clues: dict[str, str], incident: str | None, links: list[dict[str, str]] | None = None
) -> dict[str, Any]:
    links = list(links or [])
    if incident:
        links.append({"kind": "incident", "id": incident, "name": "Open the investigation"})
    return {"text": text, "by": by, "clues": [clues[i] for i in ids if i in clues], "links": links}


# ---- The arrangement of the overview -------------------------------------------------------------


class Widget(BaseModel):
    id: str = Field(max_length=20, pattern=r"^[a-z]+$")
    size: Literal[1, 2, 3]
    hidden: bool = False


class LayoutRequest(BaseModel):
    widgets: list[Widget] = Field(max_length=20)


@router.get("/api/account/layout")
async def read_layout(visitor: Member, store: Kept) -> dict[str, Any]:
    return {"widgets": await store.layout(visitor.user) if visitor.user else None}


@router.put("/api/account/layout")
async def save_layout(body: LayoutRequest, visitor: Member, store: Kept) -> dict[str, str]:
    if visitor.user:
        await store.save_layout(visitor.user, [w.model_dump() for w in body.widgets])
    return {"status": "saved"}
