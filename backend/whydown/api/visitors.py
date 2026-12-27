"""Who is asking, and what may they see? Every route that touches company data goes through here."""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Awaitable, Callable
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response

from whydown.accounts import SESSION_SECONDS, Accounts, Role, Visitor
from whydown.companies import PUBLIC, Companies, CompanyNotFound
from whydown.connections import Connections, LiveViews, Source
from whydown.domain.models import Incident
from whydown.service import IncidentNotFound, IncidentService
from whydown.settings import Settings
from whydown.telemetry.company import BadData, CompanyTelemetry

SESSION, BROWSER = "whydown_session", "whydown_browser"
LIVE = "live"  # stands for whatever the live system shows right now, instead of saved data


def settings(request: Request) -> Settings:
    found: Settings = request.app.state.settings
    return found


def service(request: Request) -> IncidentService:
    found: IncidentService = request.app.state.service
    return found


def companies(request: Request) -> Companies:
    found: Companies = request.app.state.companies
    return found


def accounts(request: Request) -> Accounts:
    found: Accounts = request.app.state.accounts
    return found


def keep_cookie(response: Response, settings: Settings, name: str, value: str) -> None:
    """Scripts cannot read these cookies, and other websites cannot send them along with a change."""
    response.set_cookie(
        name,
        value,
        max_age=SESSION_SECONDS if name == SESSION else 365 * 86_400,
        httponly=True,
        samesite="lax",
        secure=settings.public_url.startswith("https"),
    )


async def anyone(request: Request, response: Response) -> Visitor:
    """The signed-in person. Without accounts, each browser gets its own private history instead."""
    options = settings(request)
    if options.accounts:
        found = await accounts(request).who(request.cookies.get(SESSION, ""))
        return found or Visitor(role=Role.VIEWER)
    browser = request.cookies.get(BROWSER, "")
    if not re.fullmatch(r"[0-9a-f]{32}", browser):
        browser = secrets.token_hex(16)
        keep_cookie(response, options, BROWSER, browser)
    return Visitor(workspace=hashlib.sha256(browser.encode()).hexdigest())


Anyone = Annotated[Visitor, Depends(anyone)]


def at_least(role: Role) -> Callable[[Request, Visitor], Awaitable[Visitor]]:
    async def check(request: Request, visitor: Anyone) -> Visitor:
        if settings(request).accounts and not visitor.user:
            raise HTTPException(401, "Please sign in first.")
        if visitor.role < role:
            raise HTTPException(403, "Your role does not allow this. Ask the owner of your workspace.")
        return visitor

    return check


Member = Annotated[Visitor, Depends(at_least(Role.VIEWER))]
Editor = Annotated[Visitor, Depends(at_least(Role.EDITOR))]
Owner = Annotated[Visitor, Depends(at_least(Role.OWNER))]


async def live_source(request: Request, visitor: Visitor) -> Source | None:
    connections: Connections = request.app.state.connections
    if not settings(request).accounts:
        return await connections.source("", owns_shared=True)
    return await connections.source(visitor.workspace, await accounts(request).owns_live(visitor))


async def _open(request: Request, visitor: Visitor, company_id: str) -> CompanyTelemetry:
    data, private = companies(request), settings(request).accounts
    if company_id == LIVE:
        views: LiveViews = request.app.state.views
        place = visitor.workspace if private else ""
        source = await live_source(request, visitor)
        found: CompanyTelemetry = await views.get(place, lambda: data.look_live(place, source))
        return found
    # Someone else's data looks exactly like data that does not exist.
    if private and await data.owner(company_id) != visitor.workspace:
        raise CompanyNotFound(company_id)
    return await data.open(company_id)


async def seen_company(request: Request, visitor: Anyone, company_id: str) -> CompanyTelemetry:
    data = companies(request)
    if company_id != LIVE and await data.owner(company_id) == PUBLIC:
        return await data.open(company_id)
    if settings(request).accounts and not visitor.user:
        raise HTTPException(401, "Please sign in first.")
    return await _open(request, visitor, company_id)


async def changed_company(request: Request, visitor: Editor, company_id: str) -> CompanyTelemetry:
    if company_id == LIVE:
        raise BadData("The live view cannot be changed. Investigate first, then change the saved copy.")
    return await _open(request, visitor, company_id)


async def seen_incident(request: Request, visitor: Anyone, incident_id: str) -> Incident:
    """Practice investigations are open to all. Company data belongs to one workspace."""
    incident = await service(request).get(incident_id)
    private = settings(request).accounts and incident.company is not None and incident.workspace != PUBLIC
    if private and not (visitor.user and incident.workspace == visitor.workspace):
        raise IncidentNotFound(incident_id)
    return incident


async def changed_incident(visitor: Anyone, incident: Annotated[Incident, Depends(seen_incident)]) -> Incident:
    if incident.company and incident.workspace != PUBLIC and visitor.role < Role.EDITOR:
        raise HTTPException(403, "Your role does not allow this. Ask the owner of your workspace.")
    return incident


SeenCompany = Annotated[CompanyTelemetry, Depends(seen_company)]
ChangedCompany = Annotated[CompanyTelemetry, Depends(changed_company)]
SeenIncident = Annotated[Incident, Depends(seen_incident)]
ChangedIncident = Annotated[Incident, Depends(changed_incident)]


def from_elsewhere(request: Request, options: Settings) -> bool:
    """True if another website's page is trying to make a change in this visitor's name."""
    origin = request.headers.get("origin")
    if request.method in ("GET", "HEAD", "OPTIONS") or not origin or origin in options.allowed_origins:
        return False
    return urlsplit(origin).netloc != request.headers.get("host")
