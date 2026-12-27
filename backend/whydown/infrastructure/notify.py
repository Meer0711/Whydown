"""Tells a team in Slack or Microsoft Teams that an answer is ready."""

from __future__ import annotations

import asyncio
import logging

import httpx

from whydown.domain.models import Incident

log = logging.getLogger("whydown")
TRIES = 3


class Notifier:
    """The address is set by whoever runs the server, never by a visitor."""

    def __init__(self, http: httpx.AsyncClient, url: str, public_url: str) -> None:
        self._http, self._url, self._public = http, url, public_url.rstrip("/")

    async def tell(self, incident: Incident) -> None:
        d = incident.diagnosis
        if d is None:
            return
        link = f"{self._public}/#incident-{incident.id}"
        fix = f"Suggested fix: {d.fix.title}." if d.fix else ""
        host = httpx.URL(self._url).host
        body = (
            _slack(d.headline, d.explanation, fix, link)
            if host.endswith("slack.com")
            else _teams(d.headline, d.explanation, fix, link)
        )
        await self._post(body)

    async def hello(self) -> bool:
        """A test message, so a team knows the address works before the first real alarm."""
        words = ("Whydown is connected", "Answers to alarms will show up here.", "", self._public)
        host = httpx.URL(self._url).host
        return await self._post(_slack(*words) if host.endswith("slack.com") else _teams(*words))

    async def _post(self, body: dict[str, object]) -> bool:
        for attempt in range(TRIES):
            try:
                (await self._http.post(self._url, json=body, timeout=10)).raise_for_status()
                return True
            except httpx.HTTPError as error:
                # Never log the address itself: anyone who has it can post to the channel.
                log.warning("could not send the message (%s), try %d", type(error).__name__, attempt + 1)
                await asyncio.sleep(attempt + 0.2)
        return False


def _slack(headline: str, why: str, fix: str, link: str) -> dict[str, object]:
    def safe(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    return {"text": f"*{safe(headline)}*\n{safe(why)}\n{safe(fix)}\n<{link}|See how Whydown worked it out>"}


def _teams(headline: str, why: str, fix: str, link: str) -> dict[str, object]:
    lines = [{"type": "TextBlock", "text": headline, "weight": "Bolder", "size": "Medium", "wrap": True}]
    lines += [{"type": "TextBlock", "text": t, "wrap": True} for t in (why, fix) if t]
    card = {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.4",
        "body": lines,
        "actions": [{"type": "Action.OpenUrl", "title": "See how Whydown worked it out", "url": link}],
    }
    return {
        "type": "message",
        "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}],
    }
