"""Cảnh báo khi diễn tập restore quá hạn, ghi `alert_deliveries` thật vào PostgreSQL.

Không mock: `send_alert` thật (kênh console), cooldown thật đọc từ bảng, thời gian bơm vào.
Điểm quan trọng: chỉ drill `ok` + `verified` mới làm mới tuổi; drill `failed`/`skipped` không được
che mất việc chưa có lần diễn tập thành công nào.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import Settings
from app.services.restore_monitor import check_restore_drill_staleness, restore_drill_health
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

pytestmark = pytest.mark.asyncio


def _settings(**overrides) -> Settings:
    base = {
        "APP_ENV": "test",
        "SECRET_KEY": "s" * 48,
        "RESTORE_DRILL_MAX_AGE_HOURS": 240,
        "RESTORE_DRILL_INTERVAL_HOURS": 168,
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


async def _insert_drill(
    factory,
    status: str,
    started_at: datetime,
    *,
    verified: bool | None = None,
    source_backup: str | None = "byvia-20261220T040609Z",
) -> str:
    from app.models.ops import RestoreDrill

    run_id = f"drill-{uuid.uuid4().hex[:10]}"
    async with factory() as session:
        session.add(
            RestoreDrill(
                run_id=run_id,
                source="file:///backup",
                source_backup=source_backup,
                status=status,
                started_at=started_at,
                finished_at=started_at + timedelta(seconds=1),
                duration_seconds=1.0,
                objects_restored=3,
                bytes_restored=1024,
                objects_verified=3 if status == "ok" else 0,
                verified=status == "ok" if verified is None else verified,
            )
        )
        await session.commit()
    return run_id


async def test_health_without_any_drill_is_stale(session_factory):
    async with session_factory() as session:
        health = await restore_drill_health(session, _settings())

    assert health.age_seconds is None
    assert health.stale is True
    assert health.max_age_hours == 240
    assert health.interval_hours == 168
    assert health.total_runs == 0


async def test_health_recent_success_is_fresh(session_factory):
    await _insert_drill(session_factory, "ok", datetime.now(UTC) - timedelta(days=2))
    async with session_factory() as session:
        health = await restore_drill_health(session, _settings())

    assert health.stale is False
    assert health.age_seconds is not None and 170000 < health.age_seconds < 176000
    assert health.last_success_backup == "byvia-20261220T040609Z"


async def test_health_old_success_is_stale(session_factory):
    await _insert_drill(session_factory, "ok", datetime.now(UTC) - timedelta(days=11))
    async with session_factory() as session:
        health = await restore_drill_health(session, _settings())

    assert health.stale is True


async def test_failed_and_unverified_drills_do_not_reset_age(session_factory):
    await _insert_drill(session_factory, "ok", datetime.now(UTC) - timedelta(days=11))
    await _insert_drill(session_factory, "failed", datetime.now(UTC) - timedelta(minutes=5))
    await _insert_drill(session_factory, "ok", datetime.now(UTC) - timedelta(minutes=3), verified=False)
    await _insert_drill(session_factory, "skipped", datetime.now(UTC) - timedelta(minutes=2))

    async with session_factory() as session:
        health = await restore_drill_health(session, _settings())

    assert health.stale is True, "chỉ drill ok + verified mới được coi là đã kiểm chứng"
    assert health.failed_runs == 1
    assert health.total_runs == 4


async def test_staleness_alert_is_sent_and_recorded(session_factory):
    await _insert_drill(session_factory, "ok", datetime.now(UTC) - timedelta(days=11))
    async with session_factory() as session:
        result = await check_restore_drill_staleness(session, _settings())

    assert result["health"]["stale"] is True
    assert result["alert"] is not None
    assert result["alert"]["sent"] is True

    from tests.conftest import admin_connection

    conn = await admin_connection()
    try:
        rows = await conn.fetch(
            "SELECT channel, severity, ok FROM alert_deliveries WHERE alert_key = 'restore.drill_overdue'"
        )
    finally:
        await conn.close()
    assert rows, "phải ghi lại lần gửi cảnh báo"
    assert rows[0]["channel"] == "console"
    assert rows[0]["severity"] == "warning"


async def test_no_alert_when_recent_success(session_factory):
    await _insert_drill(session_factory, "ok", datetime.now(UTC) - timedelta(hours=2))
    async with session_factory() as session:
        result = await check_restore_drill_staleness(session, _settings())

    assert result["health"]["stale"] is False
    assert result["alert"] is None
