"""The vocabulary of the whole system. No framework, database or network code lives here."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class CauseKind(StrEnum):
    BAD_RELEASE = "bad_release"
    BAD_CONFIG = "bad_config"
    MEMORY_FULL = "memory_full"
    CPU_OVERLOAD = "cpu_overload"
    CONNECTIONS_FULL = "connections_full"
    DISK_FULL = "disk_full"
    TRAFFIC_SURGE = "traffic_surge"
    PARTNER_OUTAGE = "partner_outage"
    CERTIFICATE_EXPIRED = "certificate_expired"
    NETWORK_FAULT = "network_fault"
    QUEUE_STUCK = "queue_stuck"
    WENT_SILENT = "went_silent"
    TEAM_REPORT = "team_report"
    HEALTHY = "healthy"
    UNKNOWN = "unknown"


class Service(Frozen):
    id: str
    name: str
    role: str  # one plain-English sentence for people who have never seen a server
    external: bool = False
    kind: str = "service"  # what it is, so the 3D map can draw a fitting shape
    customers: bool = False  # customers use this part directly


class Call(Frozen):
    caller: str
    callee: str
    background: bool = False  # background calls never slow the caller down


class Series(Frozen):
    """One measurement over time. `None` marks a gap in monitoring."""

    name: str
    unit: str
    step_seconds: int
    values: tuple[float | None, ...]
    normal: float | None = None  # known from a healthy day; otherwise worked out from the values
    recent: int = 8  # how many of the last readings describe "now"


class LogLine(Frozen):
    minute: float
    level: str
    message: str


class Change(Frozen):
    service: str
    minute: float
    kind: str  # "release", "config", or a team update: "stopped", "slowed", "note"
    summary: str


class CallStats(Frozen):
    """How calls between two services look now compared with normal."""

    caller: str
    callee: str
    error_rate: float
    latency_ratio: float


class Health(StrEnum):
    OK = "ok"
    SLOW = "slow"
    STRAINED = "strained"  # customers may not notice yet, but something is nearly full or a team raised a problem
    FAILING = "failing"
    NO_DATA = "no_data"


class ServiceState(Frozen):
    service: str
    health: Health
    error_rate: float
    latency_ms: float
    latency_ratio: float
    pressure: float = 0.0  # the fullest resource, 0-100
    silent_since: float | None = None  # the minute it stopped reporting
    blind: bool = False  # nobody can tell whether it is failing
    unsure: bool = False  # it sends something, but nothing that says whether it is well


class EvidenceSource(StrEnum):
    METRIC = "metric"
    LOG = "log"
    CALL = "call"
    CHANGE = "change"
    TEAM = "team"  # said by a person, not measured


class Evidence(Frozen):
    id: str
    service: str
    source: EvidenceSource
    code: str  # machine-readable signal such as "memory_high"
    plain: str
    technical: str
    onset_minute: float | None = None


class Fix(Frozen):
    title: str
    detail: str
    risk: str


class Strength(StrEnum):
    """How much supports an answer. On purpose not a percentage: nobody has measured one on real outages yet."""

    STRONG = "strong"
    SOME = "some"
    WEAK = "weak"


class Finding(Frozen):
    """A second, separate problem found along the way."""

    service: str
    cause: CauseKind
    headline: str
    explanation: str
    score: float = Field(default=0, ge=0, le=1)  # only for ranking, never shown
    strength: Strength = Strength.SOME
    evidence_ids: tuple[str, ...]
    fix: Fix | None = None


class Alternative(Frozen):
    """Another possible explanation, with what speaks for it and against it."""

    service: str
    cause: CauseKind
    headline: str
    evidence_ids: tuple[str, ...]
    against: tuple[str, ...]


class Diagnosis(Frozen):
    service: str | None
    cause: CauseKind
    score: float = Field(default=0, ge=0, le=1)  # only for ranking, never shown
    strength: Strength = Strength.SOME
    headline: str
    explanation: str
    evidence_ids: tuple[str, ...]
    ruled_out: tuple[str, ...] = ()
    fix: Fix | None = None
    prevent: str = ""
    other_causes: tuple[Finding, ...] = ()
    alternatives: tuple[Alternative, ...] = ()
    ended_minute: float | None = None  # set when the trouble is already over
    notes: tuple[str, ...] = ()  # what limits this answer, in plain words


class StepKind(StrEnum):
    LOOK = "look"
    INSPECT = "inspect"
    FOUND = "found"
    CLEARED = "cleared"
    VERDICT = "verdict"
    ERROR = "error"


class Step(Frozen):
    """One thing the investigator did. This is what people watch happening."""

    seq: int
    kind: StepKind
    service: str | None = None
    plain: str
    evidence: tuple[Evidence, ...] = ()
    diagnosis: Diagnosis | None = None


class IncidentStatus(StrEnum):
    QUEUED = "queued"
    INVESTIGATING = "investigating"
    DIAGNOSED = "diagnosed"
    RESOLVED = "resolved"
    FAILED = "failed"


class Incident(BaseModel):
    id: str
    scenario: str
    seed: int
    company: str | None = None  # the saved company data it looks at; None means the practice shop
    status: IncidentStatus = IncidentStatus.QUEUED
    states: list[ServiceState] = []
    evidence: list[Evidence] = []  # saved with the answer, so it can still be checked later
    workspace: str = ""  # who it belongs to
    place: str = ""  # the company's name; empty for the practice shop
    alarm: bool = False  # started by an alarm, so the team wants a message
    diagnosis: Diagnosis | None = None
    attempt: int = 0  # how many times a worker has started on it
    created_at: float
    updated_at: float


class Memory(Frozen):
    """What was found, and what people later said about it."""

    incident: str
    at: float
    place: str
    service: str | None
    cause: CauseKind
    headline: str
    strength: Strength = Strength.SOME
    right: bool | None = None
    fixed: bool | None = None
    actual: str = ""
    note: str = ""
    by: str = ""
    alarm: bool = False  # an alarm started it, nobody asked
    state: Literal["open", "working", "done"] = "open"  # what the team is doing about it
    owner: str = ""  # who is looking after it
