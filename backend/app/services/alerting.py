"""Gửi cảnh báo vận hành qua nhiều kênh: email, webhook JSON, Slack incoming webhook.

Mọi cảnh báo đều được ghi vào `alert_deliveries` (kênh, kết quả, lỗi) để:

- chống spam bằng cooldown theo `alert_key` (`ALERT_COOLDOWN_MINUTES`);
- chứng minh cảnh báo không im lặng: có bản ghi `ok=false` kèm lỗi thay vì nuốt exception.

Kênh webhook ký HMAC-SHA256 trên body (`X-BYVIA-Signature-256`) khi có `ALERT_WEBHOOK_SECRET`,
nên phía nhận kiểm được nguồn gửi. Payload là JSON thuần, không chứa secret hay DSN.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.session import ROLE_WORKER, get_session_factory
from app.models.ops import AlertDelivery
from app.services.email import get_email_sender

logger = logging.getLogger("app.alert")

SEVERITIES = {"critical", "warning", "info"}


@dataclass(frozen=True)
class Alert:
    key: str
    severity: str
    title: str
    body: str
    context: dict[str, Any] = field(default_factory=dict)

    def as_payload(self, settings: Settings) -> dict[str, Any]:
        return {
            "source": "byvia",
            "alert_key": self.key,
            "severity": self.severity,
            "title": self.title,
            "body": self.body,
            "env": settings.APP_ENV,
            "app": settings.APP_NAME,
            "sent_at": datetime.now(UTC).isoformat(),
            "context": self.context,
        }


class AlertChannel(Protocol):
    name: str

    async def send(self, alert: Alert, settings: Settings) -> None: ...


class ConsoleChannel:
    name = "console"

    async def send(self, alert: Alert, settings: Settings) -> None:
        logger.warning(
            "alert.console",
            extra={"alert_key": alert.key, "severity": alert.severity, "title": alert.title},
        )


class EmailChannel:
    name = "email"

    async def send(self, alert: Alert, settings: Settings) -> None:
        recipient = settings.BACKUP_ALERT_EMAIL.strip()
        if not recipient:
            raise RuntimeError("BACKUP_ALERT_EMAIL rỗng nên không gửi được email cảnh báo")
        sender = get_email_sender(settings)
        await sender.send(
            to=recipient,
            subject=f"[{settings.APP_NAME}] {alert.title}",
            body=alert.body,
        )


class WebhookChannel:
    """POST JSON tới `ALERT_WEBHOOK_URL`; ký HMAC nếu có secret."""

    name = "webhook"

    async def send(self, alert: Alert, settings: Settings) -> None:
        url = settings.ALERT_WEBHOOK_URL.strip()
        if not url:
            raise RuntimeError("ALERT_WEBHOOK_URL rỗng")
        body = json.dumps(alert.as_payload(settings), ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "byvia-alert/1"}
        if settings.ALERT_WEBHOOK_SECRET:
            digest = hmac.new(settings.ALERT_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
            headers["X-BYVIA-Signature-256"] = f"sha256={digest}"
        async with httpx.AsyncClient(timeout=settings.ALERT_WEBHOOK_TIMEOUT_SECONDS) as client:
            response = await client.post(url, content=body, headers=headers)
            response.raise_for_status()


class SlackChannel:
    """Slack incoming webhook: payload `text` + `attachments` (tương thích Block Kit cơ bản)."""

    name = "slack"

    async def send(self, alert: Alert, settings: Settings) -> None:
        url = settings.SLACK_WEBHOOK_URL.strip()
        if not url:
            raise RuntimeError("SLACK_WEBHOOK_URL rỗng")
        emoji = {"critical": ":rotating_light:", "warning": ":warning:", "info": ":information_source:"}
        payload = {
            "text": f"{emoji.get(alert.severity, '')} [{alert.severity.upper()}] {alert.title}",
            "attachments": [
                {
                    "color": {"critical": "danger", "warning": "warning"}.get(alert.severity, "good"),
                    "title": alert.title,
                    "text": alert.body,
                    "footer": f"byvia • {alert.key} • {settings.APP_ENV}",
                }
            ],
        }
        async with httpx.AsyncClient(timeout=settings.ALERT_WEBHOOK_TIMEOUT_SECONDS) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()


CHANNELS: dict[str, type] = {
    "console": ConsoleChannel,
    "email": EmailChannel,
    "webhook": WebhookChannel,
    "slack": SlackChannel,
}


def enabled_channels(settings: Settings) -> list[str]:
    names = settings.alert_channels()
    unknown = [name for name in names if name not in CHANNELS]
    if unknown:
        raise RuntimeError(f"ALERT_CHANNELS có kênh không hỗ trợ: {unknown}")
    return names


async def _recent_delivery(
    session: AsyncSession, key: str, now: datetime, cooldown: timedelta
) -> AlertDelivery | None:
    return (
        await session.execute(
            select(AlertDelivery)
            .where(
                AlertDelivery.alert_key == key,
                AlertDelivery.ok.is_(True),
                AlertDelivery.created_at >= now - cooldown,
            )
            .order_by(AlertDelivery.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def send_alert(
    alert: Alert,
    settings: Settings,
    *,
    now: datetime | None = None,
    channels: Iterable[str] | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> dict[str, Any]:
    """Gửi cảnh báo tới các kênh bật; trả tổng hợp kết quả, không ném lỗi ra ngoài.

    Cooldown áp dụng theo `alert.key`: nếu đã gửi thành công trong `ALERT_COOLDOWN_MINUTES`
    thì bỏ qua (tránh một sự cố kéo dài làm ngập kênh nhận).
    """
    if alert.severity not in SEVERITIES:
        raise ValueError(f"severity không hợp lệ: {alert.severity}")
    moment = now or datetime.now(UTC)
    names = list(channels) if channels is not None else enabled_channels(settings)
    factory = session_factory or get_session_factory(ROLE_WORKER)
    result: dict[str, Any] = {"key": alert.key, "sent": False, "channels": {}, "skipped": None}

    async with factory() as session:
        cooldown = timedelta(minutes=max(0, settings.ALERT_COOLDOWN_MINUTES))
        if cooldown and await _recent_delivery(session, alert.key, moment, cooldown) is not None:
            result["skipped"] = "cooldown"
            logger.info("alert.cooldown", extra={"alert_key": alert.key})
            return result

        for name in names:
            channel = CHANNELS[name]()
            try:
                await channel.send(alert, settings)
                ok, detail = True, None
            except Exception as exc:  # noqa: BLE001 - kênh lỗi không được chặn kênh khác
                ok, detail = False, f"{type(exc).__name__}: {exc}"[:300]
                logger.error(
                    "alert.channel_failed",
                    extra={"alert_key": alert.key, "channel": name, "error": detail},
                )
            session.add(
                AlertDelivery(
                    alert_key=alert.key,
                    channel=name,
                    severity=alert.severity,
                    ok=ok,
                    detail=detail,
                    created_at=moment,
                )
            )
            result["channels"][name] = {"ok": ok, "detail": detail}
            result["sent"] = result["sent"] or ok
        await session.commit()

    logger.info(
        "alert.dispatched",
        extra={
            "alert_key": alert.key,
            "severity": alert.severity,
            "sent": result["sent"],
            "channels": list(result["channels"]),
        },
    )
    return result


async def recent_alerts(
    limit: int = 20,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> list[AlertDelivery]:
    factory = session_factory or get_session_factory(ROLE_WORKER)
    async with factory() as session:
        return list(
            (
                await session.execute(
                    select(AlertDelivery).order_by(AlertDelivery.created_at.desc()).limit(limit)
                )
            )
            .scalars()
            .all()
        )


__all__ = [
    "Alert",
    "AlertChannel",
    "CHANNELS",
    "enabled_channels",
    "recent_alerts",
    "send_alert",
]
