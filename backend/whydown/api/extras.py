"""Routes around the core: live connections, feedback, handing over and erasing data, and who runs this."""

from __future__ import annotations

import asyncio
import contextlib
import tempfile
import time
import zipfile
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from whydown.accounts import Accounts, Role
from whydown.api.visitors import SESSION, Anyone, Member, Owner, accounts, companies, settings
from whydown.companies import Companies
from whydown.connections import Connections, LiveRequest, LiveViews
from whydown.infrastructure.mail import Mailer
from whydown.infrastructure.people import SqlExtrasStore

router = APIRouter()
CHUNK = 256 * 1024


def connections(request: Request) -> Connections:
    found: Connections = request.app.state.connections
    return found


def views(request: Request) -> LiveViews:
    found: LiveViews = request.app.state.views
    return found


def extras(request: Request) -> SqlExtrasStore:
    found: SqlExtrasStore = request.app.state.extras
    return found


Live = Annotated[Connections, Depends(connections)]
Views = Annotated[LiveViews, Depends(views)]
Extras = Annotated[SqlExtrasStore, Depends(extras)]
People = Annotated[Accounts, Depends(accounts)]
Data = Annotated[Companies, Depends(companies)]


class FeedbackRequest(BaseModel):
    stars: int | None = Field(default=None, ge=1, le=5)
    text: str = Field(default="", max_length=2000)
    email: str = Field(default="", max_length=200)
    page: str = Field(default="", max_length=40)


class PasswordAgain(BaseModel):
    password: str = Field(max_length=200)


async def careful(request: Request) -> None:
    visitor = request.client.host if request.client else "unknown"
    if not await request.app.state.login_limiter.allow(f"extra:{visitor}"):
        raise HTTPException(429, "Too many tries. Please wait a minute.", {"Retry-After": "60"})


def with_accounts(request: Request) -> None:
    if not settings(request).accounts:
        raise HTTPException(404, "Accounts are turned off here.")


@router.get("/api/about")
async def about(request: Request) -> dict[str, Any]:
    """What the privacy and terms page needs to say about this particular copy."""
    s = settings(request)
    return {
        "operator": s.operator,
        "contact": s.contact_email,
        "keep_days": s.keep_days,
        "memory_days": s.memory_days,
        "trend_days": s.trend_days,
        "ai": bool(s.ai_model),
        "accounts": s.accounts,
    }


# ---- A company's own monitoring ------------------------------------------------------------------


@router.get("/api/live", dependencies=[Depends(with_accounts)])
async def read_live(visitor: Member, live: Live) -> dict[str, Any]:
    if visitor.role < Role.OWNER:
        found = await live.about(visitor.workspace)
        return {k: found[k] for k in ("possible", "connected", "name") if k in found}
    return await live.about(visitor.workspace)


@router.post("/api/live/test", dependencies=[Depends(with_accounts), Depends(careful)])
async def test_live(body: LiveRequest, visitor: Owner, live: Live, data: Data) -> dict[str, Any]:
    """Reads once with the given settings and says what was found, without saving anything."""
    if not live.possible:
        await live.save(visitor.workspace, body)  # raises with the reason
    seen = await data.look_live(visitor.workspace, await live.config_to_test(visitor.workspace, body))
    services = await seen.services()
    return {
        "parts": len(services),
        "links": len(await seen.calls()),
        "names": [s.name for s in services[:8]],
        "advice": seen.advice[:3],
    }


@router.put("/api/live", dependencies=[Depends(with_accounts), Depends(careful)])
async def save_live(
    request: Request, body: LiveRequest, visitor: Owner, live: Live, seen: Views, people: People
) -> dict[str, Any]:
    key = await live.save(visitor.workspace, body)
    seen.forget(visitor.workspace)
    await request.app.state.history.ask_now(visitor.workspace)  # the past 30 days are read right away
    await people.note(visitor, "changed the live monitoring connection")
    return {**await live.about(visitor.workspace), "key": key}


@router.post("/api/live/key", dependencies=[Depends(with_accounts), Depends(careful)])
async def new_key(visitor: Owner, live: Live, people: People) -> dict[str, str]:
    key = await live.new_key(visitor.workspace)
    await people.note(visitor, "made a new access key")
    return {"key": key}


@router.post("/api/live/hello", dependencies=[Depends(with_accounts), Depends(careful)])
async def try_channel(visitor: Owner, live: Live) -> dict[str, bool]:
    return {"sent": await live.try_channel(visitor.workspace)}


@router.delete("/api/live", dependencies=[Depends(with_accounts)])
async def drop_live(visitor: Owner, live: Live, seen: Views, people: People) -> dict[str, Any]:
    await live.drop(visitor.workspace)
    seen.forget(visitor.workspace)
    await people.note(visitor, "removed the live monitoring connection")
    return await live.about(visitor.workspace)


# ---- Feedback ------------------------------------------------------------------------------------


@router.post("/api/feedback", status_code=201, dependencies=[Depends(careful)])
async def give_feedback(request: Request, body: FeedbackRequest, visitor: Anyone, store: Extras) -> dict[str, str]:
    text = body.text.strip()
    if not text and body.stars is None:
        raise HTTPException(422, "Choose a number of stars or write a few words.")
    who = f"{visitor.name} ({visitor.workspace_name})" if visitor.user else body.email.strip()
    await store.add_feedback(visitor.workspace if visitor.user else "", who[:200], body.stars, text, body.page)
    s = settings(request)
    mailer: Mailer | None = request.app.state.mailer
    if mailer and s.contact_email:
        stars = f"{body.stars} of 5 stars" if body.stars else "No stars given"
        letter = mailer.send(
            s.contact_email, "New Whydown feedback", f"{stars}\nFrom: {who or 'a visitor'}\nPage: {body.page}\n\n{text}"
        )
        task = asyncio.create_task(letter)
        request.app.state.letters.add(task)
        task.add_done_callback(request.app.state.letters.discard)
    return {"status": "thank you"}


@router.get("/api/feedback", dependencies=[Depends(with_accounts)])
async def read_feedback(visitor: Owner, people: People, store: Extras) -> list[dict[str, Any]]:
    """Only for the first workspace, which belongs to whoever runs this copy."""
    if not await people.owns_live(visitor):
        raise HTTPException(404, "There is nothing here.")
    return await store.feedback()


# ---- Taking data along, and erasing it -----------------------------------------------------------


@router.get("/api/account/export", dependencies=[Depends(with_accounts), Depends(careful)])
async def export(visitor: Owner, store: Extras, people: People) -> StreamingResponse:
    box = tempfile.SpooledTemporaryFile(max_size=5_000_000)  # noqa: SIM115  closed once it was sent
    with zipfile.ZipFile(box, "w", zipfile.ZIP_DEFLATED) as pack:
        async for name, body in store.everything(visitor.workspace):
            await asyncio.to_thread(pack.writestr, name, body)
        members = "".join(f"{p['name']} <{p['email']}>, {p['role']}\n" for p in await people.people(visitor))
        pack.writestr("people.txt", members)
        notes = "".join(
            f"{time.strftime('%Y-%m-%d %H:%M', time.gmtime(n['at']))} UTC  {n['who']} {n['what']}\n"
            for n in await people.notes(visitor)
        )
        pack.writestr("activity.txt", notes)
    await people.note(visitor, "downloaded all data")
    box.seek(0)

    async def parts() -> AsyncIterator[bytes]:
        with contextlib.closing(box):
            while piece := await asyncio.to_thread(box.read, CHUNK):
                yield piece

    return StreamingResponse(
        parts(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="whydown-data.zip"', "Cache-Control": "no-store"},
    )


@router.post("/api/account/delete", dependencies=[Depends(with_accounts), Depends(careful)])
async def erase(
    response: Response, body: PasswordAgain, visitor: Owner, people: People, store: Extras, seen: Views
) -> dict[str, bool]:
    """Erases the whole workspace: its people, data, answers and connection."""
    await people.is_password(visitor, body.password)
    await store.erase(visitor.workspace)
    seen.forget(visitor.workspace)
    response.delete_cookie(SESSION)
    return {"accounts": True, "signed_in": False}


@router.get("/api/companies")
async def list_companies(visitor: Member, data: Data) -> list[dict[str, Any]]:
    """This workspace's saved data, newest first, so a colleague's upload can be opened too."""
    return [{"id": i, "name": n, "at": at} for i, n, at in await data.of(visitor.workspace)]
