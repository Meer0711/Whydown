"""Points out gaps in company data that would make answers worse, before anyone relies on them."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from whydown.domain.models import Call, Change, LogLine, Series, Service


def advice(
    services: tuple[Service, ...],
    calls: tuple[Call, ...],
    series: dict[str, tuple[Series, ...]],
    logs: dict[str, list[LogLine]],
    changes: tuple[Change, ...],
    minutes: int,
) -> list[str]:
    names = {s.id: s.name for s in services}
    tips = []
    if not calls:
        tips.append("Add which part calls which. Without it, a cause cannot be told apart from its effects.")
    if not logs:
        tips.append("Add error messages. They often name the cause directly.")
    if not changes:
        tips.append("Add recent releases and settings changes. They are behind many outages.")
    if minutes < 30:
        tips.append(f"You sent {minutes} minutes. An hour makes it clearer what is normal.")
    silent = [s.name for s in services if not series.get(s.id) and not s.external]
    if silent:
        tips.append(f"No measurements for {_some(silent)}. A cause can hide there.")
    linked = {i for c in calls for i in (c.caller, c.callee)}
    alone = [s.name for s in services if calls and s.id not in linked]
    if alone:
        tips.append(f"{_some(alone)} {'is' if len(alone) == 1 else 'are'} not linked to any other part.")
    tips += [f"“{a}” and “{b}” look like the same part under two names." for a, b in _twins(list(names))[:3]]
    return tips


def _some(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _twins(ids: list[str]) -> list[tuple[str, str]]:
    """Find names such as 'order-service' and 'orders-svc'."""
    plain = {
        i: re.sub(r"(service|svc|server|app|api|prod|v?\d+)", "", re.sub(r"[^a-z0-9]", "", i.lower())).rstrip("s")
        for i in ids
    }
    found, seen = [], dict[str, str]()
    for i in ids:
        key = plain[i]
        if len(key) >= 4 and key in seen:
            found.append((seen[key], i))
        seen.setdefault(key, i)
    if len(ids) <= 80 and not found:
        for n, a in enumerate(ids):
            for b in ids[n + 1 :]:
                same_shape = min(len(a), len(b)) >= 6 and a[0] == b[0]
                if same_shape and SequenceMatcher(None, a, b).ratio() > 0.92:
                    found.append((a, b))
    return found
