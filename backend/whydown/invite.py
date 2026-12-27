"""Makes a link that lets one new company start its own workspace. For whoever runs the server.

    python -m whydown.invite

Send the link to the company. It works once, for seven days.
"""

from __future__ import annotations

import asyncio

from whydown.accounts import Accounts
from whydown.infrastructure.people import SqlPeopleStore
from whydown.infrastructure.store import SqlIncidentStore
from whydown.settings import Settings


async def main() -> str:
    settings = Settings()
    store = SqlIncidentStore.from_url(settings.database_url)
    try:
        return await Accounts(SqlPeopleStore(store.session), "", site=settings.public_url).invite_company()
    finally:
        await store.close()


if __name__ == "__main__":
    print(asyncio.run(main()))  # noqa: T201
