import asyncio
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
import trustme

from whydown import sitecheck
from whydown.sitecheck import NotAllowed, check_site

PRIVATE = [
    "0.0.0.0", "127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "224.0.0.1",  # noqa: S104
    "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::",
]  # fmt: skip


@pytest.mark.parametrize("ip", PRIVATE)
async def test_private_addresses_are_never_visited(ip: str) -> None:
    async def resolve(*_: object) -> list[str]:
        return ["93.184.216.34", ip]  # one good address does not excuse a bad one

    with pytest.raises(NotAllowed):
        await check_site("example.com", resolve)


@pytest.mark.parametrize(
    "address", ["ftp://a.com", "file:///etc/passwd", "http://a:b@c.com", "a.com:22", "http://", "http://a b.com"]
)
async def test_only_normal_addresses_are_accepted(address: str) -> None:
    async def resolve(*_: object) -> list[str]:
        return ["127.0.0.1"]

    with pytest.raises(NotAllowed):
        await check_site(address, resolve)


@asynccontextmanager
async def site(
    answers: dict[str, bytes], days: int = 90, name: str = "shop.test"
) -> AsyncIterator[tuple[int, ssl.SSLContext]]:
    ca = trustme.CA()
    end = datetime.now(UTC) + timedelta(days=days)
    cert = ca.issue_cert(name, not_after=end, not_before=end - timedelta(days=365))
    server_side, client_side = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH), ssl.create_default_context()
    cert.configure_cert(server_side)
    ca.configure_trust(client_side)

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = (await reader.readuntil(b"\r\n\r\n")).split(b" ")[1].decode()
            writer.write(answers[line])
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=server_side)
    async with server:
        yield server.sockets[0].getsockname()[1], client_side


@pytest.fixture
def local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sitecheck, "is_public", lambda ip: ip == "127.0.0.1")


async def here(*_: object) -> list[str]:
    return ["127.0.0.1"]


OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nhi"


async def test_a_healthy_site(local: None) -> None:
    async with site({"/": b"HTTP/1.1 301 Moved\r\nLocation: /home\r\n\r\n", "/home": OK}) as (port, trust):
        found = await check_site(f"shop.test:{port}", here, trust, any_port=True)
    assert found["headline"] == "shop.test is working"
    assert [c["ok"] for c in found["checks"]] == [True] * 5


@pytest.mark.parametrize(
    ("days", "name", "answer", "expected"),
    [
        (-2, "shop.test", OK, "expired"),
        (9, "shop.test", OK, "runs out in"),
        (90, "other.test", OK, "another name"),
        (90, "shop.test", b"HTTP/1.1 503 Busy\r\n\r\n", "code 503"),
        (90, "shop.test", b"HTTP/1.1 302 Go\r\nLocation: /\r\n\r\n", "circles"),
        (90, "shop.test", b"SSH-2.0-hello\r\n\r\n", "not a website"),
        (90, "shop.test", b"", "hung up"),
    ],
)
async def test_problems_are_named(local: None, days: int, name: str, answer: bytes, expected: str) -> None:
    async with site({"/": answer}, days, name) as (port, trust):
        found = await check_site(f"shop.test:{port}", here, trust, any_port=True)
    assert found["headline"] != "shop.test is working"
    assert any(expected in c["plain"] and c["ok"] is False for c in found["checks"]), found


async def test_a_redirect_into_a_private_network_is_stopped() -> None:
    async def resolve(host: str, _: int) -> list[str]:
        return ["10.0.0.1"] if host == "inside.test" else ["127.0.0.1"]

    async with site({"/": b"HTTP/1.1 302 Go\r\nLocation: http://inside.test/\r\n\r\n"}) as (port, trust):
        with pytest.MonkeyPatch.context() as m:
            real = sitecheck.is_public
            m.setattr(sitecheck, "is_public", lambda ip: ip == "127.0.0.1" or real(ip))
            with pytest.raises(NotAllowed):
                await check_site(f"shop.test:{port}", resolve, trust, any_port=True)


async def test_an_unknown_name() -> None:
    async def nowhere(*_: object) -> list[str]:
        raise OSError

    found = await check_site("nope.example", nowhere)
    assert found["checks"][0]["ok"] is False


async def test_slow_sites_cannot_tie_up_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    async def crawl(*_: object) -> list[str]:
        await asyncio.sleep(5)
        return []

    monkeypatch.setattr(sitecheck, "TOTAL_SECONDS", 0.2)
    slow = [asyncio.create_task(check_site("slow.example", crawl)) for _ in range(sitecheck.MAX_AT_ONCE)]
    await asyncio.sleep(0.05)
    with pytest.raises(sitecheck.Busy):
        await check_site("one.more", crawl)
    assert all("took longer" in r["checks"][0]["plain"] for r in await asyncio.gather(*slow))


async def test_a_huge_answer_is_cut_off(local: None) -> None:
    async with site({"/": b"HTTP/1.1 200 OK\r\nX: " + b"a" * 300_000}) as (port, trust):
        found = await check_site(f"shop.test:{port}", here, trust, any_port=True)
    assert found["headline"] == "shop.test has a problem"
