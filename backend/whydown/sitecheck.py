"""Checks one website the way a visitor's browser would, and says in plain words what is wrong.

A server that opens any address it is given can be tricked into reading a company's private
network. So the name is looked up once, every address behind it must be public, and the connection
goes to exactly that address. Each redirect goes through the same checks.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import re
import socket
import ssl
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

MAX_REDIRECTS, WAIT_SECONDS, SLOW_SECONDS = 5, 8.0, 3.0
TOTAL_SECONDS, MAX_AT_ONCE = 20.0, 5
Resolver = Callable[[str, int], Awaitable[list[str]]]


class _Bad(Exception):
    """A check that failed. The message is shown to the person."""


class NotAllowed(ValueError): ...


class Busy(RuntimeError): ...


_running = asyncio.Semaphore(MAX_AT_ONCE)


async def look_up(host: str, port: int) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(entry[4][0]) for entry in found))


async def check_site(
    address: str, resolve: Resolver = look_up, trust: ssl.SSLContext | None = None, any_port: bool = False
) -> dict[str, Any]:
    """One overall time limit, and only a few checks at once, so slow sites cannot tie up the server."""
    if _running.locked():
        raise Busy
    async with _running:
        try:
            async with asyncio.timeout(TOTAL_SECONDS):
                return await _check(address, resolve, trust, any_port)
        except TimeoutError:
            slow = {"name": "Speed", "ok": False, "plain": f"The site took longer than {TOTAL_SECONDS:.0f} seconds."}
            return _result(address.strip()[:80], [slow], None)


async def _check(address: str, resolve: Resolver, trust: ssl.SSLContext | None, any_port: bool) -> dict[str, Any]:
    url = address.strip() if "://" in address else f"https://{address.strip()}"
    checks: list[dict[str, Any]] = []

    def note(name: str, ok: bool | None, plain: str) -> None:
        if not any(c["name"] == name for c in checks):
            checks.append({"name": name, "ok": ok, "plain": plain})

    started = time.perf_counter()
    seen, status, host = 0, 0, ""
    try:
        while True:
            host, port, secure, target = _parts(url, any_port)
            ip = await _public_address(host, port, resolve)
            note("Address", True, "The name leads to a server.")
            status, headers, days = await _visit(host, port, ip, secure, target, trust)
            note("Connection", True, "The server picks up.")
            if days is not None:
                soon = days <= 21
                note(
                    "Security certificate",
                    not soon,
                    f"The certificate runs out in {days} days. Renew it soon."
                    if soon
                    else f"Valid for another {days} days.",
                )
            if status not in (301, 302, 303, 307, 308) or "location" not in headers:
                break
            seen += 1
            if seen > MAX_REDIRECTS:
                raise _Bad("The site keeps sending visitors in circles.")
            url = urljoin(url, headers["location"])
        if not secure:
            note("Security certificate", False, "The site does not protect visitors with a secure connection.")
    except _Bad as problem:
        name = "Address" if not checks else "Connection" if len(checks) == 1 else "Page"
        if "certificate" in str(problem):
            note("Connection", True, "The server picks up.")
            name = "Security certificate"
        note(name, False, str(problem))
        return _result(host, checks, None)
    took = time.perf_counter() - started
    note("Page", status < 400, _status(status))
    note("Speed", took < SLOW_SECONDS, f"The page began to load after {took:.1f} seconds.")
    return _result(host, checks, round(took, 2))


def _result(host: str, checks: list[dict[str, Any]], seconds: float | None) -> dict[str, Any]:
    bad = [c for c in checks if c["ok"] is False]
    headline = (
        f"{host} is working" if not bad else f"{host} has a problem" if seconds is None else f"{host} needs attention"
    )
    return {"site": host, "headline": headline, "checks": checks, "seconds": seconds}


def _parts(url: str, any_port: bool) -> tuple[str, int, bool, str]:
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").rstrip("."), parts.port
        host = host.encode("idna").decode()
    except (ValueError, UnicodeError) as error:
        raise NotAllowed("That does not look like a website address.") from error
    if parts.scheme not in ("http", "https") or parts.username or parts.password or not host:
        raise NotAllowed("Enter a website address such as example.com.")
    secure = parts.scheme == "https"
    port = port or (443 if secure else 80)
    if port not in (80, 443) and not any_port:
        raise NotAllowed("Only normal website addresses can be checked.")
    if not re.fullmatch(r"[A-Za-z0-9.:_-]+", host):
        raise NotAllowed("That does not look like a website address.")
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return host, port, secure, "".join(c if "!" <= c <= "~" else "%20" for c in target)


async def _public_address(host: str, port: int, resolve: Resolver) -> str:
    try:
        async with asyncio.timeout(WAIT_SECONDS):
            found = await resolve(host, port)
    except (OSError, TimeoutError, UnicodeError) as error:
        raise _Bad("No server was found under this name. Check the spelling or the domain settings.") from error
    if not found or not all(is_public(ip) for ip in found):
        raise NotAllowed("Only public websites can be checked.")
    return found[0]


def is_public(ip: str) -> bool:
    address = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(address, ipaddress.IPv6Address):
        inner = address.ipv4_mapped or address.sixtofour or (address.teredo[1] if address.teredo else None)
        if inner:
            address = inner
        elif address in ipaddress.ip_network("64:ff9b::/96"):
            address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address.is_global and not address.is_multicast


async def _visit(
    host: str, port: int, ip: str, secure: bool, target: str, trust: ssl.SSLContext | None
) -> tuple[int, dict[str, str], int | None]:
    context = (trust or ssl.create_default_context()) if secure else None
    writer = None
    try:
        async with asyncio.timeout(WAIT_SECONDS):
            reader, writer = await asyncio.open_connection(
                ip, port, ssl=context, server_hostname=host if secure else None, limit=64_000
            )
            days = None
            if secure and (certificate := writer.get_extra_info("peercert")):
                end = ssl.cert_time_to_seconds(certificate["notAfter"])
                days = (datetime.fromtimestamp(end, UTC) - datetime.now(UTC)).days
            name = f"[{host}]" if ":" in host else host
            request = f"GET {target} HTTP/1.1\r\nHost: {name}\r\nUser-Agent: Whydown-check\r\nAccept: */*\r\n"
            writer.write(f"{request}Connection: close\r\n\r\n".encode())
            await writer.drain()
            head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
    except ssl.SSLCertVerificationError as error:
        why = {10: "has expired", 18: "is home-made", 62: "belongs to another name"}.get(
            error.verify_code, "is not trusted"
        )
        raise _Bad(f"The security certificate {why}. Browsers show visitors a warning.") from error
    except TimeoutError as error:
        raise _Bad("The server did not answer in time.") from error
    except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as error:
        raise _Bad("The server refused the connection or hung up.") from error
    finally:
        if writer:
            writer.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(writer.wait_closed(), 1)
    match = re.match(r"HTTP/\d(?:\.\d)? (\d{3})", head[0])
    if not match:
        raise _Bad("The server answered with something that is not a website.")
    headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in head[1:])}
    return int(match[1]), headers, days


def _status(status: int) -> str:
    if status < 400:
        return "The page loads."
    if status in (401, 403):
        return "The site answers, but it refused this check. It may still work for visitors."
    if status == 404:
        return "The server works, but this page does not exist."
    if status == 429:
        return "The site is turning visitors away because it gets too many requests."
    return (
        f"The server reports an error of its own (code {status})."
        if status >= 500
        else f"The page did not load (code {status})."
    )
