"""Turns an investigation into something to send: a printable page, plain text, or a table of clues.

Names, messages and notes come from outside, so everything is escaped for the format it goes into.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from html import escape
from typing import Any

from whydown.domain.models import Incident

_STYLE = """
@page{margin:18mm}body{font:15px/1.55 system-ui,sans-serif;color:#1f2a30;max-width:720px;margin:32px auto;padding:0 20px}
h1{font-size:26px;line-height:1.25;margin:4px 0 8px}h2{font-size:17px;margin:26px 0 6px}p{margin:6px 0}
.soft{color:#5b6a72}li{margin:4px 0}table{border-collapse:collapse;width:100%}td{padding:5px 8px 5px 0;vertical-align:top;
border-bottom:1px solid #dfe5e8}h2,li,tr{break-inside:avoid}
"""


def _facts(incident: Incident, around: dict[str, Any]) -> dict[str, Any]:
    d = incident.diagnosis
    if d is None:
        raise LookupError(incident.id)
    clues = {e.id: e for e in incident.evidence}
    i = around["impact"]
    if i["failed"]:
        hurt = f"{'At least' if i['at_least'] else 'About'} {i['failed']:,} requests from customers failed ({i['share']:.1%} of this time window)."
        hurt += f" It lasted about {i['lasted_minutes']} minutes." if i["lasted_minutes"] else ""
    else:
        hurt = "No failed requests were measured at the parts customers use directly."
    return {
        "title": d.headline,
        "place": incident.place or "Practice shop",
        "date": datetime.fromtimestamp(incident.created_at, UTC).strftime("%d %B %Y, %H:%M UTC"),
        "sure": f"{d.strength.value.capitalize()} evidence, from {len(d.evidence_ids)} clues",
        "notes": list(d.notes),
        "why": d.explanation,
        "impact": hurt,
        "fix": f"{d.fix.title}. {d.fix.detail} Risk: {d.fix.risk}" if d.fix else "",
        "prevent": d.prevent,
        "clues": [clues[c] for c in d.evidence_ids if c in clues],
        "events": around["timeline"]["events"],
        "others": [(o.headline, o.explanation) for o in d.other_causes],
        "alternatives": [(a.headline, " ".join(a.against)) for a in d.alternatives],
    }


def as_html(incident: Incident, around: dict[str, Any]) -> str:
    f = _facts(incident, around)

    def section(title: str, body: str) -> str:
        return f"<h2>{title}</h2>{body}" if body else ""

    def rows(pairs: list[tuple[str, str]]) -> str:
        inside = "".join(f"<tr><td>{escape(a)}</td><td>{escape(b)}</td></tr>" for a, b in pairs)
        return f"<table>{inside}</table>" if inside else ""

    def text(value: str) -> str:
        return f"<p>{escape(value)}</p>" if value else ""

    return (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{escape(f["title"])}</title>'
        f"<style>{_STYLE}</style><p class=soft>{escape(f['place'])}, {f['date']}</p>"
        f"<h1>{escape(f['title'])}</h1><p class=soft>{f['sure']}</p>{text(f['why'])}{''.join(text(n) for n in f['notes'])}"
        + section("Second problem", rows(f["others"]))
        + section("What it meant for customers", text(f["impact"]))
        + section("Suggested fix", text(f["fix"]))
        + section("How to prevent it", text(f["prevent"]))
        + section("Clues", rows([(_minute(e.onset_minute), e.plain) for e in f["clues"]]))
        + section("What happened when", rows([(_minute(e["minute"]), e["text"]) for e in f["events"]]))
        + section("Other explanations considered", rows(f["alternatives"]))
        + '<p class="soft" style="margin-top:32px">Made by Whydown. Please check it before acting on it.</p></html>'
    )


def as_markdown(incident: Incident, around: dict[str, Any]) -> str:
    f = _facts(incident, around)
    parts = [
        f"# {_flat(f['title'])}",
        f"{_flat(f['place'])}, {f['date']}. {f['sure']}.",
        _flat(f["why"]),
        *(_flat(n) for n in f["notes"]),
    ]
    for title, body in (
        ("Second problem", [f"{a}. {b}" for a, b in f["others"]]),
        ("What it meant for customers", [f["impact"]]),
        ("Suggested fix", [f["fix"]]),
        ("How to prevent it", [f["prevent"]]),
        ("Clues", [f"{_minute(e.onset_minute)} {e.plain}".strip() for e in f["clues"]]),
        ("What happened when", [f"{_minute(e['minute'])} {e['text']}" for e in f["events"]]),
        ("Other explanations considered", [f"{a}. {b}" for a, b in f["alternatives"]]),
    ):
        lines = [_flat(b) for b in body if b]
        if lines:
            parts += [f"## {title}", lines[0] if len(lines) == 1 else "\n".join(f"- {line}" for line in lines)]
    return "\n\n".join(parts) + "\n"


def as_csv(incident: Incident) -> str:
    names = {e.id for e in incident.evidence if incident.diagnosis and e.id in incident.diagnosis.evidence_ids}
    out = io.StringIO()
    table = csv.writer(out)
    table.writerow(["part", "kind", "minute", "meaning", "technical detail", "used in the answer"])
    for e in incident.evidence:
        minute = "" if e.onset_minute is None else f"{e.onset_minute:.0f}"
        used = "yes" if e.id in names else "no"
        table.writerow([_cell(v) for v in (e.service, e.source.value, minute, e.plain, e.technical, used)])
    return out.getvalue()


def _minute(value: float | None) -> str:
    return "" if value is None else f"Minute {value:.0f}"


def _flat(text: str) -> str:
    """Keep outside text from adding its own headings, links or HTML."""
    for mark in "\\`*_[]<>#|":
        text = text.replace(mark, f"\\{mark}")
    return " ".join(text.split())


def _cell(value: str) -> str:
    """Spreadsheets run cells that begin like a formula. A leading quote makes them plain text."""
    return f"'{value}" if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
