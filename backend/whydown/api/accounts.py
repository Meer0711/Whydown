"""Routes for signing in and managing a workspace."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from whydown.accounts import Accounts, Role, Visitor
from whydown.api.visitors import SESSION, Anyone, Member, Owner, accounts, keep_cookie, settings

router = APIRouter(prefix="/api/account")
People = Annotated[Accounts, Depends(accounts)]
Email = Annotated[str, Field(max_length=200)]
Password = Annotated[str, Field(max_length=200)]
RoleName = Literal["viewer", "editor", "owner"]


class LoginRequest(BaseModel):
    email: Email
    password: Password


class JoinRequest(LoginRequest):
    name: str = Field(max_length=60)
    workspace: str = Field(default="", max_length=80)
    code: str = Field(default="", max_length=200)
    invite: str = Field(default="", max_length=100)


class PasswordRequest(BaseModel):
    old: Password
    new: Password


class EmailRequest(BaseModel):
    email: Email


class LinkRequest(BaseModel):
    token: str = Field(max_length=100)


class FreshPasswordRequest(LinkRequest):
    password: Password


class RoleRequest(BaseModel):
    role: RoleName


async def slow_guessing(request: Request) -> None:
    visitor = request.client.host if request.client else "unknown"
    if not await request.app.state.login_limiter.allow(f"login:{visitor}"):
        raise HTTPException(429, "Too many tries. Please wait a minute.", {"Retry-After": "60"})


def device(request: Request) -> str:
    """Enough to recognise your own devices, such as "Safari on Mac". Nothing more is kept."""
    said = request.headers.get("user-agent", "")
    browsers = (("Edg", "Edge"), ("OPR", "Opera"), ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("Safari", "Safari"))
    systems = (
        ("iPhone", "iPhone"),
        ("iPad", "iPad"),
        ("Android", "Android"),
        ("Mac OS", "Mac"),
        ("Windows", "Windows"),
        ("Linux", "Linux"),
    )
    browser = next((name for sign, name in browsers if sign in said), "")
    system = next((name for sign, name in systems if sign in said), "")
    return " on ".join(part for part in (browser, system) if part)


Device = Annotated[str, Depends(device)]


def turned_on(request: Request) -> None:
    if not settings(request).accounts:
        raise HTTPException(404, "Accounts are turned off here.")


Careful = [Depends(turned_on), Depends(slow_guessing)]
On = [Depends(turned_on)]


def _me(visitor: Visitor) -> dict[str, Any]:
    role = visitor.role.name.lower()
    return {"signed_in": True, "name": visitor.name, "role": role, "workspace": visitor.workspace_name}


@router.get("")
async def me(request: Request, visitor: Anyone, people: People) -> dict[str, Any]:
    if not settings(request).accounts:
        return {"accounts": False, "signed_in": False}
    if visitor.user:
        return {"accounts": True, **_me(visitor)}
    code = bool(settings(request).setup_code.get_secret_value())
    return {
        "accounts": True,
        "signed_in": False,
        "setup": await people.needs_setup(),
        "code": code,
        "open": people.open_signup,
        "mail": people.sends_mail,
    }


@router.post("/join", status_code=201, dependencies=Careful)
async def join(
    request: Request, response: Response, body: JoinRequest, people: People, device: Device
) -> dict[str, Any]:
    if body.invite:
        session = await people.join(body.invite, body.name, body.email, body.password, body.workspace, device)
    else:
        session = await people.create_workspace(body.workspace, body.name, body.email, body.password, body.code, device)
    return await _welcome(request, response, people, session)


@router.post("/login", dependencies=Careful)
async def login(
    request: Request, response: Response, body: LoginRequest, people: People, device: Device
) -> dict[str, Any]:
    if not await request.app.state.login_limiter.allow(f"login:{body.email.lower()}"):
        raise HTTPException(429, "Too many tries. Please wait a minute.", {"Retry-After": "60"})
    return await _welcome(request, response, people, await people.login(body.email, body.password, device))


@router.post("/confirm", dependencies=Careful)
async def confirm(
    request: Request, response: Response, body: LinkRequest, people: People, device: Device
) -> dict[str, Any]:
    return await _welcome(request, response, people, await people.confirm(body.token, device))


@router.post("/forgot", status_code=202, dependencies=Careful)
async def forgot(request: Request, body: EmailRequest, people: People) -> dict[str, str]:
    if not people.sends_mail:
        raise HTTPException(409, "This site cannot send email. Ask the person who runs it for a new password.")
    if await request.app.state.login_limiter.allow(f"forgot:{body.email.lower()}"):
        await people.forgot(body.email)
    return {"status": "If this email has an account, a link is on its way."}


@router.post("/reset", dependencies=Careful)
async def reset(
    request: Request, response: Response, body: FreshPasswordRequest, people: People, device: Device
) -> dict[str, Any]:
    return await _welcome(request, response, people, await people.choose_password(body.token, body.password, device))


async def _welcome(request: Request, response: Response, people: Accounts, session: str) -> dict[str, Any]:
    keep_cookie(response, settings(request), SESSION, session)
    visitor = await people.who(session)
    return {"accounts": True, **(_me(visitor) if visitor else {})}


@router.post("/logout", dependencies=On)
async def logout(request: Request, response: Response, people: People) -> dict[str, bool]:
    await people.logout(request.cookies.get(SESSION, ""))
    response.delete_cookie(SESSION)
    return {"accounts": True, "signed_in": False}


@router.post("/password", dependencies=Careful)
async def change_password(
    request: Request, response: Response, body: PasswordRequest, visitor: Member, people: People, device: Device
) -> dict[str, Any]:
    fresh = await people.change_password(visitor, body.old, body.new, device)
    return await _welcome(request, response, people, fresh)


@router.get("/devices", dependencies=On)
async def devices(request: Request, visitor: Member, people: People) -> list[dict[str, Any]]:
    return await people.devices(visitor, request.cookies.get(SESSION, ""))


@router.post("/devices/end", dependencies=On)
async def end_devices(
    request: Request, response: Response, visitor: Member, people: People, device: Device
) -> dict[str, Any]:
    return await _welcome(request, response, people, await people.sign_out_everywhere(visitor, device))


@router.get("/people", dependencies=On)
async def list_people(visitor: Member, people: People) -> list[dict[str, str]]:
    return await people.people(visitor)


@router.post("/invites", status_code=201, dependencies=On)
async def invite(request: Request, body: RoleRequest, visitor: Owner, people: People) -> dict[str, str]:
    code = await people.invite(visitor, Role[body.role.upper()])
    # The part after # never reaches a server, so the invitation does not end up in access logs.
    return {"link": f"{settings(request).public_url.rstrip('/')}/#join-{code}"}


@router.patch("/people/{user_id}", dependencies=On)
async def set_role(user_id: str, body: RoleRequest, visitor: Owner, people: People) -> list[dict[str, str]]:
    await people.set_role(visitor, user_id, Role[body.role.upper()])
    return await people.people(visitor)


@router.delete("/people/{user_id}", dependencies=On)
async def remove(user_id: str, visitor: Owner, people: People) -> list[dict[str, str]]:
    await people.remove(visitor, user_id)
    return await people.people(visitor)


@router.get("/activity", dependencies=On)
async def activity(visitor: Owner, people: People) -> list[dict[str, Any]]:
    return await people.notes(visitor)
