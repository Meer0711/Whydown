"""Saves the hourly history, conversations, and how each person arranged their overview."""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import Float, Integer, String, Text, delete, func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from whydown.analysis.trends import Hour
from whydown.infrastructure.store import Base

LEASE_SECONDS, AT_ONCE = 1800, 400


class HourRow(Base):
    """One part during one hour. A month of a company with 20 parts is about 15,000 small rows."""

    __tablename__ = "hours"
    workspace: Mapped[str] = mapped_column(String(64), primary_key=True)
    system: Mapped[str] = mapped_column(String(80), primary_key=True)
    at: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    service: Mapped[str] = mapped_column(String(200), primary_key=True)
    requests: Mapped[float | None] = mapped_column(Float)
    failed: Mapped[float | None] = mapped_column(Float)
    latency: Mapped[float | None] = mapped_column(Float)
    minutes: Mapped[float] = mapped_column(Float)


class CollectRow(Base):
    """When a live system is read next, so that several workers never read it twice."""

    __tablename__ = "collecting"
    workspace: Mapped[str] = mapped_column(String(64), primary_key=True)
    next: Mapped[float] = mapped_column(Float)
    done: Mapped[float] = mapped_column(Float, default=0.0)
    problem: Mapped[str] = mapped_column(String(300), default="")


class ChatRow(Base):
    __tablename__ = "chats"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace: Mapped[str] = mapped_column(String(64), index=True)
    user: Mapped[str] = mapped_column(String(32))
    at: Mapped[float] = mapped_column(Float, index=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)


class LayoutRow(Base):
    __tablename__ = "layouts"
    user: Mapped[str] = mapped_column(String(32), primary_key=True)
    body: Mapped[str] = mapped_column(Text)


class SqlHistoryStore:
    def __init__(self, session: async_sessionmaker[AsyncSession]) -> None:
        self._session = session

    # ---- Hours ---------------------------------------------------------------------------

    async def save(self, workspace: str, system: str, rows: Iterable[Hour]) -> None:
        """Reading the same hour again replaces it, unless the new reading saw less of that hour."""
        values = [
            {
                "workspace": workspace,
                "system": system[:80],
                "at": h.at,
                "service": h.service[:200],
                "requests": h.requests,
                "failed": h.failed,
                "latency": h.latency,
                "minutes": h.minutes,
            }
            for h in rows
        ]
        async with self._session.begin() as s:
            kind = sqlite if s.get_bind().dialect.name == "sqlite" else postgresql
            for i in range(0, len(values), AT_ONCE):
                query = kind.insert(HourRow).values(values[i : i + AT_ONCE])
                fresh = {k: query.excluded[k] for k in ("requests", "failed", "latency", "minutes")}
                await s.execute(
                    query.on_conflict_do_update(
                        index_elements=["workspace", "system", "at", "service"],
                        set_=fresh,
                        where=query.excluded.minutes >= HourRow.minutes,
                    )
                )

    async def hours(self, workspace: str, system: str, since: int, part: str | None = None) -> list[Hour]:
        query = select(
            HourRow.at, HourRow.service, HourRow.requests, HourRow.failed, HourRow.latency, HourRow.minutes
        ).where(HourRow.workspace == workspace, HourRow.system == system[:80], HourRow.at >= since)
        if part is not None:
            query = query.where(HourRow.service == part)
        async with self._session() as s:
            return [Hour(*row) for row in (await s.execute(query)).all()]

    async def span(self, workspace: str, system: str) -> tuple[int, int] | None:
        """The first and the last hour that is known."""
        query = select(func.min(HourRow.at), func.max(HourRow.at)).where(
            HourRow.workspace == workspace, HourRow.system == system[:80]
        )
        async with self._session() as s:
            first, last = (await s.execute(query)).one()
        return None if first is None else (first, last)

    # ---- Whose turn it is ----------------------------------------------------------------

    async def ask_now(self, workspace: str) -> None:
        async with self._session.begin() as s:
            await s.merge(CollectRow(workspace=workspace, next=0.0, done=0.0, problem=""))

    async def claim(self, workspace: str, now: float) -> bool:
        """True for exactly one worker. If that worker dies, another may try again after a while."""
        async with self._session.begin() as s:
            kind = sqlite if s.get_bind().dialect.name == "sqlite" else postgresql
            await s.execute(
                kind.insert(CollectRow)
                .values(workspace=workspace, next=0.0, done=0.0, problem="")
                .on_conflict_do_nothing()
            )
            query = (
                update(CollectRow)
                .where(CollectRow.workspace == workspace, CollectRow.next <= now)
                .values(next=now + LEASE_SECONDS)
                .returning(CollectRow.workspace)
            )
            return await s.scalar(query) is not None

    async def collected(self, workspace: str, following: float, problem: str = "") -> None:
        fresh: dict[str, Any] = {"next": following, "problem": problem[:300]}
        if not problem:
            fresh["done"] = time.time()
        async with self._session.begin() as s:
            await s.execute(update(CollectRow).where(CollectRow.workspace == workspace).values(**fresh))

    async def collecting(self, workspace: str) -> dict[str, Any] | None:
        async with self._session() as s:
            row = await s.get(CollectRow, workspace)
        return {"done": row.done or None, "problem": row.problem} if row else None

    # ---- Conversations -------------------------------------------------------------------

    async def chats(self, workspace: str, user: str) -> list[dict[str, Any]]:
        query = select(ChatRow.id, ChatRow.at, ChatRow.title).where(
            ChatRow.workspace == workspace, ChatRow.user == user
        )
        async with self._session() as s:
            found = await s.execute(query.order_by(ChatRow.at.desc()).limit(50))
            return [{"id": r[0], "at": r[1], "title": r[2]} for r in found]

    async def chat(self, chat: str, workspace: str, user: str) -> list[dict[str, Any]] | None:
        """Only for the person who wrote it, not for the rest of the workspace."""
        async with self._session() as s:
            row = await s.get(ChatRow, chat)
        if row is None or (row.workspace, row.user) != (workspace, user):
            return None
        turns: list[dict[str, Any]] = json.loads(row.body)
        return turns

    async def save_chat(
        self, chat: str | None, workspace: str, user: str, title: str, turns: Sequence[dict[str, Any]]
    ) -> str:
        chat = chat or secrets.token_hex(16)
        row = ChatRow(
            id=chat, workspace=workspace, user=user, at=time.time(), title=title[:120], body=json.dumps(list(turns))
        )
        async with self._session.begin() as s:
            await s.merge(row)
        return chat

    async def drop_chat(self, chat: str, workspace: str, user: str) -> bool:
        async with self._session.begin() as s:
            mine = (ChatRow.id == chat, ChatRow.workspace == workspace, ChatRow.user == user)
            return await s.scalar(delete(ChatRow).where(*mine).returning(ChatRow.id)) is not None

    # ---- Layouts -------------------------------------------------------------------------

    async def layout(self, user: str) -> Any:
        async with self._session() as s:
            row = await s.get(LayoutRow, user)
        return json.loads(row.body) if row else None

    async def save_layout(self, user: str, body: Any) -> None:
        async with self._session.begin() as s:
            await s.merge(LayoutRow(user=user, body=json.dumps(body)))

    async def forget(self, hours_before: float, chats_before: float) -> None:
        async with self._session.begin() as s:
            await s.execute(delete(HourRow).where(HourRow.at < int(hours_before)))
            await s.execute(delete(ChatRow).where(ChatRow.at < chats_before))
