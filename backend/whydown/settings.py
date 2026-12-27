"""All configuration comes from environment variables, so no secret is ever written in code."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WHYDOWN_", env_file=".env", env_ignore_empty=True, extra="ignore", hide_input_in_errors=True
    )

    mode: Literal["local", "production"] = "local"  # production refuses to start with unsafe settings
    database_url: str = "sqlite+aiosqlite:///./whydown.db"
    redis_url: str | None = None  # leave empty to run everything in one process
    run_worker: bool = True  # with Redis, set false on API copies and start separate workers
    worker_slots: int = 8  # investigations one worker handles at the same time

    ai_base_url: str = "http://localhost:11434/v1"
    ai_model: str | None = None  # leave empty to use the free offline reasoner
    ai_api_key: SecretStr = SecretStr("not-needed")
    ai_timeout_seconds: float = 45

    keep_days: int = 30  # finished investigations older than this are deleted
    live_config: Path | None = None  # a JSON file describing a live monitoring system
    push_token: SecretStr | None = None  # lets a build pipeline and an alarm system send events in
    public_url: str = "http://localhost:8000"  # used in the links sent back to an alarm system

    accounts: bool = False  # ask people to sign in, and keep each workspace's data apart
    setup_code: SecretStr = SecretStr("")  # needed to create a workspace; without it only the first is allowed
    trend_days: int = 90  # how long the hourly sums behind the long charts are kept
    memory_days: int = 365  # how long past answers are remembered, without their measurements
    signup: Literal["invited", "open"] = "invited"  # open: anyone can make a workspace after confirming an email
    secret_key: SecretStr = SecretStr("")  # locks the monitoring keys that companies save; needed for their live data

    smtp_host: str = ""  # any mail provider; without one, no email is sent
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    mail_from: str = ""  # for example: Whydown <hello@example.com>
    operator: str = ""  # who runs this copy; shown on the privacy and terms page
    contact_email: str = ""  # where people can reach you, and where feedback is sent
    most_datasets: int = 60  # how many saved sets of data one workspace may hold

    notify_url: SecretStr | None = None  # a Slack or Teams webhook that gets answers to alarms

    max_waiting: int = 5000  # refuse new work beyond this instead of falling over
    requests_per_minute: int = 60  # new investigations per visitor
    allowed_origins: list[str] = ["http://localhost:5173"]

    @model_validator(mode="after")
    def _safe_for_production(self) -> Self:
        if self.mode == "production" and (problems := self.unsafe()):
            raise ValueError("Whydown will not start in production until this is fixed: " + " ".join(problems))
        return self

    def unsafe(self) -> list[str]:
        """What would put a company's data at risk on a public server. Never repeats a secret."""
        found = []
        if not self.accounts:
            found.append("Turn on sign-in with WHYDOWN_ACCOUNTS=true.")
        if len(self.setup_code.get_secret_value()) < 16:
            found.append("Set WHYDOWN_SETUP_CODE to a random text of at least 16 characters.")
        if len(self.secret_key.get_secret_value()) < 32:
            found.append("Set WHYDOWN_SECRET_KEY to a random text of at least 32 characters.")
        if not self.smtp_host or not self.mail_from:
            found.append("Set WHYDOWN_SMTP_HOST and WHYDOWN_MAIL_FROM, so people can reset a password.")
        if not self.operator or "@" not in self.contact_email:
            found.append("Set WHYDOWN_OPERATOR and WHYDOWN_CONTACT_EMAIL for the privacy and terms page.")
        if urlsplit(self.public_url).scheme != "https":
            found.append("WHYDOWN_PUBLIC_URL must start with https://.")
        if self.database_url.startswith("sqlite"):
            found.append("Use PostgreSQL in WHYDOWN_DATABASE_URL, not a local file.")
        elif _weak(urlsplit(self.database_url).password):
            found.append("Use a longer, random database password.")
        if not self.redis_url:
            found.append("Set WHYDOWN_REDIS_URL, so limits and work are shared by all copies.")
        elif _weak(urlsplit(self.redis_url).password):
            found.append("Use a longer, random Redis password.")
        if self.push_token and len(self.push_token.get_secret_value()) < 24:
            found.append("Use a WHYDOWN_PUSH_TOKEN with at least 24 characters.")
        if any(urlsplit(o).scheme != "https" for o in self.allowed_origins if "localhost" not in o):
            found.append("Every address in WHYDOWN_ALLOWED_ORIGINS must start with https://.")
        return found


def _weak(password: str | None) -> bool:
    return not password or len(password) < 16 or len(set(password)) < 6
