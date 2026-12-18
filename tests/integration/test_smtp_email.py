"""SmtpEmailSender phải gửi thật qua giao thức SMTP — kiểm bằng server SMTP thật trong test.

Không dùng mock: test mở socket TCP, nói SMTP tối thiểu và đọc đúng nội dung email.
"""

from __future__ import annotations

import socket
import threading
from email import message_from_bytes
from email import policy as email_policy

from app.core.config import Settings
from app.services.email import get_email_sender


class _SmtpServer(threading.Thread):
    """SMTP tối thiểu: 220/250/354/221, ghi lại DATA của message đầu tiên."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(1)
        self.port = self._socket.getsockname()[1]
        self.message = b""
        self.commands: list[str] = []

    def run(self) -> None:
        connection, _ = self._socket.accept()
        with connection, connection.makefile("rb") as stream:
            connection.sendall(b"220 test-smtp ESMTP\r\n")
            while True:
                raw = stream.readline()
                if not raw:
                    break
                line = raw.decode(errors="replace").strip()
                self.commands.append(line)
                upper = line.upper()
                if upper.startswith(("EHLO", "HELO")):
                    connection.sendall(b"250-test-smtp\r\n250 OK\r\n")
                elif upper.startswith(("MAIL FROM", "RCPT TO", "RSET", "NOOP")):
                    connection.sendall(b"250 OK\r\n")
                elif upper == "DATA":
                    connection.sendall(b"354 Start mail input\r\n")
                    chunks: list[bytes] = []
                    while True:
                        data_line = stream.readline()
                        if not data_line or data_line in {b".\r\n", b".\n"}:
                            break
                        chunks.append(data_line)
                    self.message = b"".join(chunks)
                    connection.sendall(b"250 OK queued\r\n")
                elif upper == "QUIT":
                    connection.sendall(b"221 Bye\r\n")
                    break
                else:
                    connection.sendall(b"250 OK\r\n")
        self._socket.close()


def _settings(port: int) -> Settings:
    return Settings(
        EMAIL_BACKEND="smtp",
        EMAIL_FROM="canh-bao@byvia.local",
        SMTP_HOST="127.0.0.1",
        SMTP_PORT=port,
        SMTP_SECURITY="none",
        SMTP_TIMEOUT_SECONDS=5,
        APP_ENV="test",
    )


async def test_smtp_sender_delivers_alert_message():
    server = _SmtpServer()
    server.start()
    try:
        sender = get_email_sender(_settings(server.port))
        await sender.send(
            to="ops@example.com",
            subject="[BINH YOUTUBE] Backup thất bại — byvia-20261218T000000Z",
            body="Không đẩy được backup lên S3.",
        )
        server.join(timeout=5)
    finally:
        if server.is_alive():
            server.join(timeout=1)

    commands = [command.upper() for command in server.commands]
    assert "MAIL FROM:<CANH-BAO@BYVIA.LOCAL>" in commands
    assert "RCPT TO:<OPS@EXAMPLE.COM>" in commands
    delivered = message_from_bytes(server.message, policy=email_policy.default)
    assert delivered["From"] == "canh-bao@byvia.local"
    assert delivered["To"] == "ops@example.com"
    assert "Backup thất bại" in delivered["Subject"]
    assert "Không đẩy được backup lên S3." in delivered.get_content()


def test_smtp_config_requires_host():
    settings = Settings(EMAIL_BACKEND="smtp", SMTP_HOST="", APP_ENV="test", DATABASE_URL="postgresql://x/y")
    try:
        settings.validate_for_startup()
    except RuntimeError as exc:
        assert "SMTP_HOST" in str(exc)
    else:
        raise AssertionError("phải từ chối EMAIL_BACKEND=smtp khi thiếu SMTP_HOST")


def test_smtp_security_none_rejected_in_production():
    settings = Settings(
        EMAIL_BACKEND="smtp",
        SMTP_HOST="smtp.example.com",
        SMTP_SECURITY="none",
        APP_ENV="production",
        DATABASE_URL="postgresql://x/y",
        SECRET_KEY="k" * 48,
        CORS_ORIGINS="https://app.example.com",
        GEMINI_API_KEY="k",
        STORAGE_BACKEND="s3",
        STORAGE_S3_BUCKET="bucket",
        RLS_SIGNING_KEY="r" * 40,
    )
    try:
        settings.validate_for_startup()
    except RuntimeError as exc:
        assert "SMTP_SECURITY" in str(exc)
    else:
        raise AssertionError("production không được dùng SMTP không mã hoá")
