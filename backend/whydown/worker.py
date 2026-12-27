"""A worker with no web server: `python -m whydown.worker`. Start as many as the load needs."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

from whydown.api.app import build_service, worker_name
from whydown.settings import Settings


async def main() -> None:
    settings = Settings()
    if not settings.redis_url:
        raise SystemExit("Separate workers need WHYDOWN_REDIS_URL.")
    async with build_service(settings) as parts:
        collecting = asyncio.create_task(parts.collector.work())
        task = asyncio.create_task(parts.service.work(worker_name(), settings.worker_slots))
        for name in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError):  # Windows handles Ctrl+C by itself
                asyncio.get_running_loop().add_signal_handler(name, task.cancel)
        with contextlib.suppress(asyncio.CancelledError):
            await task
        collecting.cancel()
        await asyncio.gather(collecting, return_exceptions=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
