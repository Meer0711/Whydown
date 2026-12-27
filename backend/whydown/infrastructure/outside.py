"""A web client that only reaches public addresses, for connections that customers type in.

A company enters the address of its own monitoring. Without care, someone could enter an address
inside our network and read things that are not theirs. So every name is looked up here, each
address must be public, and the connection goes to exactly the address that was checked.
"""

from __future__ import annotations

import ssl
from collections.abc import Iterable
from typing import Any

import httpcore
import httpx

from whydown.sitecheck import NotAllowed, Resolver, is_public, look_up


class _PublicOnly(httpcore.AsyncNetworkBackend):
    def __init__(self, resolve: Resolver) -> None:
        self._real, self._resolve = httpcore.AnyIOBackend(), resolve

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109  the interface of httpcore
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            found = await self._resolve(host, port)
        except OSError as error:
            raise httpcore.ConnectError("no server under this name") from error
        if not found or not all(is_public(ip) for ip in found):
            raise httpcore.ConnectError("not a public address")
        return await self._real.connect_tcp(found[0], port, timeout, local_address, socket_options)

    async def connect_unix_socket(self, *_: Any, **__: Any) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("not a public address")

    async def sleep(self, seconds: float) -> None:
        await self._real.sleep(seconds)


def public_client(resolve: Resolver = look_up, trust: ssl.SSLContext | None = None) -> httpx.AsyncClient:
    context = trust or ssl.create_default_context()
    transport = httpx.AsyncHTTPTransport(verify=context, trust_env=False)
    transport._pool = httpcore.AsyncConnectionPool(  # httpx has no public way to set this
        ssl_context=context, network_backend=_PublicOnly(resolve), max_connections=40, max_keepalive_connections=0
    )
    return httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False, timeout=20)


def check_address(address: str, what: str) -> str:
    """Only encrypted addresses without a hidden user name. The network check happens on every connection."""
    try:
        url = httpx.URL(address.strip())
    except httpx.InvalidURL as error:
        raise NotAllowed(f"The {what} address does not look right.") from error
    if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
        raise NotAllowed(f"The {what} address must start with https:// and hold no password or question mark.")
    return str(url).rstrip("/")
