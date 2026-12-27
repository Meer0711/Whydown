"""Lets whoever runs the server help someone who forgot their password.

    python -m whydown.reset_password someone@company.com

It needs access to the server itself, so it cannot be used through the website.
"""

from __future__ import annotations

import asyncio
import secrets
import sys

from whydown.accounts import Accounts
from whydown.infrastructure.people import SqlPeopleStore
from whydown.infrastructure.store import SqlIncidentStore
from whydown.settings import Settings


async def main(email: str) -> str:
    store = SqlIncidentStore.from_url(Settings().database_url)
    try:
        fresh = secrets.token_urlsafe(12)
        found = await Accounts(SqlPeopleStore(store.session), "").reset(email, fresh)
        return f"New password for {email}: {fresh}\nChange it after signing in." if found else "No such account."
    finally:
        await store.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(asyncio.run(main(sys.argv[1])))  # noqa: T201
