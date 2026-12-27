"""The web API. It keeps no state of its own, so any number of copies can run side by side."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import mimetypes
import os
import secrets
import socket
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field
from redis.asyncio import BlockingConnectionPool, Redis

from whydown.accounts import AccountProblem, Accounts, CheckYourEmail, Role, Visitor
from whydown.analysis.ask import Answer
from whydown.analysis.outlook import outlook
from whydown.analysis.overview import overview, part_details
from whydown.analysis.report import as_csv, as_html, as_markdown
from whydown.api.accounts import router as account_routes
from whydown.api.extras import router as extra_routes
from whydown.api.insights import router as insight_routes
from whydown.api.visitors import (
    LIVE,
    Anyone,
    ChangedCompany,
    ChangedIncident,
    Editor,
    Member,
    SeenCompany,
    SeenIncident,
    accounts,
    at_least,
    changed_company,
    companies,
    from_elsewhere,
    live_source,
    service,
)
from whydown.collector import Collector, upload_hours
from whydown.companies import PUBLIC, Companies, CompanyNotFound, NoLiveSystem, Source, sample_files, sample_index
from whydown.connections import Connections, LiveViews
from whydown.domain.models import Incident, Memory
from whydown.domain.ports import JobQueue, StepFeed
from whydown.domain.scenarios import SCENARIOS
from whydown.domain.shop import CALLS, SERVICES
from whydown.infrastructure.history import SqlHistoryStore
from whydown.infrastructure.limits import MemoryLimiter, RateLimiter, RedisLimiter
from whydown.infrastructure.mail import Mailer
from whydown.infrastructure.memory import MemoryFeed, MemoryQueue
from whydown.infrastructure.notify import Notifier
from whydown.infrastructure.outside import public_client
from whydown.infrastructure.people import SqlExtrasStore, SqlMemoryStore, SqlPeopleStore
from whydown.infrastructure.redis_streams import RedisFeed, RedisQueue
from whydown.infrastructure.store import SqlIncidentStore
from whydown.insight import SHARED, Insight, NotKept
from whydown.investigation.ai_reasoner import AiReasoner
from whydown.investigation.evidence_reasoner import EvidenceReasoner
from whydown.service import IncidentNotFound, IncidentService, NotReady, TooBusy, UnknownScenario
from whydown.settings import Settings
from whydown.sitecheck import Busy, NotAllowed, check_site
from whydown.telemetry.company import KINDS, BadData, Bundle, CompanyTelemetry, ServiceRow
from whydown.telemetry.live import LiveConfig
from whydown.vault import Vault

log = logging.getLogger("whydown")
REQUESTS = Counter("whydown_requests_total", "HTTP requests", ["method", "route", "status"])
SECONDS = Histogram("whydown_request_seconds", "HTTP request time", ["route"])


MAX_BODY_BYTES, MAX_UPLOAD_BYTES = 10_000, 25_000_000
CONTENT_RULES = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
    "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
# Windows can register .js as plain text, and browsers then refuse to run it.
mimetypes.add_type("text/javascript", ".js")


def _too_big(request: Request) -> Response | None:
    """Turn away large or unmeasured uploads before reading them. Real requests are tiny."""
    if request.method not in ("POST", "PATCH", "PUT", "DELETE"):
        return None
    limit = MAX_UPLOAD_BYTES if request.url.path.startswith("/api/companies") else MAX_BODY_BYTES
    if request.url.path == "/api/live" or request.url.path == "/api/live/test":
        limit = 60_000  # room for a company's own queries
    if request.url.path == "/api/live/alert":
        limit = 1_000_000  # alarm systems attach details, which are ignored
    size = request.headers.get("content-length", "")
    if "transfer-encoding" in request.headers or (size.isdecimal() and int(size) > limit):
        return JSONResponse({"detail": "That request is too large."}, 413)
    return None


class StartRequest(BaseModel):
    scenario: str = Field(default="", max_length=60)
    company: str | None = Field(default=None, max_length=32)
    seed: int = Field(default=0, ge=0, le=1_000_000)


class FilesRequest(BaseModel):
    name: str = Field(default="", max_length=60)
    files: dict[str, str] = Field(min_length=1, max_length=5)


class PartRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    kind: str = Field(max_length=20)
    role: str = Field(default="", max_length=200)


class UpdateRequest(BaseModel):
    service: str = Field(max_length=60)
    kind: Literal["stopped", "slowed", "note"]
    text: str = Field(min_length=1, max_length=200)
    by: str = Field(default="", max_length=40)


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=300)


class OutcomeRequest(BaseModel):
    right: bool
    fixed: bool | None = None
    actual: str = Field(default="", max_length=300)
    note: str = Field(default="", max_length=300)


class FollowRequest(BaseModel):
    state: Literal["open", "working", "done"]
    owner: str | None = Field(default=None, max_length=60)  # None leaves the name as it was


class SiteRequest(BaseModel):
    address: str = Field(min_length=3, max_length=300)


class ChangeRequest(BaseModel):
    service: str = Field(max_length=60)
    kind: str = Field(default="release", max_length=20)
    summary: str = Field(default="", max_length=300)


@dataclass
class Parts:
    """Everything the routes and the workers need, ready to use."""

    service: IncidentService
    companies: Companies
    limiter: RateLimiter
    login_limiter: RateLimiter
    site_limiter: RateLimiter  # for all visitors together
    accounts: Accounts
    insight: Insight
    connections: Connections
    views: LiveViews
    extras: SqlExtrasStore
    mailer: Mailer | None
    letters: set[asyncio.Task[bool]]
    history: SqlHistoryStore
    collector: Collector
    ai: AiReasoner | None
    chat_limiter: RateLimiter


@asynccontextmanager
async def build_service(settings: Settings) -> AsyncIterator[Parts]:
    """The one place where interfaces meet their implementations."""
    store = SqlIncidentStore.from_url(settings.database_url)
    await store.create_tables()
    redis = None
    if settings.redis_url:
        # Under a rush, wait briefly for a free connection instead of failing the request.
        pool = BlockingConnectionPool.from_url(
            settings.redis_url, max_connections=50, timeout=20, decode_responses=True
        )
        redis = Redis(connection_pool=pool)
    queue: JobQueue = RedisQueue(redis) if redis else MemoryQueue()
    feed: StepFeed = RedisFeed(redis) if redis else MemoryFeed()

    def limiter(per_minute: int) -> RateLimiter:
        return RedisLimiter(redis, per_minute) if redis else MemoryLimiter(per_minute)

    async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as http, public_client() as outside:
        rules = EvidenceReasoner()
        live = LiveConfig.from_file(settings.live_config) if settings.live_config else None
        companies = Companies(store.companies, settings.most_datasets if settings.accounts else 0)
        extras, mailer = SqlExtrasStore(store.session), Mailer.from_settings(settings)
        key = settings.secret_key.get_secret_value()
        connections = Connections(extras, Vault(key) if key else None, http, outside, live, settings.public_url)
        ai = (
            AiReasoner(http, settings.ai_base_url, settings.ai_api_key.get_secret_value(), settings.ai_model)
            if settings.ai_model
            else None
        )
        memories = SqlMemoryStore(store.session)
        insight = Insight(memories, ai)
        address = settings.notify_url.get_secret_value() if settings.notify_url else ""
        notifier = Notifier(http, address, settings.public_url) if address else None

        people = Accounts(
            SqlPeopleStore(store.session),
            settings.setup_code.get_secret_value(),
            mailer,
            settings.signup == "open",
            settings.public_url,
        )

        async def tell_team(incident: Incident) -> None:
            if not incident.alarm:
                return
            if notifier and incident.workspace == (await people.live_workspace() if settings.accounts else ""):
                await notifier.tell(incident)
            await connections.tell_team(incident)

        history = SqlHistoryStore(store.session)

        async def with_live() -> list[str]:
            """Every workspace that has a live system, its own or the one from the server's settings."""
            found = await extras.connected() if connections.possible else []
            if live:
                shared = await people.live_workspace() if settings.accounts else ""
                if shared or not settings.accounts:
                    found = [*found, *([] if shared in found else [shared])]
            return found

        async def source_of(workspace: str) -> Source | None:
            mine = not settings.accounts or workspace == await people.live_workspace()
            return await connections.source(workspace, mine)

        async def clean_up() -> None:
            await companies.forget(time.time() - settings.keep_days * 86_400)
            await memories.forget(time.time() - settings.memory_days * 86_400)
            await extras.forget_unconfirmed(time.time() - 3 * 86_400)
            await history.forget(
                time.time() - settings.trend_days * 86_400, time.time() - settings.memory_days * 86_400
            )

        service = IncidentService(
            store,
            queue,
            feed,
            companies.telemetry_for,
            ai or rules,
            rules,
            settings.max_waiting,
            settings.keep_days,
            clean_up,
            (insight.remember, tell_team),
            lambda i: settings.accounts and i.workspace in SHARED and not i.alarm,
        )
        try:
            yield Parts(
                service=service,
                companies=companies,
                limiter=limiter(settings.requests_per_minute),
                login_limiter=limiter(10),
                site_limiter=limiter(120),
                accounts=people,
                insight=insight,
                connections=connections,
                views=LiveViews(),
                extras=extras,
                mailer=mailer,
                letters=set(),
                history=history,
                collector=Collector(history, companies, with_live, source_of),
                ai=ai,
                chat_limiter=limiter(30),
            )
        finally:
            if isinstance(feed, RedisFeed):
                await feed.close()
            if redis:
                await redis.aclose(close_connection_pool=True)
            await store.close()


editor = at_least(Role.EDITOR)


def worker_name() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


CompanyData = Annotated[Companies, Depends(companies)]
Service = Annotated[IncidentService, Depends(service)]
People = Annotated[Accounts, Depends(accounts)]


async def program(request: Request, authorization: Annotated[str, Header(max_length=300)] = "") -> Visitor:
    """A build pipeline, an alarm system or a script, which signs in with an access key instead of a password."""
    options: Settings = request.app.state.settings
    key = authorization.removeprefix("Bearer ")
    expected = options.push_token.get_secret_value() if options.push_token else ""
    if expected and secrets.compare_digest(key.encode(), expected.encode()):
        people: Accounts = request.app.state.accounts
        return Visitor(await people.live_workspace() if options.accounts else "", Role.EDITOR, "A program")
    connections: Connections = request.app.state.connections
    if options.accounts and (workspace := await connections.workspace_of(key)):
        return Visitor(workspace, Role.EDITOR, "A program")
    raise HTTPException(401, "A valid access key is needed.")


Program = Annotated[Visitor, Depends(program)]


async def editor_or_program(request: Request, visitor: Anyone, authorization: Annotated[str, Header()] = "") -> Visitor:
    return await (program(request, authorization) if authorization else editor(request, visitor))


EditorOrProgram = Annotated[Visitor, Depends(editor_or_program)]


def insight(request: Request) -> Insight:
    found: Insight = request.app.state.insight
    return found


Around = Annotated[Insight, Depends(insight)]


async def company_view(company_id: str, telemetry: CompanyTelemetry, example: bool = False) -> dict[str, Any]:
    return {
        "id": company_id,
        "name": telemetry.name,
        "minutes": telemetry.minutes,
        "ended_at": telemetry.end,
        "services": await telemetry.services(),
        "calls": await telemetry.calls(),
        "advice": telemetry.advice,
        "outlook": await outlook(telemetry),
        "knows_normal": telemetry.knows_normal,
        "live": company_id == LIVE,
        "example": example,
    }


def found_or_404(found: dict[str, Any] | None) -> dict[str, Any]:
    if found is None:
        raise HTTPException(404, "There is no such part.")
    return found


async def limit(request: Request) -> None:
    visitor = request.client.host if request.client else "unknown"
    if not await request.app.state.limiter.allow(visitor):
        raise HTTPException(429, "Too many investigations at once. Please wait a minute.", {"Retry-After": "60"})


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with build_service(settings) as parts:
            app.state.settings = settings
            for name, part in vars(parts).items():
                setattr(app.state, name, part)
            busy: list[asyncio.Task[None]] = []
            if settings.run_worker or not settings.redis_url:
                busy = [
                    asyncio.create_task(parts.service.work(worker_name(), settings.worker_slots)),
                    asyncio.create_task(parts.collector.work()),
                ]
            yield
            for task in busy:
                task.cancel()
            await asyncio.gather(*busy, return_exceptions=True)

    app = FastAPI(title="Whydown", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key", "Last-Event-ID"],
    )

    @app.middleware("http")
    async def measure(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        started = time.perf_counter()
        response = _too_big(request)
        if response is None and from_elsewhere(request, settings):
            response = JSONResponse({"detail": "This request came from another website."}, 403)
        response = response or await call_next(request)
        route = getattr(request.scope.get("route"), "path", "other")
        REQUESTS.labels(request.method, route, response.status_code).inc()
        SECONDS.labels(route).observe(time.perf_counter() - started)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if settings.public_url.startswith("https"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if not request.url.path.startswith(("/docs", "/redoc")):  # those pages load from a CDN
            response.headers["Content-Security-Policy"] = CONTENT_RULES
        return response

    @app.exception_handler(UnknownScenario)
    async def _unknown(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"detail": "There is no such scenario."}, 422)

    @app.exception_handler(IncidentNotFound)
    async def _missing(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"detail": "This investigation does not exist."}, 404)

    @app.exception_handler(BadData)
    async def _bad_data(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(CompanyNotFound)
    async def _no_company(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"detail": "This company data no longer exists. Send it again."}, 404)

    @app.exception_handler(NoLiveSystem)
    async def _no_live(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"detail": "No live system is connected yet."}, 409)

    @app.exception_handler(AccountProblem)
    async def _account(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(CheckYourEmail)
    async def _look_in_the_inbox(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"accounts": True, "signed_in": False, "check_email": True}, 202)

    @app.exception_handler(NotKept)
    async def _not_kept(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"detail": "Sign in and use your own data to save this."}, 409)

    @app.exception_handler(NotAllowed)
    async def _not_allowed(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(Busy)
    async def _checks_full(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": "Too many websites are being checked. Try again in a moment."}, 503)

    @app.exception_handler(NotReady)
    async def _not_ready(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"detail": "There is no fix to approve yet."}, 409)

    @app.exception_handler(TooBusy)
    async def _busy(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"detail": "We are very busy. Please try again shortly."}, 503, {"Retry-After": "10"})

    app.include_router(account_routes)
    app.include_router(extra_routes)
    app.include_router(insight_routes)

    @app.get("/api/shop")
    async def shop(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "public, max-age=300"
        return {
            "services": SERVICES,
            "calls": CALLS,
            "scenarios": [{"id": s.id, "title": s.title, "story": s.story} for s in SCENARIOS],
        }

    @app.post("/api/incidents", status_code=202, dependencies=[Depends(limit)])
    async def start(
        request: Request,
        body: StartRequest,
        svc: Service,
        data: CompanyData,
        visitor: Anyone,
        people: People,
        idempotency_key: Annotated[str | None, Header(max_length=80)] = None,
    ) -> Incident:
        place, workspace = "", visitor.workspace
        if body.company == LIVE:
            return await look_at_live(svc, data, await editor(request, visitor), await live_source(request, visitor))
        if body.company is not None and await data.owner(body.company) == PUBLIC:
            place, workspace = (await data.open(body.company)).name, PUBLIC
        elif body.company is not None:
            # Anyone may practise. Looking at company data needs a role in that workspace.
            place = (await changed_company(request, await editor(request, visitor), body.company)).name
            await people.note(visitor, f"investigated {place}")
        if idempotency_key and settings.accounts:  # the same key from two workspaces must not mix them up
            idempotency_key = hashlib.sha256(f"{visitor.workspace}:{idempotency_key}".encode()).hexdigest()
        return await svc.start(body.scenario, body.seed, idempotency_key, body.company, workspace, place)

    @app.get("/api/history")
    async def history(visitor: Anyone, around: Around) -> dict[str, Any]:
        if not visitor.workspace:
            return {"past": [], "judged": 0, "right": 0, "by_strength": {}}
        return await around.history(visitor.workspace)

    @app.get("/api/incidents/{incident_id}")
    async def read(incident: SeenIncident) -> Incident:
        return incident

    @app.post("/api/incidents/{incident_id}/approve")
    async def approve(incident: ChangedIncident, svc: Service, visitor: Anyone, people: People) -> Incident:
        done = await svc.approve_fix(incident.id)
        await people.note(visitor, f"approved a fix: {done.diagnosis.headline if done.diagnosis else ''}")
        return done

    @app.get("/api/incidents/{incident_id}/insight")
    async def read_insight(incident: SeenIncident, data: CompanyData, around: Around) -> dict[str, Any]:
        return await around.around(incident, await data.telemetry_for(incident))

    @app.post("/api/incidents/{incident_id}/ask", dependencies=[Depends(limit)])
    async def ask(
        incident: SeenIncident, body: AskRequest, data: CompanyData, around: Around, visitor: Anyone
    ) -> Answer:
        may_use_ai = not settings.accounts or bool(visitor.user)
        return await around.ask(body.question, incident, await data.telemetry_for(incident), may_use_ai)

    @app.post("/api/incidents/{incident_id}/outcome")
    async def outcome(incident: ChangedIncident, body: OutcomeRequest, visitor: Anyone, around: Around) -> Memory:
        """People say whether the answer was right, which the next similar problem will show."""
        if incident.diagnosis is None:
            raise NotReady
        return await around.judge(incident, body.right, body.fixed, body.actual, body.note, visitor.name)

    @app.post("/api/incidents/{incident_id}/follow")
    async def follow(incident: ChangedIncident, body: FollowRequest, visitor: Anyone, around: Around) -> Memory:
        """Who is looking after it, and how far they are."""
        if incident.diagnosis is None:
            raise NotReady
        return await around.follow(incident, body.state, None if body.owner is None else body.owner.strip())

    @app.get("/api/incidents/{incident_id}/report.{kind}")
    async def report(
        incident: SeenIncident, kind: Literal["html", "md", "csv"], data: CompanyData, around: Around
    ) -> Response:
        if incident.diagnosis is None:
            raise NotReady
        if kind == "csv":
            text, media = as_csv(incident), "text/csv"
        else:
            facts = await around.around(incident, await data.telemetry_for(incident))
            text, media = (
                (as_html(incident, facts), "text/html")
                if kind == "html"
                else (as_markdown(incident, facts), "text/markdown")
            )
        disposition = "inline" if kind == "html" else f'attachment; filename="whydown-report.{kind}"'
        return Response(text, media_type=f"{media}; charset=utf-8", headers={"Content-Disposition": disposition})

    @app.post("/api/site-check", dependencies=[Depends(limit)])
    async def site_check(request: Request, body: SiteRequest, _: Member) -> dict[str, Any]:
        if not await request.app.state.site_limiter.allow("site:everyone"):
            raise Busy
        return await check_site(body.address)

    @app.get("/api/incidents/{incident_id}/steps")
    async def steps(
        incident: SeenIncident,
        svc: Service,
        last_event_id: Annotated[str, Header(max_length=40)] = "0-0",
    ) -> StreamingResponse:
        """Live steps. After a dropped connection the browser resumes from the last step it saw."""

        async def events() -> AsyncIterator[str]:
            async for item in svc.watch(incident, last_event_id):
                yield (": still here\n\n" if item is None else f"id: {item[0]}\ndata: {item[1].model_dump_json()}\n\n")
            yield "event: end\ndata: {}\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/options")
    async def options(request: Request, visitor: Anyone) -> dict[str, Any]:
        source = await live_source(request, visitor) if visitor.user or not settings.accounts else None
        return {"samples": sample_index(), "kinds": KINDS, "live": source[1].name if source else None}

    async def keep_hours(
        request: Request, visitor: Visitor, added: tuple[str, CompanyTelemetry]
    ) -> tuple[str, CompanyTelemetry]:
        """Each upload adds its hours to the long charts of the company with that name."""
        try:
            await request.app.state.history.save(visitor.workspace, added[1].name, await upload_hours(added[1]))
        except Exception:  # an extra, which must never cost anyone their upload
            log.exception("could not add an upload to the history")
        return added

    @app.post("/api/companies", status_code=201, dependencies=[Depends(limit)])
    async def add_company(
        request: Request, body: Bundle, data: CompanyData, visitor: EditorOrProgram
    ) -> dict[str, Any]:
        """For programs: send everything as one JSON document. They use the workspace's access key."""
        return await company_view(*await keep_hours(request, visitor, await data.add(body, visitor.workspace)))

    @app.post("/api/companies/files", status_code=201, dependencies=[Depends(limit)])
    async def add_files(request: Request, body: FilesRequest, data: CompanyData, visitor: Editor) -> dict[str, Any]:
        """For people: the website reads the chosen files and sends their text."""
        added = await data.add_files(body.files, body.name, visitor.workspace)
        return await company_view(*await keep_hours(request, visitor, added))

    @app.post("/api/companies/samples/{sample}", status_code=201, dependencies=[Depends(limit)])
    async def add_sample(request: Request, sample: str, data: CompanyData, visitor: Anyone) -> dict[str, Any]:
        if settings.accounts and not visitor.user:
            return await company_view(*await data.open_example(sample), example=True)
        await editor(request, visitor)
        return await company_view(*await data.add_sample(sample, visitor.workspace))

    @app.get("/api/companies/{company_id}")
    async def read_company(company_id: str, company: SeenCompany, data: CompanyData) -> dict[str, Any]:
        example = company_id != LIVE and await data.owner(company_id) == PUBLIC
        return await company_view(company_id, company, example)

    @app.get("/api/companies/{company_id}/overview")
    async def read_overview(company: SeenCompany) -> dict[str, Any]:
        return await overview(company)

    @app.get("/api/companies/{company_id}/parts/{part_id:path}")
    async def read_part(part_id: str, company: SeenCompany) -> dict[str, Any]:
        return found_or_404(await part_details(company, part_id))

    @app.get("/api/incidents/{incident_id}/parts/{part_id:path}")
    async def read_incident_part(part_id: str, incident: SeenIncident, data: CompanyData) -> dict[str, Any]:
        return found_or_404(await part_details(await data.telemetry_for(incident), part_id))

    @app.delete("/api/companies/{company_id}", status_code=204)
    async def remove_company(
        company_id: str, company: ChangedCompany, data: CompanyData, visitor: Anyone, people: People
    ) -> None:
        await data.remove(company_id)
        await people.note(visitor, f"deleted the data of {company.name}")

    @app.patch("/api/companies/{company_id}/parts/{part_id:path}")
    async def change_part(
        company_id: str, part_id: str, body: PartRequest, _: ChangedCompany, data: CompanyData
    ) -> dict[str, Any]:
        part = ServiceRow(id=part_id, name=body.name, kind=body.kind, role=body.role)
        return await company_view(company_id, await data.change_part(company_id, part))

    @app.post("/api/companies/{company_id}/updates", status_code=201, dependencies=[Depends(limit)])
    async def add_update(company_id: str, body: UpdateRequest, _: ChangedCompany, data: CompanyData) -> dict[str, Any]:
        changed = await data.add_update(company_id, body.service, body.kind, body.text, body.by)
        return await company_view(company_id, changed)

    @app.get("/api/samples/{sample}/{filename}")
    async def sample_file(sample: str, filename: str) -> Response:
        text = sample_files(sample).get(filename)
        if text is None:
            raise HTTPException(404, "There is no such file.")
        return Response(
            text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )

    async def look_at_live(
        svc: IncidentService, data: Companies, visitor: Visitor, source: Source | None, alarm: bool = False
    ) -> Incident:
        """Saves what the live system shows now, so the evidence never shifts, and investigates that."""
        place = visitor.workspace if settings.accounts else ""
        company_id, company = await data.add_live(visitor.workspace, source, changes_of=place)
        return await svc.start("live", 0, None, company_id, visitor.workspace, company.name, alarm)

    @app.post("/api/live/investigate", status_code=202, dependencies=[Depends(limit)])
    async def investigate_live(request: Request, svc: Service, data: CompanyData, visitor: Editor) -> Incident:
        return await look_at_live(svc, data, visitor, await live_source(request, visitor))

    @app.post("/api/live/changes", status_code=201)
    async def note_change(body: ChangeRequest, data: CompanyData, program: Program) -> dict[str, str]:
        """Called by the build pipeline after each release, so updates can be linked to trouble."""
        await data.note_change(body.service, body.kind, body.summary, program.workspace)
        return {"status": "noted"}

    @app.post("/api/live/alert", status_code=202, dependencies=[Depends(limit)])
    async def alert(request: Request, svc: Service, data: CompanyData, program: Program) -> dict[str, str]:
        """Called by the alarm system. The investigation is running before anyone opens a laptop."""
        incident = await look_at_live(svc, data, program, await live_source(request, program), alarm=True)
        return {"incident": incident.id, "link": f"{settings.public_url.rstrip('/')}/#incident-{incident.id}"}

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(svc: Service) -> JSONResponse:
        """Unlike /healthz, this also needs the database and the queue. Used to steer traffic."""
        try:
            async with asyncio.timeout(3):
                await svc.check()
        except Exception:
            return JSONResponse({"status": "waiting for the database or the queue"}, 503)
        return JSONResponse({"status": "ready"})

    @app.get("/status")
    async def status(svc: Service) -> JSONResponse:
        """For an outside watcher such as an uptime monitor: is everything working, workers included?"""
        try:
            async with asyncio.timeout(5):
                await svc.check()
                working = await svc.is_working()
        except Exception:
            return JSONResponse({"status": "the database or the queue does not answer"}, 503)
        if not working:
            return JSONResponse({"status": "no worker is taking investigations"}, 503)
        return JSONResponse({"status": "working"})

    @app.get("/metrics")
    async def metrics(request: Request) -> Response:
        """For your own monitoring, inside the server's network. Visitors arrive through the proxy and get nothing."""
        if settings.mode == "production" and "x-forwarded-for" in request.headers:
            raise HTTPException(404, "There is nothing here.")
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    site = Path(os.environ.get("WHYDOWN_SITE_DIR", "site"))
    if site.is_dir():
        app.mount("/", StaticFiles(directory=site, html=True), name="site")
    return app
