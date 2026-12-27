"""Brings a database from any earlier version up to date, one numbered step at a time.

Each step runs once, inside one transaction: it either finishes completely or leaves everything as
it was. To change a table later, add a step at the end. Never edit a step that was released.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from sqlalchemy import Connection, Float, inspect, text
from sqlalchemy.orm import Mapped, mapped_column

from whydown.infrastructure import people  # noqa: F401  so that every table is known before they are made
from whydown.infrastructure.store import Base


class NewerDatabase(RuntimeError):
    def __init__(self, found: int) -> None:
        super().__init__(
            f"This database was used by a newer Whydown (step {found}). Start that version, or restore a backup."
        )


class UpgradeRow(Base):
    __tablename__ = "upgrades"
    step: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    at: Mapped[float] = mapped_column(Float)


def _columns(connection: Connection, table: str) -> set[str]:
    return {c["name"] for c in inspect(connection).get_columns(table)}


def _add(connection: Connection, table: str, column: str, kind: str) -> bool:
    if column in _columns(connection, table):
        return False
    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {kind}"))
    return True


def _companies_belong_to_a_workspace(connection: Connection) -> None:
    _add(connection, "companies", "workspace", "VARCHAR(64) NOT NULL DEFAULT ''")


def _everything_belongs_to_a_workspace(connection: Connection) -> None:
    _add(connection, "changes", "workspace", "VARCHAR(64) NOT NULL DEFAULT ''")
    if _add(connection, "investigations", "workspace", "VARCHAR(64) NOT NULL DEFAULT ''"):
        for key, body in connection.execute(text("SELECT id, body FROM investigations")).all():
            if owner := json.loads(body).get("workspace"):
                connection.execute(
                    text("UPDATE investigations SET workspace = :w WHERE id = :i"), {"w": owner, "i": key}
                )


def _people_confirm_their_email(connection: Connection) -> None:
    # Everyone who already had an account keeps it.
    _add(connection, "users", "confirmed", "BOOLEAN NOT NULL DEFAULT TRUE")
    _add(connection, "users", "created_at", "FLOAT NOT NULL DEFAULT 0")
    _add(connection, "sessions", "at", "FLOAT NOT NULL DEFAULT 0")
    _add(connection, "sessions", "device", "VARCHAR(80) NOT NULL DEFAULT ''")


STEPS: tuple[Callable[[Connection], None], ...] = (
    _companies_belong_to_a_workspace,
    _everything_belongs_to_a_workspace,
    _people_confirm_their_email,
)


def bring_up_to_date(connection: Connection) -> None:
    import time

    old = inspect(connection).has_table("investigations")
    Base.metadata.create_all(connection, checkfirst=True) if not old else _make_new_tables(connection)
    done = set(connection.scalars(text("SELECT step FROM upgrades")))
    if done and max(done) > len(STEPS):
        raise NewerDatabase(max(done))
    for number, step in enumerate(STEPS, 1):
        if number not in done:
            step(connection)
            connection.execute(text("INSERT INTO upgrades (step, at) VALUES (:s, :a)"), {"s": number, "a": time.time()})


def _make_new_tables(connection: Connection) -> None:
    """Only whole tables that are missing. Changes to tables that exist belong in a step."""
    known = set(inspect(connection).get_table_names())
    Base.metadata.create_all(connection, tables=[t for t in Base.metadata.sorted_tables if t.name not in known])
