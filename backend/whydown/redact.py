"""Removes passwords, keys and personal details from text before it is saved, shown or sent to an AI.

It works on patterns, so it catches the common shapes and not everything. Companies should still
keep secrets out of their logs.
"""

from __future__ import annotations

import re

_HIDE: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE | re.DOTALL), instead)
    for pattern, instead in (
        (r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", "[private key]"),
        (r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*", "[token]"),
        (r"\b(bearer|basic)\s+[\w.~+/=-]{8,}", r"\1 [token]"),
        (r"\b(sk|pk|rk)[-_](live|test|proj|ant)?[-_]?[\w-]{12,}", "[key]"),
        (r"\b(gh[pousr]_\w{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}|xox[abprs]-[\w-]{10,}|AIza[\w-]{30,})", "[key]"),
        (r"\b(AKIA|ASIA)[A-Z0-9]{16}\b", "[key]"),
        (r"(\b[a-z][a-z0-9+.-]*://[^\s:/@]*):[^\s@/]+@", r"\1:[password]@"),
        (
            r"((?:pass(?:word|wd|phrase)?|pwd|secret|api[-_ ]?key|access[-_ ]?key|auth[-_ ]?token|token|credential"
            r"s?|session[-_ ]?id|cookie|cvv|pin)[\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&\"']+)",
            r"\1[hidden]",
        ),
        (r"\b[\w.%+-]+@[\w-]+(\.[\w-]+)+\b", "[email]"),
    )
)
_CARD = re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])")
_PHONE = re.compile(
    r"(?<![\w.:-])(?:\+\d{1,3}[ -]?(?:\(\d{1,4}\)[ -]?)?\d(?:[ -]?\d){6,11}|0[24378](?:[ -]?\d){8})(?![\w.:-])"
)


def redact(text: str) -> str:
    for pattern, instead in _HIDE:
        text = pattern.sub(instead, text)
    text = _CARD.sub(lambda m: "[card number]" if _is_card(m[0]) else m[0], text)
    return _PHONE.sub("[phone]", text)


def _is_card(text: str) -> bool:
    """The check digit tells card numbers from order numbers and timestamps."""
    total = 0
    for place, digit in enumerate(int(d) for d in reversed(text) if d.isdigit()):
        doubled = digit * 2 if place % 2 else digit
        total += doubled - 9 if doubled > 9 else doubled
    return total % 10 == 0
