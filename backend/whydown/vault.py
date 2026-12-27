"""Keeps a company's monitoring keys unreadable in the database and in backups."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


class CannotOpen(RuntimeError): ...


class Vault:
    def __init__(self, secret: str) -> None:
        self._box = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))

    def lock(self, text: str) -> str:
        return self._box.encrypt(text.encode()).decode()

    def open(self, text: str) -> str:
        try:
            return self._box.decrypt(text.encode()).decode()
        except InvalidToken as error:  # the secret key was changed or lost
            raise CannotOpen from error
