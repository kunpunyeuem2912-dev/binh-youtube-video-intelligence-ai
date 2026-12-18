"""Cổng gửi email — Phase 1 chỉ log ra console, sẵn sàng cắm provider thật.

Thêm provider mới: implement `EmailSender` rồi đăng ký trong `_BACKENDS`.
"""

from __future__ import annotations

import logging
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


class DisabledEmailSender:
    async def send(self, *, to: str, subject: str, body: str) -> None:
        logger.warning("email.disabled provider=%s", type(self).__name__)


_BACKENDS: dict[str, type] = {
    "console": ConsoleEmailSender,
    "disabled": DisabledEmailSender,
}


def get_email_sender(settings: Settings) -> EmailSender:
    backend = _BACKENDS.get(settings.EMAIL_BACKEND.lower())
    if backend is None:
        raise RuntimeError(f"EMAIL_BACKEND không hỗ trợ: {settings.EMAIL_BACKEND}")
    sender: EmailSender = backend(settings)
    return sender
