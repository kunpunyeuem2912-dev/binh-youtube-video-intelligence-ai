"""Cổng gửi email — Phase 1 chỉ log ra console, sẵn sàng cắm provider thật.

Thêm provider mới: implement `EmailSender` rồi đăng ký trong `_BACKENDS`.
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from typing import Protocol

from app.core.config import Settings

logger = logging.getLogger("app.email")


class EmailSender(Protocol):
    async def send(self, *, to: str, subject: str, body: str) -> None: ...


class ConsoleEmailSender:
    """Ghi nội dung email ra log (chỉ dùng ở dev/test)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def send(self, *, to: str, subject: str, body: str) -> None:
        logger.info(
            "email.console",
            extra={"mail_to": to, "mail_subject": subject, "mail_body": body},
        )


class SmtpEmailSender:
    """SMTP thật (stdlib), TLS mặc định. Dùng cho cảnh báo vận hành khi backup thất bại."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _send_sync(self, message: EmailMessage) -> None:
        settings = self.settings
        security = settings.SMTP_SECURITY.lower()
        timeout = settings.SMTP_TIMEOUT_SECONDS
        if security == "ssl":
            client: smtplib.SMTP = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=timeout)
        else:
            client = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=timeout)
        with client as smtp:
            if security == "starttls":
                smtp.starttls()
            if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            smtp.send_message(message)

    async def send(self, *, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.settings.EMAIL_FROM
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        await asyncio.to_thread(self._send_sync, message)
        logger.info("email.smtp", extra={"mail_to": to, "mail_subject": subject})


class DisabledEmailSender:
    async def send(self, *, to: str, subject: str, body: str) -> None:
        logger.warning("email.disabled provider=%s", type(self).__name__)


_BACKENDS: dict[str, type] = {
    "console": ConsoleEmailSender,
    "smtp": SmtpEmailSender,
    "disabled": DisabledEmailSender,
}


def get_email_sender(settings: Settings) -> EmailSender:
    backend = _BACKENDS.get(settings.EMAIL_BACKEND.lower())
    if backend is None:
        raise RuntimeError(f"EMAIL_BACKEND không hỗ trợ: {settings.EMAIL_BACKEND}")
    sender: EmailSender = backend(settings)
    return sender
