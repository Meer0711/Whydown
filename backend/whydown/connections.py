"""Each company connects its own monitoring. Its address and key are locked away, and only its own people use them."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field, SecretStr

from whydown.domain.models import Incident
from whydown.infrastructure.notify import Notifier
from whydown.infrastructure.outside import check_address
from whydown.sitecheck import NotAllowed
from whydown.telemetry.live import DEFAULT_QUERIES, LiveConfig
from whydown.vault import CannotOpen, Vault

# Only the message services themselves, so this cannot be used to send things to anyone else.
CHANNELS = (".slack.com", ".webhook.office.com", ".logic.azure.com", ".api.powerplatform.com")
Source = tuple[httpx.AsyncClient, LiveConfig]


class LiveRequest(BaseModel):
    """What the owner of a workspace fills in."""

    name: str = Field(default="Live system", min_length=1, max_length=60)
    prometheus_url: str = Field(min_length=8, max_length=300)
    loki_url: str = Field(default="", max_length=300)
    token: str | None = Field(default=None, max_length=4000)  # None keeps the saved one
    service_label: str = Field(default="service_name", max_length=60, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    queries: dict[str, str] = Field(default={}, max_length=8)
    notify_url: str | None = Field(default=None, max_length=1000)


class ExtrasStore(Protocol):
    async def live(self, workspace: str) -> tuple[str, float] | None: ...
    async def save_live(self, workspace: str, body: str, push_key: str) -> None: ...
    async def drop_live(self, workspace: str) -> None: ...
    async def live_by_key(self, push_key: str) -> str | None: ...


class SwitchedOff(NotAllowed):
    def __init__(self) -> None:
        super().__init__("Live connections are switched off here. The person who runs this site can turn them on.")


class Connections:
    def __init__(
        self,
        store: ExtrasStore,
        vault: Vault | None,
        http: httpx.AsyncClient,
        outside: httpx.AsyncClient,
        shared: LiveConfig | None,
        public_url: str,
    ) -> None:
        self._store, self._vault, self._http, self._outside = store, vault, http, outside
        self.shared, self._public = shared, public_url

    @property
    def possible(self) -> bool:
        return self._vault is not None

    async def source(self, workspace: str, owns_shared: bool) -> Source | None:
        """Where this workspace's live data comes from: its own connection, or the one in the server's settings."""
        saved = await self._saved(workspace)
        if saved:
            return self._outside, _config(saved)
        return (self._http, self.shared) if self.shared and owns_shared else None

    async def about(self, workspace: str) -> dict[str, Any]:
        """What may be shown again. The key and the channel address never leave the server."""
        saved = await self._saved(workspace)
        if not saved:
            return {"possible": self.possible, "connected": False}
        kept = ("name", "prometheus_url", "loki_url", "service_label", "queries")
        return {
            "possible": True,
            "connected": True,
            **{k: saved[k] for k in kept},
            "has_token": bool(saved["token"]),
            "has_channel": bool(saved["notify_url"]),
        }

    async def save(self, workspace: str, wanted: LiveRequest) -> str | None:
        """Returns a new access key the first time. It is shown once and kept only as a hash."""
        if self._vault is None:
            raise SwitchedOff
        before = await self._saved(workspace)
        unknown = set(wanted.queries) - {
            "requests",
            "errors",
            "latency",
            "cpu",
            "memory",
            "connections",
            "disk",
            "backlog",
        }
        if unknown:
            raise NotAllowed(f"I do not know the measurement “{sorted(unknown)[0][:30]}”.")
        if any(len(q) > 2000 for q in wanted.queries.values()):
            raise NotAllowed("That query is too long.")
        address = check_address(wanted.prometheus_url, "Prometheus")
        token = wanted.token
        if token is None and before:
            # A saved key may only go where it was entered for, or a new address could be used to steal it.
            same = urls(before) == (address, wanted.loki_url and check_address(wanted.loki_url, "Loki"))
            if before["token"] and not same:
                raise NotAllowed("The address changed, so please enter the access key again.")
            token = before["token"]
        channel = wanted.notify_url
        if channel is None:
            channel = before["notify_url"] if before else ""
        body: dict[str, Any] = {
            "name": wanted.name.strip() or "Live system",
            "prometheus_url": address,
            "loki_url": check_address(wanted.loki_url, "Loki") if wanted.loki_url else "",
            "token": token or "",
            "service_label": wanted.service_label,
            "queries": {k: v.strip() for k, v in wanted.queries.items() if v.strip()},
            "notify_url": _channel(channel) if channel else "",
            "push_key": before["push_key"] if before else "",
        }
        fresh = None
        if not body["push_key"]:
            fresh = f"wd_{secrets.token_urlsafe(24)}"
            body["push_key"] = _hash(fresh)
        await self._store.save_live(workspace, self._vault.lock(json.dumps(body)), body["push_key"])
        return fresh

    async def new_key(self, workspace: str) -> str:
        """The old key stops working at once."""
        saved = await self._saved(workspace)
        if not saved or self._vault is None:
            raise NotAllowed("Connect your monitoring first.")
        fresh = f"wd_{secrets.token_urlsafe(24)}"
        saved["push_key"] = _hash(fresh)
        await self._store.save_live(workspace, self._vault.lock(json.dumps(saved)), saved["push_key"])
        return fresh

    async def drop(self, workspace: str) -> None:
        await self._store.drop_live(workspace)

    async def workspace_of(self, key: str) -> str | None:
        return await self._store.live_by_key(_hash(key)) if re.fullmatch(r"wd_[\w-]{20,60}", key) else None

    async def config_to_test(self, workspace: str, wanted: LiveRequest) -> Source:
        before = await self._saved(workspace)
        address, loki = check_address(wanted.prometheus_url, "Prometheus"), wanted.loki_url
        token = wanted.token
        if token is None and before and urls(before) == (address, loki and check_address(loki, "Loki")):
            token = before["token"]
        body = wanted.model_dump() | {"prometheus_url": address, "token": token or ""}
        if loki:
            body["loki_url"] = check_address(loki, "Loki")
        return self._outside, _config(body)

    async def tell_team(self, incident: Incident) -> None:
        saved = await self._saved(incident.workspace) if incident.workspace else None
        if saved and saved["notify_url"]:
            await Notifier(self._outside, saved["notify_url"], self._public).tell(incident)

    async def try_channel(self, workspace: str) -> bool:
        saved = await self._saved(workspace)
        if not saved or not saved["notify_url"]:
            raise NotAllowed("Save a Slack or Teams address first.")
        return await Notifier(self._outside, saved["notify_url"], self._public).hello()

    async def _saved(self, workspace: str) -> dict[str, Any] | None:
        row = await self._store.live(workspace) if self._vault and workspace else None
        if row is None or self._vault is None:
            return None
        try:
            found: dict[str, Any] = json.loads(self._vault.open(row[0]))
        except CannotOpen:
            return None  # the server's secret key was changed, so the company connects again
        return found


class LiveViews:
    """The live overview is read again only when it is a little old, and never twice at the same time."""

    def __init__(self, fresh_seconds: float = 15, keep: int = 50) -> None:
        self._fresh, self._keep = fresh_seconds, keep
        self._views: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def get(self, workspace: str, read: Any) -> Any:
        lock = self._locks.setdefault(workspace, asyncio.Lock())
        async with lock:
            at, view = self._views.get(workspace, (0.0, None))
            if view is None or time.monotonic() - at > self._fresh:
                view = await read()
                self._views[workspace] = (time.monotonic(), view)
            while len(self._views) > self._keep:
                gone = min(self._views, key=lambda w: self._views[w][0])
                self._views.pop(gone)
                self._locks.pop(gone, None)
        return view

    def forget(self, workspace: str) -> None:
        self._views.pop(workspace, None)


def urls(saved: dict[str, Any]) -> tuple[str, str]:
    return saved["prometheus_url"], saved["loki_url"]


def _config(saved: dict[str, Any]) -> LiveConfig:
    label = saved["service_label"]
    queries = {k: q.replace("service_name", label) for k, q in DEFAULT_QUERIES.items()} | saved["queries"]
    plain = LiveConfig(prometheus_url=saved["prometheus_url"])
    return LiveConfig(
        name=saved["name"],
        prometheus_url=saved["prometheus_url"],
        loki_url=saved["loki_url"] or None,
        token=SecretStr(saved["token"]) if saved["token"] else None,
        service_label=label,
        queries=queries,
        log_query=plain.log_query.replace("service_name", label),
    )


def _channel(address: str) -> str:
    url = check_channel(address)
    if not any(httpx.URL(url).host.endswith(end) for end in CHANNELS):
        raise NotAllowed("That is not a Slack or Microsoft Teams webhook address.")
    return url


def check_channel(address: str) -> str:
    """Teams addresses carry their own key after a question mark, so that is allowed here."""
    try:
        url = httpx.URL(address.strip())
    except httpx.InvalidURL as error:
        raise NotAllowed("That is not a Slack or Microsoft Teams webhook address.") from error
    if url.scheme != "https" or url.userinfo or url.port not in (None, 443):
        raise NotAllowed("That is not a Slack or Microsoft Teams webhook address.")
    return str(url)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()
