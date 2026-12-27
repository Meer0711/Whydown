"""Sends the few emails Whydown needs: confirm an address, choose a new password, and tell the host."""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr

from whydown.settings import Settings

log = logging.getLogger("whydown")
TRIES, WAIT_SECONDS = 3, 15


class Mailer:
    """Any normal mail provider works. Without one, Whydown simply sends no email."""

    def __init__(self, host: str, port: int, user: str, password: str, sender: str) -> None:
        self._host, self._port, self._user, self._password, self._sender = host, port, user, password, sender

    @classmethod
    def from_settings(cls, s: Settings) -> Mailer | None:
        if not s.smtp_host or not s.mail_from:
            return None
        return cls(s.smtp_host, s.smtp_port, s.smtp_user, s.smtp_password.get_secret_value(), s.mail_from)

    async def send(self, to: str, subject: str, text: str) -> bool:
        letter = EmailMessage()
        # One line only, so a name can never smuggle in extra headers.
        letter["From"], letter["To"], letter["Subject"] = self._sender, to, " ".join(subject.split())
        letter["Date"] = formatdate()
        letter["Message-ID"] = make_msgid(domain=parseaddr(self._sender)[1].rpartition("@")[2] or None)
        letter.set_content(text)
        for attempt in range(TRIES):
            try:
                await asyncio.to_thread(self._deliver, letter)
                return True
            except (OSError, smtplib.SMTPException) as error:
                # The address and the text stay out of the log: the text can hold a sign-in link.
                log.warning("could not send an email (%s), try %d", type(error).__name__, attempt + 1)
                await asyncio.sleep(attempt * 2 + 0.2)
        return False

    def _deliver(self, letter: EmailMessage) -> None:
        secure = ssl.create_default_context()
        if self._port == 465:
            with smtplib.SMTP_SSL(self._host, self._port, timeout=WAIT_SECONDS, context=secure) as server:
                self._hand_over(server, letter)
            return
        with smtplib.SMTP(self._host, self._port, timeout=WAIT_SECONDS) as server:
            if self._port not in (25, 1025) or self._user:
                server.starttls(context=secure)  # never send a password over an open line
            self._hand_over(server, letter)

    def _hand_over(self, server: smtplib.SMTP, letter: EmailMessage) -> None:
        if self._user:
            server.login(self._user, self._password)
        server.send_message(letter)
