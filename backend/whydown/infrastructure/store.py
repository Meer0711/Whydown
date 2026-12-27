"""Saves incidents. SQLite on a laptop, PostgreSQL in production, same code."""

from __future__ import annotations

import contextlib
import secrets
import time
from collections.abc import Sequence

from sqlalchemy import Float, String, Text, delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from whydown.domain.models import Incident, IncidentStatus


class Base(DeclarativeBase):
    pass


class IncidentRow(Base):
    __tablename__ = "investigations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    updated_at: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    workspace: Mapped[str] = mapped_column(String(64), default="", server_default="", index=True)
    body: Mapped[str] = mapped_column(Text)


class CompanyRow(Base):
    __tablename__ = "companies"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    workspace: Mapped[str] = mapped_column(String(64), default="", server_default="")
    body: Mapped[str] = mapped_column(Text)


class ChangeRow(Base):
    __tablename__ = "changes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    at: Mapped[float] = mapped_column(Float, index=True)
    service: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(Text)
    workspace: Mapped[str] = mapped_column(String(64), default="", server_default="", index=True)


class SqlIncidentStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._session = async_sessionmaker(engine, expire_on_commit=False)

    @classmethod
    def from_url(cls, url: str) -> SqlIncidentStore:
        options = {} if url.startswith("sqlite") else {"pool_size": 10, "max_overflow": 10, "pool_pre_ping": True}
        return cls(create_async_engine(url, **options))

    @property
    def session(self) -> async_sessionmaker[AsyncSession]:
        return self._session

    @property
    def companies(self) -> SqlCompanyStore:
        return SqlCompanyStore(self._session)

    async def create_tables(self) -> None:
        from whydown.infrastructure.upgrades import bring_up_to_date  # it needs the tables defined here

        async with self._engine.begin() as connection:
            if connection.dialect.name == "postgresql":
                # Several copies often start at once. Let one create the tables while the rest wait.
                await connection.execute(text("SELECT pg_advisory_xact_lock(727001)"))
            await connection.run_sync(bring_up_to_date)

    async def close(self) -> None:
        await self._engine.dispose()

    async def add(self, incident: Incident, idempotency_key: str | None) -> Incident:
        """Insert once. Repeating a request with the same key returns the first incident."""
        try:
            async with self._session.begin() as session:
                session.add(
                    IncidentRow(
                        id=incident.id,
                        idempotency_key=idempotency_key,
                        status=incident.status,
                        created_at=incident.created_at,
                        updated_at=incident.updated_at,
                        workspace=incident.workspace,
                        body=incident.model_dump_json(),
                    )
                )
            return incident
        except IntegrityError:
            async with self._session() as session:
                found = await session.scalar(select(IncidentRow).where(IncidentRow.idempotency_key == idempotency_key))
            if found is None:
                raise
            return Incident.model_validate_json(found.body)

    async def get(self, incident_id: str) -> Incident | None:
        async with self._session() as session:
            row = await session.get(IncidentRow, incident_id)
        return Incident.model_validate_json(row.body) if row else None

    async def save(self, incident: Incident) -> None:
        async with self._session.begin() as session:
            row = await session.get(IncidentRow, incident.id)
            if row is None:
                raise LookupError(incident.id)
            row.status, row.body = incident.status, incident.model_dump_json()
            row.updated_at = incident.updated_at

    async def unfinished(self, idle_since: float, limit: int) -> Sequence[str]:
        waiting = (IncidentStatus.QUEUED, IncidentStatus.INVESTIGATING)
        query = (
            select(IncidentRow.id)
            .where(IncidentRow.status.in_(waiting), IncidentRow.updated_at < idle_since)
            .order_by(IncidentRow.created_at)
            .limit(limit)
        )
        async with self._session() as session:
            return list(await session.scalars(query))

    async def forget(self, created_before: float) -> int:
        async with self._session.begin() as session:
            gone = await session.scalars(
                delete(IncidentRow).where(IncidentRow.created_at < created_before).returning(IncidentRow.id)
            )
            return len(list(gone))


class SqlCompanyStore:
    def __init__(self, session: async_sessionmaker[AsyncSession]) -> None:
        self._session = session

    async def keep(self, name: str, body: str, workspace: str) -> str:
        """The random id cannot be guessed. With accounts on, the workspace is checked as well."""
        company_id = secrets.token_hex(16)
        async with self._session.begin() as session:
            session.add(CompanyRow(id=company_id, name=name, created_at=time.time(), workspace=workspace, body=body))
        return company_id

    async def keep_as(self, company_id: str, name: str, body: str, workspace: str) -> None:
        row = CompanyRow(id=company_id, name=name, created_at=time.time(), workspace=workspace, body=body)
        with contextlib.suppress(IntegrityError):  # two visitors opened the same example at once
            async with self._session.begin() as session:
                session.add(row)

    async def open(self, company_id: str) -> str | None:
        async with self._session() as session:
            row = await session.get(CompanyRow, company_id)
        return row.body if row else None

    async def owner(self, company_id: str) -> str | None:
        async with self._session() as session:
            found: str | None = await session.scalar(select(CompanyRow.workspace).where(CompanyRow.id == company_id))
        return found

    async def of(self, workspace: str) -> Sequence[tuple[str, str, float]]:
        """The saved data of one workspace, newest first, without the measurements."""
        query = select(CompanyRow.id, CompanyRow.name, CompanyRow.created_at).where(CompanyRow.workspace == workspace)
        async with self._session() as session:
            return [(r[0], r[1], r[2]) for r in await session.execute(query.order_by(CompanyRow.created_at.desc()))]

    async def count(self, workspace: str) -> int:
        async with self._session() as session:
            query = select(func.count()).select_from(CompanyRow).where(CompanyRow.workspace == workspace)
            return await session.scalar(query) or 0

    async def remove(self, company_id: str) -> None:
        async with self._session.begin() as session:
            await session.execute(delete(CompanyRow).where(CompanyRow.id == company_id))

    async def version(self, company_id: str) -> int | None:
        async with self._session() as session:
            found: int | None = await session.scalar(select(CompanyRow.version).where(CompanyRow.id == company_id))
        return found

    async def replace(self, company_id: str, body: str) -> None:
        async with self._session.begin() as session:
            row = await session.get(CompanyRow, company_id)
            if row:
                row.body, row.version = body, row.version + 1

    async def note_change(self, at: float, service: str, kind: str, summary: str, workspace: str = "") -> None:
        row = ChangeRow(
            id=secrets.token_hex(16), at=at, service=service, kind=kind, summary=summary, workspace=workspace
        )
        async with self._session.begin() as session:
            session.add(row)

    async def changes_since(self, at: float, workspace: str = "") -> Sequence[tuple[float, str, str, str]]:
        query = (
            select(ChangeRow)
            .where(ChangeRow.at >= at, ChangeRow.workspace == workspace)
            .order_by(ChangeRow.at)
            .limit(500)
        )
        async with self._session() as session:
            return [(r.at, r.service, r.kind, r.summary) for r in await session.scalars(query)]

    async def forget(self, created_before: float) -> int:
        async with self._session.begin() as session:
            gone = await session.scalars(
                delete(CompanyRow).where(CompanyRow.created_at < created_before).returning(CompanyRow.id)
            )
            await session.execute(delete(ChangeRow).where(ChangeRow.at < created_before))
            return len(list(gone))
