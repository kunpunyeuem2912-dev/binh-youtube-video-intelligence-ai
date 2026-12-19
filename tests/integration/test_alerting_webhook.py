"""Kênh cảnh báo webhook/Slack: gửi HTTP thật tới receiver thật, kiểm HMAC thật.

Receiver là `ThreadingHTTPServer` trong tiến trình test (không phải mock thư viện): nó nhận request
HTTP thật, ghi lại body/header để test đối chiếu chữ ký và payload.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from app.core.config import Settings
from app.services.alerting import Alert, send_alert

pytestmark = pytest.mark.asyncio

SECRET = "webhook-secret-for-tests"


class _Recorder(BaseHTTPRequestHandler):
    received: list[dict] = []
    status_code = 200

    def do_POST(self):  # noqa: N802 - interface của BaseHTTPRequestHandler
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        type(self).received.append(
            {
                "path": self.path,
                "body": body,
                "signature": self.headers.get("X-BYVIA-Signature-256"),
                "content_type": self.headers.get("Content-Type"),
            }
        )
        self.send_response(type(self).status_code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *args):  # pragma: no cover - im lặng khi test
        pass


@pytest.fixture
def receiver():
    _Recorder.received = []
    _Recorder.status_code = 200
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", _Recorder
    finally:
        server.shutdown()
        server.server_close()


def _settings(base_url: str, **overrides) -> Settings:
    values = {
        "APP_ENV": "test",
        "SECRET_KEY": "s" * 48,
        "ALERT_CHANNELS": "webhook,slack",
        "ALERT_WEBHOOK_URL": f"{base_url}/webhook",
        "ALERT_WEBHOOK_SECRET": SECRET,
        "SLACK_WEBHOOK_URL": f"{base_url}/slack",
        "ALERT_COOLDOWN_MINUTES": 0,
    }
    values.update(overrides)
    return Settings(**values)


async def test_webhook_delivery_is_signed_and_recorded(receiver):
    base_url, recorder = receiver
    alert = Alert(key="test.webhook", severity="critical", title="Sự cố", body="chi tiết")

    result = await send_alert(alert, _settings(base_url), now=datetime.now(UTC))

    assert result["sent"] is True
    webhook = next(item for item in recorder.received if item["path"] == "/webhook")
    expected = "sha256=" + hmac.new(SECRET.encode(), webhook["body"], hashlib.sha256).hexdigest()
    assert webhook["signature"] == expected
    payload = json.loads(webhook["body"])
    assert payload["alert_key"] == "test.webhook"
    assert payload["severity"] == "critical"
    assert payload["title"] == "Sự cố"

    from tests.conftest import admin_connection

    conn = await admin_connection()
    try:
        rows = await conn.fetch(
            "SELECT channel, ok FROM alert_deliveries WHERE alert_key = 'test.webhook' ORDER BY channel"
        )
    finally:
        await conn.close()
    assert [row["channel"] for row in rows] == ["slack", "webhook"]
    assert all(row["ok"] for row in rows)


async def test_slack_payload_uses_slack_shape(receiver):
    base_url, recorder = receiver
    alert = Alert(key="test.slack", severity="warning", title="Cảnh báo", body="nội dung")

    await send_alert(alert, _settings(base_url), now=datetime.now(UTC))

    slack = next(item for item in recorder.received if item["path"] == "/slack")
    payload = json.loads(slack["body"])
    assert "text" in payload
    assert payload["attachments"][0]["color"] in {"danger", "warning", "good"}
    assert "Cảnh báo" in payload["text"]
    assert slack["signature"] is None, "Slack không dùng HMAC của ta"


async def test_failing_endpoint_is_recorded_as_failed_without_raising(receiver):
    base_url, recorder = receiver
    recorder.status_code = 500
    alert = Alert(key="test.failure", severity="critical", title="Sự cố", body="chi tiết")

    result = await send_alert(
        alert,
        _settings(base_url, ALERT_CHANNELS="webhook"),
        now=datetime.now(UTC),
    )

    assert result["sent"] is False
    assert result["channels"]["webhook"]["ok"] is False
    assert "500" in result["channels"]["webhook"]["detail"]

    from tests.conftest import admin_connection

    conn = await admin_connection()
    try:
        row = await conn.fetchrow("SELECT ok, detail FROM alert_deliveries WHERE alert_key = 'test.failure'")
    finally:
        await conn.close()
    assert row["ok"] is False
    assert "500" in row["detail"]


async def test_unreachable_endpoint_does_not_break_caller(receiver):
    alert = Alert(key="test.unreachable", severity="critical", title="Sự cố", body="chi tiết")
    settings = _settings(
        "http://127.0.0.1:9",  # cổng discard, gần như chắc chắn từ chối kết nối
        ALERT_CHANNELS="webhook",
        ALERT_WEBHOOK_TIMEOUT_SECONDS=2,
    )

    result = await send_alert(alert, settings, now=datetime.now(UTC))

    assert result["sent"] is False
    assert result["channels"]["webhook"]["ok"] is False
