"""Theo dõi tuổi backup + cảnh báo quá hạn, ghi `alert_deliveries` thật vào PostgreSQL.

Không mock: `send_alert` thật (kênh console), cooldown thật đọc từ bảng, thời gian được bơm vào
để không phải chờ.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import Settings
from app.services.alerting import Alert, send_alert
from app.services.backup_monitor import backup_health, check_backup_staleness
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

pytestmark = pytest.mark.asyncio


def _settings(**overrides) -> Settings:
    base = {
        "APP_ENV": "test",
        "SECRET_KEY": "s" * 48,
        "BACKUP_MAX_AGE_HOURS": 30,
        "ALERT_CHANNELS": "console",
        "ALERT_COOLDOWN_MINUTES": 30,
    }
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
async def session_factory():
    import os

    engine = create_async_engine(os.environ["WORKER_DATABASE_URL"])
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


async def _insert_run(factory, status: str, started_at: datetime) -> str:
    from app.models.ops import BackupRun

    run_id = f"byvia-{uuid.uuid4().hex[:10]}"
    async with factory() as session:
        session.add(
            BackupRun(
                run_id=run_id,
                status=status,
                started_at=started_at,
                finished_at=started_at + timedelta(seconds=2),
                duration_seconds=2.0,
                object_count=5,
                total_bytes=2048,
            )
        )
        await session.commit()
    return run_id


async def test_health_without_any_run_is_stale(session_factory):
    async with session_factory() as session:
        health = await backup_health(session, _settings())
    assert health.age_seconds is None
    assert health.stale is True
    assert health.total_runs == 0


async def test_health_recent_success_is_fresh(session_factory):
    await _insert_run(session_factory, "ok", datetime.now(UTC) - timedelta(hours=1))
    async with session_factory() as session:
        health = await backup_health(session, _settings())
    assert health.stale is False
    assert 3500 < health.age_seconds < 3700
    assert health.last_success_at is not None


async def test_health_old_success_is_stale(session_factory):
    await _insert_run(session_factory, "ok", datetime.now(UTC) - timedelta(hours=40))
    async with session_factory() as session:
        health = await backup_health(session, _settings())
    assert health.stale is True
    assert health.max_age_hours == 30


async def test_failed_run_does_not_reset_age(session_factory):
    await _insert_run(session_factory, "ok", datetime.now(UTC) - timedelta(hours=40))
    await _insert_run(session_factory, "failed", datetime.now(UTC) - timedelta(minutes=1))
    async with session_factory() as session:
        health = await backup_health(session, _settings())
    assert health.stale is True, "lượt thất bại không được coi là backup mới"
    assert health.failed_runs == 1
    assert health.total_runs == 2


async def test_staleness_alert_is_sent_and_recorded(session_factory):
    await _insert_run(session_factory, "ok", datetime.now(UTC) - timedelta(hours=50))
    async with session_factory() as session:
        result = await check_backup_staleness(session, _settings())

    assert result["health"]["stale"] is True
    assert result["alert"] is not None
    assert result["alert"]["sent"] is True

    from tests.conftest import admin_connection

    conn = await admin_connection()
    try:
        rows = await conn.fetch(
            "SELECT alert_key, channel, ok FROM alert_deliveries WHERE alert_key = 'backup.stale'"
        )
    finally:
        await conn.close()
    assert rows, "phải ghi lại lần gửi cảnh báo"
    assert rows[0]["channel"] == "console"
    assert rows[0]["ok"] is True


async def test_alert_cooldown_prevents_duplicate_delivery(session_factory):
    await _insert_run(session_factory, "ok", datetime.now(UTC) - timedelta(hours=50))
    async with session_factory() as session:
        first = await check_backup_staleness(session, _settings())
        second = await check_backup_staleness(session, _settings())

    assert first["alert"]["sent"] is True
    assert second["alert"]["sent"] is False
    assert second["alert"]["skipped"] == "cooldown"


async def test_no_alert_when_backup_is_fresh(session_factory):
    await _insert_run(session_factory, "ok", datetime.now(UTC) - timedelta(hours=2))
    async with session_factory() as session:
        result = await check_backup_staleness(session, _settings())
    assert result["alert"] is None


async def test_cooldown_expires_so_next_incident_alerts_again(session_factory):
    settings = _settings(ALERT_COOLDOWN_MINUTES=1)
    alert = Alert(key="test.cooldown", severity="warning", title="Thử", body="nội dung")
    base = datetime.now(UTC)
    first = await send_alert(alert, settings, now=base - timedelta(minutes=5))
    second = await send_alert(alert, settings, now=base - timedelta(minutes=4, seconds=30))
    third = await send_alert(alert, settings, now=base)

    assert first["sent"] is True
    assert second["sent"] is False
    assert third["sent"] is True


async def test_console_channel_logs_critical(session_factory):
    alert = Alert(key="test.log", severity="critical", title="Sự cố", body="chi tiết")
    logger = logging.getLogger("app.alert")
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    logger.addHandler(handler)
    try:
        result = await send_alert(alert, _settings(), session_factory=session_factory)
    finally:
        logger.removeHandler(handler)

    assert result["sent"] is True
    assert any(record.getMessage() == "alert.console" for record in records)
