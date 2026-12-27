"""Things that can go wrong in the demo shop. Each one mirrors a well-known kind of outage."""

from __future__ import annotations

from dataclasses import dataclass, field

from whydown.domain.models import CauseKind


@dataclass(frozen=True, slots=True)
class Scenario:
    id: str
    title: str
    story: str  # what a customer would notice
    service: str | None
    cause: CauseKind
    errors: float = 0.0  # extra share of failing requests at the source
    slowdown: float = 1.0
    gauges: dict[str, float] = field(default_factory=dict)  # where resource use climbs to
    traffic: float = 1.0
    gradual: bool = False
    logs: tuple[str, ...] = ()
    change: tuple[str, str] | None = None  # (kind, summary)
    broken_call: tuple[str, str] | None = None


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "payment-release",
        "Cards are being declined",
        "Customers reach the last step, then their card fails.",
        "payments",
        CauseKind.BAD_RELEASE,
        errors=0.46,
        slowdown=1.2,
        logs=(
            "NullPointerException in CardValidator.validate",
            "charge failed: unexpected null field 'cvv_token'",
        ),
        change=("release", "payments v2.8.1: new card validation"),
    ),
    Scenario(
        "cart-memory-full",
        "Carts keep emptying",
        "Items vanish from the cart and pages load slowly.",
        "cart-memory",
        CauseKind.MEMORY_FULL,
        errors=0.22,
        slowdown=5.0,
        gauges={"memory": 99.0},
        gradual=True,
        logs=(
            "OOM command not allowed when used memory > 'maxmemory'",
            "evicted 48211 keys in 60s",
        ),
    ),
    Scenario(
        "product-records-busy",
        "Product pages will not load",
        "Browsing and searching crawl, then time out.",
        "products-db",
        CauseKind.CONNECTIONS_FULL,
        errors=0.15,
        slowdown=9.0,
        gauges={"connections": 100.0},
        logs=("FATAL: sorry, too many clients already", "remaining connection slots are reserved"),
    ),
    Scenario(
        "bank-down",
        "Nobody can pay",
        "Payments hang for a long time and then fail.",
        "bank",
        CauseKind.PARTNER_OUTAGE,
        errors=0.72,
        slowdown=12.0,
    ),
    Scenario(
        "stock-leak",
        "Checkout gets slower and slower",
        "Orders worked this morning. Now they barely go through.",
        "stock",
        CauseKind.MEMORY_FULL,
        errors=0.12,
        slowdown=6.0,
        gauges={"memory": 97.0},
        gradual=True,
        logs=(
            "java.lang.OutOfMemoryError: Java heap space",
            "GC overhead limit exceeded, pause 4.2s",
        ),
    ),
    Scenario(
        "delivery-overload",
        "Delivery dates take forever",
        "Checkout is stuck on 'calculating delivery'.",
        "delivery",
        CauseKind.CPU_OVERLOAD,
        errors=0.05,
        slowdown=8.0,
        gauges={"cpu": 99.0},
        logs=("route optimiser exceeded 5000ms budget", "worker pool saturated, 214 tasks waiting"),
    ),
    Scenario(
        "emails-stuck",
        "No order confirmations",
        "Orders go through, but no email ever arrives.",
        "email",
        CauseKind.QUEUE_STUCK,
        gauges={"backlog": 98.0},
        gradual=True,
        logs=(
            "consumer stopped: poison message at offset 88213",
            "queue backlog growing: 41200 messages",
        ),
    ),
    Scenario(
        "flash-sale",
        "The whole shop is crawling",
        "A celebrity posted a link and everybody arrived at once.",
        "gateway",
        CauseKind.TRAFFIC_SURGE,
        errors=0.18,
        slowdown=5.0,
        gauges={"cpu": 98.0},
        traffic=5.5,
        logs=("upstream connect queue overflow", "shedding load: 429 returned to clients"),
    ),
    Scenario(
        "delivery-certificate",
        "Checkout fails at delivery",
        "Every order stops at the delivery step.",
        "delivery",
        CauseKind.CERTIFICATE_EXPIRED,
        errors=0.93,
        slowdown=0.6,
        logs=(
            "x509: certificate has expired or is not yet valid",
            "TLS handshake failed: certificate expired",
        ),
    ),
    Scenario(
        "order-disk-full",
        "Orders cannot be saved",
        "Customers press buy and get an error.",
        "orders-db",
        CauseKind.DISK_FULL,
        errors=0.61,
        slowdown=2.0,
        gauges={"disk": 100.0},
        gradual=True,
        logs=(
            "could not extend file: No space left on device",
            "PANIC: could not write to log file",
        ),
    ),
    Scenario(
        "suggestions-config",
        "Suggestions disappeared",
        "The 'you may also like' row shows an error.",
        "recommend",
        CauseKind.BAD_CONFIG,
        errors=0.88,
        slowdown=0.7,
        logs=(
            "model path not found: /models/v14/ranker.bin",
            "configuration rejected: unknown key 'ranker_uri'",
        ),
        change=("config", "recommend: ranker path updated"),
    ),
    Scenario(
        "stock-network",
        "Orders fail now and then",
        "Roughly every third order fails for no clear reason.",
        "stock",
        CauseKind.NETWORK_FAULT,
        broken_call=("checkout", "stock"),
    ),
    Scenario(
        "all-good",
        "Nothing is wrong",
        "A false alarm. A good investigator should say so.",
        None,
        CauseKind.HEALTHY,
    ),
)

BY_ID = {s.id: s for s in SCENARIOS}
