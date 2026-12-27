"""Turns raw telemetry for one service into a short list of clues. Facts only, no opinions."""

from __future__ import annotations

import asyncio
import re

from whydown.domain.models import Change, Evidence, EvidenceSource, Series, Service, ServiceState
from whydown.domain.ports import Telemetry
from whydown.telemetry.signals import baseline, current, onset_minute

TEAM_UPDATES = {"stopped": "says work has stopped", "slowed": "says work is slower than usual", "note": "added a note"}
_GAUGE_LIMITS = {
    "cpu": (90, "cpu_high", "is working at {now:.0f}% of its limit"),
    "memory": (90, "memory_high", "has used {now:.0f}% of its memory"),
    "connections": (92, "connections_high", "is using {now:.0f}% of its connection lines"),
    "disk": (95, "disk_high", "has filled {now:.0f}% of its storage"),
    "backlog": (80, "backlog_high", "has a queue that is {now:.0f}% full"),
}
_LOG_PATTERNS: tuple[tuple[str, str, str], ...] = (
    (
        r"certificate (has )?expired|cert(ificate)?_?(has_)?expired|certificate is not yet valid|SSLCertVerificationError",
        "log_certificate",
        "says its security certificate expired",
    ),
    (
        r"no space left|could not write to log file|disk (is )?full|disk quota exceeded|ENOSPC|flood.stage disk watermark",
        "log_disk",
        "says it has nowhere left to save data",
    ),
    (
        r"out ?of ?memory|OOM ?kill|OOM command|gc overhead|evicted \d+ keys|cannot allocate memory|heap limit|java heap space",
        "log_memory",
        "says it ran out of memory",
    ),
    (
        r"too many clients|connection slots|too many connections|connection is not available|pool (is )?(exhausted|timed out)|unable to acquire .*connection",
        "log_connections",
        "says too many callers are connected",
    ),
    (
        r"consumer stopped|poison message|consumer lag|messages? stuck|dead.letter",
        "log_queue",
        "says one message is blocking its queue",
    ),
    (
        r"shedding load|connect queue overflow|too many requests|rate limit(ed| exceeded)|worker_connections are not enough",
        "log_shedding",
        "says it is turning visitors away",
    ),
    (
        r"worker pool saturated|exceeded \d+ms budget|cpu throttl|thread pool .*(full|exhausted)|task queue is full",
        "log_busy",
        "says it cannot keep up with its work",
    ),
    (
        r"configuration rejected|path not found|invalid config|missing (required )?(environment variable|setting|config)|unknown (key|setting|option)|feature flag .*not found",
        "log_config",
        "says one of its settings is wrong",
    ),
    (
        r"(process|container|pod) .{0,40}(ended|exited|died|stopped|killed|terminated)|exit(ed with)? code [1-9]|crashloopbackoff|liveness probe failed",
        "log_exit",
        "was stopped or crashed",
    ),
    (
        r"exception|unexpected null|traceback|panic:|segmentation fault|undefined is not|TypeError|cannot read propert",
        "log_crash",
        "reports a programming error",
    ),
    (
        r"connection reset by peer while calling (?P<peer>[\w-]+)",
        "log_reset",
        "keeps losing its connection to another part",
    ),
)


_TROUBLE_WORDS = re.compile(
    r"time(d )?-?out|deadline|refused|fail|unavailable|reset|unreachable|no response|returned 5\d\d|\b50[0234]\b", re.I
)


async def collect(
    telemetry: Telemetry,
    service: Service,
    names: dict[str, str],
    states: dict[str, ServiceState] | None = None,
    began: float | None = None,
) -> list[Evidence]:
    """`began` is when the trouble started elsewhere. It helps when this part has no errors or speed of its own."""
    states = states or {}
    series, logs, stats, changes = await asyncio.gather(
        telemetry.series(service.id),
        telemetry.logs(service.id),
        telemetry.call_stats(),
        telemetry.changes(),
    )
    found: list[Evidence] = []

    def add(source: EvidenceSource, code: str, plain: str, technical: str, onset: float | None = None) -> None:
        found.append(
            Evidence(
                id=f"{service.id}:{code}",
                service=service.id,
                source=source,
                code=code,
                plain=plain,
                technical=technical,
                onset_minute=onset,
            )
        )

    if not series and not service.external:
        add(
            EvidenceSource.METRIC,
            "no_metrics",
            f"{service.name} is sending no measurements",
            "no time series found",
        )

    me = states.get(service.id)
    if me and me.silent_since is not None:
        add(
            EvidenceSource.METRIC,
            "went_silent",
            f"{service.name} stopped sending measurements at minute {me.silent_since:.0f}",
            f"last reading before minute {me.silent_since}",
            me.silent_since,
        )

    trouble_start = None
    for s in series:
        clue = _read_series(service, s)
        if clue:
            code, plain, technical = clue
            onset = onset_minute(s)
            add(EvidenceSource.METRIC, code, plain, technical, onset)
            if code in ("errors_high", "slow") and onset is not None:
                trouble_start = min(onset, trouble_start) if trouble_start is not None else onset

    seen: set[str] = set()
    for line in logs:
        for pattern, code, words in _LOG_PATTERNS:
            match = re.search(pattern, line.message, re.IGNORECASE)
            if match and code not in seen:
                seen.add(code)
                peer = match.groupdict().get("peer")
                suffix = f": {names.get(peer, peer)}" if peer else ""
                add(
                    EvidenceSource.LOG,
                    code,
                    f"{service.name} {words}{suffix}",
                    line.message,
                    line.minute,
                )

    # Some parts cannot be measured. What their callers complain about is then the best clue.
    for blind in {s.callee for s in stats if s.caller == service.id and s.callee in states and states[s.callee].blind}:
        named = re.compile(rf"(?<![\w-]){re.escape(blind)}(?![\w-])", re.IGNORECASE)
        complaint = next((x for x in logs if named.search(x.message) and _TROUBLE_WORDS.search(x.message)), None)
        if complaint:
            plain = f"{service.name} says it cannot reach {names[blind]}"
            add(EvidenceSource.LOG, f"blames:{blind}", plain, complaint.message, complaint.minute)

    for stat in stats:
        if stat.caller != service.id or not (stat.error_rate > 0.04 or stat.latency_ratio > 1.5):
            continue
        what = (
            f"{stat.error_rate:.0%} of calls fail"
            if stat.error_rate > 0.04
            else f"answers are {stat.latency_ratio:.1f}x slower"
        )
        add(
            EvidenceSource.CALL,
            f"calls:{stat.callee}",
            f"When {service.name} asks {names[stat.callee]}, {what}",
            f"{stat.caller} -> {stat.callee}: errors {stat.error_rate:.1%}, latency x{stat.latency_ratio}",
        )

    if trouble_start is None and (me is None or me.blind):
        trouble_start = began
    for change in changes:
        if change.service == service.id and change.kind in TEAM_UPDATES:
            words = TEAM_UPDATES[change.kind]
            plain = f"The {service.name} team {words}: {change.summary}"
            add(EvidenceSource.TEAM, f"team_{change.kind}", plain, "written by a person", change.minute)
            continue
        if change.service == service.id and _just_before(change, trouble_start):
            word = "updated" if change.kind == "release" else "given a new setting"
            add(
                EvidenceSource.CHANGE,
                f"change_{change.kind}",
                f"{service.name} was {word} just before the trouble began",
                change.summary,
                change.minute,
            )
    return found


def _just_before(change: Change, trouble_start: float | None) -> bool:
    return trouble_start is not None and -1.0 <= trouble_start - change.minute <= 5.0


def _read_series(service: Service, s: Series) -> tuple[str, str, str] | None:
    normal, now = baseline(s), current(s)
    if normal is None or now is None:
        return None
    technical = f"{s.name}: {normal:.1f} -> {now:.1f} {s.unit}"
    if s.name in _GAUGE_LIMITS:
        limit, code, words = _GAUGE_LIMITS[s.name]
        return (code, f"{service.name} {words.format(now=now)}", technical) if now >= limit else None
    if s.name == "errors" and now >= 4 and (s.normal is None or now >= s.normal + 2):
        return "errors_high", f"{now:.0f} in every 100 requests to {service.name} fail", technical
    if s.name == "latency" and now >= normal * 1.5:
        return "slow", f"{service.name} is {now / normal:.1f} times slower than normal", technical
    if s.name == "requests" and now >= normal * 2.5:
        return (
            "traffic_high",
            f"{service.name} is getting {now / normal:.1f} times its usual visitors",
            technical,
        )
    return None
