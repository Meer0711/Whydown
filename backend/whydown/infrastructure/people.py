"""Saves people, sessions, and what was learned from past problems."""

from __future__ import annotations

import csv
import io
import secrets
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any

from sqlalchemy import Float, ForeignKey, String, Text, delete, func, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from whydown.accounts import User
from whydown.domain.models import Memory
from whydown.infrastructure.history import ChatRow, CollectRow, HourRow, LayoutRow
from whydown.infrastructure.store import Base, ChangeRow, CompanyRow, IncidentRow


class WorkspaceRow(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[float] = mapped_column(Float)


class UserRow(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    password: Mapped[str] = mapped_column(String(200))
    role: Mapped[int] = mapped_column()
    confirmed: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")


class SessionRow(Base):
    __tablename__ = "sessions"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    user: Mapped[str] = mapped_column(String(32), index=True)
    until: Mapped[float] = mapped_column(Float)
    at: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    device: Mapped[str] = mapped_column(String(80), default="", server_default="")


class TokenRow(Base):
    """A link sent by email. It works once and not for long."""

    __tablename__ = "tokens"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    user: Mapped[str] = mapped_column(String(32), index=True)
    purpose: Mapped[str] = mapped_column(String(10))
    until: Mapped[float] = mapped_column(Float)


class LiveRow(Base):
    """A company's own monitoring connection. The body is locked with the server's secret key."""

    __tablename__ = "live"
    workspace: Mapped[str] = mapped_column(String(64), primary_key=True)
    body: Mapped[str] = mapped_column(Text)
    push_key: Mapped[str] = mapped_column(String(64), index=True)
    at: Mapped[float] = mapped_column(Float)


class FeedbackRow(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    at: Mapped[float] = mapped_column(Float, index=True)
    workspace: Mapped[str] = mapped_column(String(64), index=True)
    who: Mapped[str] = mapped_column(String(200))
    stars: Mapped[int | None] = mapped_column()
    text: Mapped[str] = mapped_column(Text)
    page: Mapped[str] = mapped_column(String(40))


class InviteRow(Base):
    __tablename__ = "invites"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace: Mapped[str] = mapped_column(String(64))
    role: Mapped[int] = mapped_column()
    until: Mapped[float] = mapped_column(Float)


class NoteRow(Base):
    __tablename__ = "audit"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace: Mapped[str] = mapped_column(String(64), index=True)
    at: Mapped[float] = mapped_column(Float)
    who: Mapped[str] = mapped_column(String(60))
    what: Mapped[str] = mapped_column(Text)


class MemoryRow(Base):
    __tablename__ = "memories"
    incident: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace: Mapped[str] = mapped_column(String(64), index=True)
    at: Mapped[float] = mapped_column(Float, index=True)
    body: Mapped[str] = mapped_column(Text)


class SqlPeopleStore:
    def __init__(self, session: async_sessionmaker[AsyncSession]) -> None:
        self._session = session

    async def workspaces(self) -> int:
        async with self._session() as s:
            return await s.scalar(select(func.count()).select_from(WorkspaceRow)) or 0

    async def first_workspace(self) -> str | None:
        async with self._session() as s:
            found: str | None = await s.scalar(select(WorkspaceRow.id).order_by(WorkspaceRow.created_at).limit(1))
        return found

    async def add_workspace(self, name: str) -> str:
        workspace = secrets.token_hex(16)
        async with self._session.begin() as s:
            s.add(WorkspaceRow(id=workspace, name=name[:80], created_at=time.time()))
        return workspace

    async def add_user(self, user: User) -> bool:
        try:
            async with self._session.begin() as s:
                s.add(
                    UserRow(
                        id=user.id,
                        workspace=user.workspace,
                        name=user.name,
                        email=user.email,
                        password=user.password,
                        role=user.role,
                        confirmed=user.confirmed,
                        created_at=time.time(),
                    )
                )
            return True
        except IntegrityError:
            return False

    async def by_email(self, email: str) -> User | None:
        async with self._session() as s:
            row = await s.scalar(select(UserRow).where(UserRow.email == email))
        return _user(row) if row else None

    async def by_id(self, user: str) -> User | None:
        async with self._session() as s:
            row = await s.get(UserRow, user)
        return _user(row) if row else None

    async def by_session(self, key: str, now: float) -> User | None:
        query = (
            select(UserRow, WorkspaceRow.name)
            .join(SessionRow, SessionRow.user == UserRow.id)
            .join(WorkspaceRow, WorkspaceRow.id == UserRow.workspace)
            .where(SessionRow.key == key, SessionRow.until > now)
        )
        async with self._session() as s:
            found = (await s.execute(query)).first()
        return _user(found[0], found[1]) if found else None

    async def members(self, workspace: str) -> Sequence[User]:
        async with self._session() as s:
            rows = await s.scalars(select(UserRow).where(UserRow.workspace == workspace).order_by(UserRow.name))
            return [_user(r) for r in rows]

    async def save_user(self, user: User) -> None:
        async with self._session.begin() as s:
            await s.execute(
                update(UserRow)
                .where(UserRow.id == user.id)
                .values(password=user.password, role=user.role, confirmed=user.confirmed)
            )

    async def remove_user(self, user: str) -> None:
        async with self._session.begin() as s:
            await s.execute(delete(SessionRow).where(SessionRow.user == user))
            await s.execute(delete(TokenRow).where(TokenRow.user == user))
            await s.execute(delete(LayoutRow).where(LayoutRow.user == user))
            await s.execute(delete(ChatRow).where(ChatRow.user == user))
            await s.execute(delete(UserRow).where(UserRow.id == user))

    async def add_session(self, key: str, user: str, until: float, device: str = "") -> None:
        async with self._session.begin() as s:
            s.add(SessionRow(key=key, user=user, until=until, at=time.time(), device=device[:80]))

    async def sessions(self, user: str) -> Sequence[tuple[str, float, str]]:
        query = select(SessionRow).where(SessionRow.user == user, SessionRow.until > time.time())
        async with self._session() as s:
            return [(r.key, r.at, r.device) for r in await s.scalars(query.order_by(SessionRow.at.desc()))]

    async def add_token(self, key: str, user: str, purpose: str, until: float) -> None:
        """A new link replaces the earlier one."""
        async with self._session.begin() as s:
            await s.execute(delete(TokenRow).where(TokenRow.user == user, TokenRow.purpose == purpose))
            s.add(TokenRow(key=key, user=user, purpose=purpose, until=until))

    async def take_token(self, key: str, purpose: str, now: float) -> str | None:
        query = (
            delete(TokenRow)
            .where(TokenRow.key == key, TokenRow.purpose == purpose, TokenRow.until > now)
            .returning(TokenRow.user)
        )
        async with self._session.begin() as s:
            found: str | None = await s.scalar(query)
        return found

    async def end_sessions(self, *, key: str | None = None, user: str | None = None) -> None:
        async with self._session.begin() as s:
            await s.execute(delete(SessionRow).where(SessionRow.key == key if key else SessionRow.user == user))

    async def add_invite(self, key: str, workspace: str, role: int, until: float) -> None:
        async with self._session.begin() as s:
            s.add(InviteRow(key=key, workspace=workspace, role=role, until=until))

    async def take_invite(self, key: str, now: float) -> tuple[str, int] | None:
        """Deleting and reading in one statement means an invitation can never be used twice."""
        query = (
            delete(InviteRow)
            .where(InviteRow.key == key, InviteRow.until > now)
            .returning(InviteRow.workspace, InviteRow.role)
        )
        async with self._session.begin() as s:
            found = (await s.execute(query)).first()
        return (found[0], found[1]) if found else None

    async def note(self, workspace: str, who: str, what: str) -> None:
        async with self._session.begin() as s:
            s.add(NoteRow(id=secrets.token_hex(16), workspace=workspace, at=time.time(), who=who, what=what))

    async def notes(self, workspace: str, limit: int) -> Sequence[tuple[float, str, str]]:
        query = select(NoteRow).where(NoteRow.workspace == workspace).order_by(NoteRow.at.desc()).limit(limit)
        async with self._session() as s:
            return [(r.at, r.who, r.what) for r in await s.scalars(query)]


class SqlExtrasStore:
    """Live connections, feedback, and everything needed to hand over or erase a whole workspace."""

    def __init__(self, session: async_sessionmaker[AsyncSession]) -> None:
        self._session = session

    async def live(self, workspace: str) -> tuple[str, float] | None:
        async with self._session() as s:
            row = await s.get(LiveRow, workspace)
        return (row.body, row.at) if row else None

    async def save_live(self, workspace: str, body: str, push_key: str) -> None:
        async with self._session.begin() as s:
            await s.merge(LiveRow(workspace=workspace, body=body, push_key=push_key, at=time.time()))

    async def drop_live(self, workspace: str) -> None:
        async with self._session.begin() as s:
            await s.execute(delete(LiveRow).where(LiveRow.workspace == workspace))

    async def connected(self) -> list[str]:
        async with self._session() as s:
            return list(await s.scalars(select(LiveRow.workspace)))

    async def live_by_key(self, push_key: str) -> str | None:
        async with self._session() as s:
            found: str | None = await s.scalar(select(LiveRow.workspace).where(LiveRow.push_key == push_key))
        return found

    async def add_feedback(self, workspace: str, who: str, stars: int | None, text: str, page: str) -> None:
        row = FeedbackRow(
            id=secrets.token_hex(16), at=time.time(), workspace=workspace, who=who, stars=stars, text=text, page=page
        )
        async with self._session.begin() as s:
            s.add(row)

    async def feedback(self, limit: int = 200) -> list[dict[str, Any]]:
        async with self._session() as s:
            rows = await s.scalars(select(FeedbackRow).order_by(FeedbackRow.at.desc()).limit(limit))
            return [{"at": r.at, "who": r.who, "stars": r.stars, "text": r.text, "page": r.page} for r in rows]

    async def everything(self, workspace: str) -> AsyncIterator[tuple[str, str]]:
        """Each saved item as a file name and its JSON, one at a time so a big workspace fits in memory."""
        async with self._session() as s:
            for row in (CompanyRow, IncidentRow):
                folder = "data" if row is CompanyRow else "investigations"
                keys = list(await s.scalars(select(row.id).where(row.workspace == workspace)))
                for key in keys:
                    body = await s.scalar(select(row.body).where(row.id == key))
                    if body:
                        yield f"{folder}/{key}.json", body
            memories = await s.scalars(select(MemoryRow.body).where(MemoryRow.workspace == workspace))
            yield "history.json", f"[{','.join(memories)}]"
            chats = await s.scalars(select(ChatRow.body).where(ChatRow.workspace == workspace))
            yield "conversations.json", f"[{','.join(chats)}]"
            columns = (HourRow.system, HourRow.at, HourRow.service, HourRow.requests, HourRow.failed, HourRow.latency)
            hours = await s.execute(select(*columns).where(HourRow.workspace == workspace).order_by(HourRow.at))
            table = io.StringIO()
            lines = csv.writer(table)
            lines.writerow(["system", "hour_began", "service", "requests", "failed", "latency_ms"])
            lines.writerows(hours.all())
            yield "hours.csv", table.getvalue()

    async def erase(self, workspace: str) -> None:
        """All of it, in one step. Backups are the only place it remains, until they are replaced."""
        async with self._session.begin() as s:
            members = select(UserRow.id).where(UserRow.workspace == workspace)
            for mine in (SessionRow, TokenRow):
                await s.execute(delete(mine).where(mine.user.in_(members)))
            await s.execute(delete(LayoutRow).where(LayoutRow.user.in_(members)))
            for row in (
                UserRow,
                InviteRow,
                NoteRow,
                MemoryRow,
                LiveRow,
                FeedbackRow,
                CompanyRow,
                IncidentRow,
                ChangeRow,
                HourRow,
                CollectRow,
                ChatRow,
            ):
                await s.execute(delete(row).where(row.workspace == workspace))
            await s.execute(delete(WorkspaceRow).where(WorkspaceRow.id == workspace))

    async def forget_unconfirmed(self, created_before: float) -> None:
        """Someone started to sign up and never opened the email."""
        async with self._session() as s:
            query = select(UserRow.id, UserRow.workspace).where(
                UserRow.confirmed.is_(False), UserRow.created_at < created_before
            )
            found = (await s.execute(query)).all()
        for user, workspace in found:
            async with self._session() as s:
                count = await s.scalar(select(func.count()).select_from(UserRow).where(UserRow.workspace == workspace))
            if count == 1:
                await self.erase(workspace)
            else:
                await SqlPeopleStore(self._session).remove_user(user)


class SqlMemoryStore:
    """What was found before and whether it was right. Kept longer than the measurements."""

    def __init__(self, session: async_sessionmaker[AsyncSession]) -> None:
        self._session = session

    async def remember(self, workspace: str, memory: Memory) -> None:
        async with self._session.begin() as s:
            row = MemoryRow(incident=memory.incident, workspace=workspace, at=memory.at, body=memory.model_dump_json())
            await s.merge(row)

    async def recall(self, incident: str) -> Memory | None:
        async with self._session() as s:
            row = await s.get(MemoryRow, incident)
        return Memory.model_validate_json(row.body) if row else None

    async def past(self, workspace: str, limit: int = 100) -> list[Memory]:
        query = select(MemoryRow.body).where(MemoryRow.workspace == workspace).order_by(MemoryRow.at.desc())
        async with self._session() as s:
            return [Memory.model_validate_json(b) for b in await s.scalars(query.limit(limit))]

    async def forget(self, created_before: float) -> None:
        async with self._session.begin() as s:
            await s.execute(delete(MemoryRow).where(MemoryRow.at < created_before))
            await s.execute(delete(NoteRow).where(NoteRow.at < created_before))
            await s.execute(delete(SessionRow).where(SessionRow.until < time.time()))
            await s.execute(delete(InviteRow).where(InviteRow.until < time.time()))
            await s.execute(delete(TokenRow).where(TokenRow.until < time.time()))


def _user(row: UserRow, workspace_name: str = "") -> User:
    return User(row.id, row.workspace, row.name, row.email, row.password, row.role, workspace_name, row.confirmed)
