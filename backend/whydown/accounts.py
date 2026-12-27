"""Use cases for people: workspaces, sign-in, roles, invitations and a record of who did what.

Passwords are stored only as scrypt hashes, and session and invitation keys only as SHA-256
hashes, so a stolen copy of the database does not let anyone sign in.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import secrets
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Protocol

SESSION_SECONDS, INVITE_SECONDS = 14 * 86_400, 7 * 86_400
CONFIRM_SECONDS, RESET_SECONDS = 2 * 86_400, 3600
QUIET_SECONDS = 60  # at most one letter of a kind per address in this time, so nobody can flood an inbox
MIN_PASSWORD = 10
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_SCRYPT = {"n": 2**14, "r": 8, "p": 5, "maxmem": 64 * 1024 * 1024}


class Role(IntEnum):
    """Each role can do everything the one before it can."""

    VIEWER = 1  # looks and asks
    EDITOR = 2  # also adds data, investigates and records results
    OWNER = 3  # also manages people


@dataclass(frozen=True)
class Visitor:
    workspace: str = ""
    role: Role = Role.OWNER
    name: str = ""
    user: str = ""
    workspace_name: str = ""


@dataclass
class User:
    id: str
    workspace: str
    name: str
    email: str
    password: str
    role: int
    workspace_name: str = ""
    confirmed: bool = True


class AccountProblem(ValueError):
    """The message is shown to the person."""


class CheckYourEmail(Exception):
    """Not a problem: the next step is a link in the person's inbox."""


class Mail(Protocol):
    async def send(self, to: str, subject: str, text: str) -> bool: ...


class PeopleStore(Protocol):
    async def workspaces(self) -> int: ...
    async def first_workspace(self) -> str | None: ...
    async def add_workspace(self, name: str) -> str: ...
    async def add_user(self, user: User) -> bool: ...
    async def by_email(self, email: str) -> User | None: ...
    async def by_id(self, user: str) -> User | None: ...
    async def by_session(self, key: str, now: float) -> User | None: ...
    async def members(self, workspace: str) -> Sequence[User]: ...
    async def save_user(self, user: User) -> None: ...
    async def remove_user(self, user: str) -> None: ...
    async def add_session(self, key: str, user: str, until: float, device: str = "") -> None: ...
    async def sessions(self, user: str) -> Sequence[tuple[str, float, str]]: ...
    async def add_token(self, key: str, user: str, purpose: str, until: float) -> None: ...
    async def take_token(self, key: str, purpose: str, now: float) -> str | None: ...
    async def end_sessions(self, *, key: str | None = None, user: str | None = None) -> None: ...
    async def add_invite(self, key: str, workspace: str, role: int, until: float) -> None: ...
    async def take_invite(self, key: str, now: float) -> tuple[str, int] | None: ...
    async def note(self, workspace: str, who: str, what: str) -> None: ...
    async def notes(self, workspace: str, limit: int) -> Sequence[tuple[float, str, str]]: ...


class Accounts:
    def __init__(
        self, store: PeopleStore, setup_code: str, mail: Mail | None = None, open_signup: bool = False, site: str = ""
    ) -> None:
        self._store, self._setup_code = store, setup_code
        self._mail, self._site = mail, site.rstrip("/")
        self.open_signup = open_signup and mail is not None  # without email nobody could prove who they are
        self._hashing = asyncio.Semaphore(2)  # each check uses 16 MB on purpose, so limit how many run at once
        self._letters: set[asyncio.Task[bool]] = set()
        self._sent: dict[tuple[str, str], float] = {}

    @property
    def sends_mail(self) -> bool:
        return self._mail is not None

    async def needs_setup(self) -> bool:
        return await self._store.workspaces() == 0

    async def create_workspace(
        self, workspace: str, name: str, email: str, password: str, code: str, device: str = ""
    ) -> str:
        trusted = bool(self._setup_code) and hmac.compare_digest(code.encode(), self._setup_code.encode())
        if code and not trusted:
            raise AccountProblem("The setup code is not right.")
        if not trusted and not self.open_signup:
            if self._setup_code:
                raise AccountProblem("The setup code is not right.")
            if not await self.needs_setup():
                raise AccountProblem("Ask the owner of your workspace for an invitation.")
        self._check(name, email, password)
        if not workspace.strip():
            raise AccountProblem("Give your workspace a name.")
        await self._must_be_new(email, hide=self.open_signup and not trusted)
        place = await self._store.add_workspace(workspace.strip())
        # Whoever holds the setup code runs this server. Everyone else proves the address is theirs.
        return await self._add(
            place, name, email, password, Role.OWNER, confirmed=trusted or not self.open_signup, device=device
        )

    async def join(
        self, invite: str, name: str, email: str, password: str, workspace: str = "", device: str = ""
    ) -> str:
        self._check(name, email, password)
        await self._must_be_new(email)
        found = await self._store.take_invite(_key(invite), time.time())
        if found is None:
            raise AccountProblem("This invitation was used already or has expired. Ask for a new one.")
        place = found[0] or await self._store.add_workspace(workspace.strip() or f"{name.strip()}’s company")
        return await self._add(
            place, name, email, password, Role(found[1]), confirmed=self._mail is None, device=device
        )

    async def _must_be_new(self, email: str, hide: bool = False) -> None:
        if await self._store.by_email(email.lower()) is None:
            return
        if not hide:
            raise AccountProblem("This email already has an account.")
        # On an open page, do not reveal who has an account. The owner of the address learns it by email.
        if self._too_soon(email.lower(), "known"):
            raise CheckYourEmail
        self._post(
            email.lower(),
            "You already have a Whydown account",
            f"Someone tried to make a new account with this address, but you already have one.\n\n"
            f"Sign in here: {self._site}\nIf you forgot your password, choose “Forgot your password?” there.\n"
            "If this was not you, you can ignore this email.",
        )
        raise CheckYourEmail

    async def _add(
        self, workspace: str, name: str, email: str, password: str, role: Role, confirmed: bool = True, device: str = ""
    ) -> str:
        user = User(
            secrets.token_hex(16),
            workspace,
            name.strip(),
            email.lower(),
            await self._hash(password),
            int(role),
            confirmed=confirmed,
        )
        if not await self._store.add_user(user):
            raise AccountProblem("This email already has an account.")
        await self._store.note(workspace, user.name, "joined the workspace")
        if not confirmed:
            await self._ask_to_confirm(user)
            raise CheckYourEmail
        return await self._sign_in(user, device)

    async def login(self, email: str, password: str, device: str = "") -> str:
        user = await self._store.by_email(email.lower())
        # Do the same work for an unknown email, so timing does not reveal who has an account.
        right = await self._matches(password, user.password if user else "00" * 16 + ":" + "00" * 64)
        if user is None or not right:
            raise AccountProblem("The email or password is not right.")
        if not user.confirmed:
            await self._ask_to_confirm(user)
            raise CheckYourEmail
        return await self._sign_in(user, device)

    # ---- Links sent by email -------------------------------------------------------------

    def _too_soon(self, email: str, kind: str) -> bool:
        now = time.monotonic()
        self._sent = {k: at for k, at in self._sent.items() if now - at < QUIET_SECONDS}
        if (email, kind) in self._sent:
            return True
        self._sent[email, kind] = now
        return False

    async def _ask_to_confirm(self, user: User) -> None:
        if self._too_soon(user.email, "confirm"):
            return  # the link sent a moment ago still works
        link = await self._link(user, "confirm", CONFIRM_SECONDS)
        self._post(
            user.email,
            "Confirm your email for Whydown",
            f"Hello {user.name},\n\nOpen this link to finish your account:\n{link}\n\n"
            "It works once, for two days. If you did not sign up, ignore this email and nothing happens.",
        )

    async def confirm(self, token: str, device: str = "") -> str:
        user = await self._owner_of(token, "confirm")
        user.confirmed = True
        await self._store.save_user(user)
        return await self._sign_in(user, device)

    async def forgot(self, email: str) -> None:
        """Says nothing about whether the account exists. The answer is the same either way."""
        user = await self._store.by_email(email.lower())
        if user is None or self._mail is None or self._too_soon(user.email, "reset"):
            return
        link = await self._link(user, "reset", RESET_SECONDS)
        self._post(
            user.email,
            "Choose a new Whydown password",
            f"Hello {user.name},\n\nOpen this link to choose a new password:\n{link}\n\n"
            "It works once, for one hour. If you did not ask for this, ignore this email and nothing changes.",
        )

    async def choose_password(self, token: str, fresh: str, device: str = "") -> str:
        if len(fresh) < MIN_PASSWORD:  # check first, so a short password does not use up the link
            raise AccountProblem(f"Use a password with at least {MIN_PASSWORD} characters.")
        user = await self._owner_of(token, "reset")
        self._check(user.name, user.email, fresh)
        user.password, user.confirmed = await self._hash(fresh), True  # opening the link proved the address
        await self._store.save_user(user)
        await self._store.end_sessions(user=user.id)
        await self._store.note(user.workspace, user.name, "chose a new password by email")
        self._post(
            user.email,
            "Your Whydown password was changed",
            "Your password was just changed, and all other devices were signed out.\n\n"
            f"If this was not you, choose a new password right away: {self._site}",
        )
        return await self._sign_in(user, device)

    async def _owner_of(self, token: str, purpose: str) -> User:
        found = await self._store.take_token(_key(token), purpose, time.time())
        user = await self._store.by_id(found) if found else None
        if user is None:
            raise AccountProblem("This link was used already or has expired. Ask for a new one.")
        return user

    async def _link(self, user: User, purpose: str, seconds: int) -> str:
        token = secrets.token_urlsafe(32)
        await self._store.add_token(_key(token), user.id, purpose, time.time() + seconds)
        # The part after # never reaches a server, so the link does not end up in access logs.
        return f"{self._site}/#{purpose}-{token}"

    def _post(self, to: str, subject: str, text: str) -> None:
        """Sent in the background, so the reply takes equally long whether or not an account exists."""
        if self._mail is None:
            return
        letter = asyncio.create_task(self._mail.send(to, subject, text))
        self._letters.add(letter)
        letter.add_done_callback(self._letters.discard)

    async def who(self, session: str) -> Visitor | None:
        user = await self._store.by_session(_key(session), time.time()) if session else None
        return Visitor(user.workspace, Role(user.role), user.name, user.id, user.workspace_name) if user else None

    async def logout(self, session: str) -> None:
        await self._store.end_sessions(key=_key(session))

    async def devices(self, visitor: Visitor, session: str) -> list[dict[str, Any]]:
        here = _key(session)
        return [
            {"id": key[:16], "at": at, "device": device, "here": key == here}
            for key, at, device in await self._store.sessions(visitor.user)
        ]

    async def sign_out_everywhere(self, visitor: Visitor, device: str = "") -> str:
        user = await self._member(visitor, visitor.user)
        await self._store.end_sessions(user=user.id)
        await self.note(visitor, "signed out on all other devices")
        return await self._sign_in(user, device)

    async def is_password(self, visitor: Visitor, password: str) -> None:
        """Asked again before anything that cannot be undone."""
        if not await self._matches(password, (await self._member(visitor, visitor.user)).password):
            raise AccountProblem("Your password is not right.")

    async def change_password(self, visitor: Visitor, old: str, new: str, device: str = "") -> str:
        user = await self._member(visitor, visitor.user)
        if not await self._matches(old, user.password):
            raise AccountProblem("Your current password is not right.")
        self._check(user.name, user.email, new)
        user.password = await self._hash(new)
        await self._store.save_user(user)
        await self._store.end_sessions(user=user.id)
        await self.note(visitor, "changed their password")
        return await self._sign_in(user, device)

    async def reset(self, email: str, fresh: str) -> bool:
        user = await self._store.by_email(email.lower())
        if user is None:
            return False
        user.password = await self._hash(fresh)
        await self._store.save_user(user)
        await self._store.end_sessions(user=user.id)
        await self._store.note(user.workspace, "The server", f"reset the password of {user.name}")
        return True

    async def invite(self, visitor: Visitor, role: Role) -> str:
        invite = secrets.token_urlsafe(24)
        await self._store.add_invite(_key(invite), visitor.workspace, int(role), time.time() + INVITE_SECONDS)
        await self.note(visitor, f"made an invitation for a new {role.name.lower()}")
        return invite

    async def people(self, visitor: Visitor) -> list[dict[str, str]]:
        return [
            {"id": u.id, "name": u.name, "email": u.email, "role": Role(u.role).name.lower()}
            for u in await self._store.members(visitor.workspace)
        ]

    async def set_role(self, visitor: Visitor, user_id: str, role: Role) -> None:
        user = await self._member(visitor, user_id)
        if role != Role.OWNER:
            await self._keep_an_owner(visitor, user)
        user.role = int(role)
        await self._store.save_user(user)
        await self.note(visitor, f"made {user.name} {'an' if role != Role.VIEWER else 'a'} {role.name.lower()}")

    async def remove(self, visitor: Visitor, user_id: str) -> None:
        user = await self._member(visitor, user_id)
        await self._keep_an_owner(visitor, user)
        await self._store.remove_user(user.id)
        await self.note(visitor, f"removed {user.name}")

    async def note(self, visitor: Visitor, what: str) -> None:
        if visitor.user:
            await self._store.note(visitor.workspace, visitor.name, what)

    async def notes(self, visitor: Visitor) -> list[dict[str, Any]]:
        return [
            {"at": at, "who": who, "what": what} for at, who, what in await self._store.notes(visitor.workspace, 100)
        ]

    async def owns_live(self, visitor: Visitor) -> bool:
        """The live system was set up by whoever runs the server, so it belongs to the first workspace."""
        return visitor.workspace == await self._store.first_workspace()

    async def live_workspace(self) -> str:
        return await self._store.first_workspace() or ""

    async def _member(self, visitor: Visitor, user_id: str) -> User:
        found = next((u for u in await self._store.members(visitor.workspace) if u.id == user_id), None)
        if found is None:
            raise AccountProblem("There is no such person in your workspace.")
        return found

    async def _keep_an_owner(self, visitor: Visitor, leaving: User) -> None:
        owners = [u for u in await self._store.members(visitor.workspace) if u.role == Role.OWNER]
        if [u.id for u in owners] == [leaving.id]:
            raise AccountProblem("A workspace needs at least one owner.")

    async def _sign_in(self, user: User, device: str = "") -> str:
        session = secrets.token_urlsafe(32)
        await self._store.add_session(_key(session), user.id, time.time() + SESSION_SECONDS, device)
        await self._store.note(user.workspace, user.name, f"signed in{f' from {device}' if device else ''}")
        return session

    async def invite_company(self) -> str:
        """For whoever runs the server: one link that lets one new company start its own workspace."""
        invite = secrets.token_urlsafe(24)
        await self._store.add_invite(_key(invite), "", int(Role.OWNER), time.time() + INVITE_SECONDS)
        return f"{self._site}/#start-{invite}"

    @staticmethod
    def _check(name: str, email: str, password: str) -> None:
        if not name.strip():
            raise AccountProblem("Tell us your name.")
        if not _EMAIL.fullmatch(email):
            raise AccountProblem("That does not look like an email address.")
        if len(password) < MIN_PASSWORD:
            raise AccountProblem(f"Use a password with at least {MIN_PASSWORD} characters.")
        if password.lower() in {email.lower(), name.lower()} or len(set(password)) < 4:
            raise AccountProblem("That password is too easy to guess.")

    async def _hash(self, password: str) -> str:
        salt = secrets.token_bytes(16)
        async with self._hashing:
            return f"{salt.hex()}:{(await asyncio.to_thread(_stretch, password, salt)).hex()}"

    async def _matches(self, password: str, saved: str) -> bool:
        salt, expected = (bytes.fromhex(part) for part in saved.split(":"))
        async with self._hashing:
            return hmac.compare_digest(await asyncio.to_thread(_stretch, password, salt), expected)


def _stretch(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
