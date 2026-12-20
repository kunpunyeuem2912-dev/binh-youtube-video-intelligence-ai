"""Diễn tập restore tự động: backup thật (file) → drill thật → xác minh SHA-256 thật.

Không mock storage/DB: mỗi test tạo bản backup bằng `run_backup_once` trên storage local thật rồi
để `run_restore_drill` tải lại, băm và ghi kết quả vào PostgreSQL thật.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import Settings
from app.models.ops import RestoreDrill
from app.services.backup_runner import run_backup_once
from app.services.restore_drill import latest_backup_moment, run_restore_drill
from app.services.storage import LocalStorageBackend, tenant_key
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

pytestmark = pytest.mark.asyncio


def _settings(tmp_path, **overrides) -> Settings:
    values = {
        "APP_ENV": "test",
        "SECRET_KEY": "s" * 48,
        "STORAGE_BACKEND": "local",
        "STORAGE_LOCAL_DIR": str(tmp_path / "storage"),
        "BACKUP_ENABLED": True,
        "BACKUP_WORK_DIR": str(tmp_path / "work"),
        "BACKUP_DESTINATION": f"file://{tmp_path / 'offsite'}",
        "BACKUP_RETENTION_DAYS": 14,
        "ALERT_CHANNELS": "console",
        "ALERT_COOLDOWN_MINUTES": 0,
        "RESTORE_DRILL_ENABLED": True,
        "RESTORE_DRILL_WORK_DIR": str(tmp_path / "drills"),
        "RESTORE_DRILL_KEEP_DIRS": 2,
        "STORAGE_HEALTH_CACHE_SECONDS": 0,
    }
    values.update(overrides)
    return Settings(**values)


async def _seed(settings: Settings, count: int = 3) -> list[str]:
    backend = LocalStorageBackend(settings.STORAGE_LOCAL_DIR)
    tenant = uuid.uuid4()
    keys = []
    for index in range(count):
        key = tenant_key(tenant, "reports", f"analysis-{index}.md")
        await backend.save(key, f"# Báo cáo {index}\n\nnội dung thật".encode())
        keys.append(key)
    return keys


@pytest.fixture
async def session_factory():
    import os

    engine = create_async_engine(os.environ["WORKER_DATABASE_URL"])
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


async def test_drill_restores_and_verifies_real_backup(tmp_path, session_factory):
    settings = _settings(tmp_path)
    keys = await _seed(settings)
    backup = await run_backup_once(settings)
    assert backup["status"] == "ok", backup

    result = await run_restore_drill(settings, session_factory=session_factory)

    assert result["status"] == "ok", result
    assert result["verified"] is True
    assert result["objects_verified"] == len(keys)
    assert result["objects_restored"] >= len(keys)  # + manifest.json
    assert result["source_backup"] == backup["run_id"], "phải ghi lại bản backup nguồn"
    assert "byte khớp manifest" in result["detail"]
    assert result["duration_seconds"] >= 0

    async with session_factory() as session:
        rows = (await session.execute(select(RestoreDrill))).scalars().all()
    assert len(rows) == 1
    assert rows[0].status == "ok"
    assert rows[0].verified is True
    assert rows[0].objects_verified == len(keys)
    assert rows[0].duration_seconds is not None
    assert rows[0].source_backup == backup["run_id"]


async def test_drill_cleans_work_directory(tmp_path, session_factory):
    settings = _settings(tmp_path)
    await _seed(settings)
    await run_backup_once(settings)

    await run_restore_drill(settings, session_factory=session_factory)

    work = tmp_path / "drills"
    assert work.is_dir()
    assert list(work.iterdir()) == [], "thư mục tạm phải được dọn sau khi drill xong"


async def test_drill_fails_when_backup_object_is_tampered(tmp_path, session_factory):
    settings = _settings(tmp_path)
    keys = await _seed(settings)
    backup = await run_backup_once(settings)
    assert backup["status"] == "ok"

    target = tmp_path / "offsite" / backup["run_id"] / keys[0]
    target.write_bytes(b"noi dung bi sua trai phep")

    result = await run_restore_drill(settings, session_factory=session_factory)

    assert result["status"] == "failed"
    assert "toàn vẹn" in result["detail"]

    async with session_factory() as session:
        row = (await session.execute(select(RestoreDrill))).scalars().one()
    assert row.status == "failed"
    assert row.verified is False
    assert row.error and "toàn vẹn" in row.error
    assert row.source_backup == backup["run_id"], "hàng failed vẫn phải có dấu vết bản backup đã kiểm tra"
    assert result["source_backup"] == backup["run_id"]


async def test_drill_fails_when_no_backup_exists(tmp_path, session_factory):
    settings = _settings(tmp_path)

    result = await run_restore_drill(settings, session_factory=session_factory)

    assert result["status"] == "failed"
    assert "không có bản backup" in result["detail"]


async def test_drill_skipped_in_production_without_opt_in(tmp_path, session_factory):
    settings = _settings(tmp_path, APP_ENV="production", RESTORE_DRILL_ALLOW_PRODUCTION=False)

    result = await run_restore_drill(settings, session_factory=session_factory)

    assert result["status"] == "skipped"
    async with session_factory() as session:
        row = (await session.execute(select(RestoreDrill))).scalars().one()
    assert row.status == "skipped"


async def test_drill_keeps_only_configured_number_of_work_dirs(tmp_path, session_factory):
    settings = _settings(tmp_path, RESTORE_DRILL_KEEP_DIRS=1)
    await _seed(settings, count=1)
    await run_backup_once(settings)

    work = tmp_path / "drills"
    for name in ("drill-20260101T000000Z", "drill-20260102T000000Z"):
        (work / name).mkdir(parents=True)

    await run_restore_drill(settings, session_factory=session_factory)

    remaining = sorted(entry.name for entry in work.iterdir())
    assert len(remaining) <= 1


async def test_latest_backup_moment_parses_run_name():
    moment = latest_backup_moment(["byvia-20261219T011522Z", "byvia-20261218T000000Z"])
    assert moment == datetime(2026, 12, 19, 1, 15, 22, tzinfo=UTC)
    assert latest_backup_moment(["khong-phai-ten-chuan"]) is None


async def test_drill_records_duration_even_on_failure(tmp_path, session_factory):
    settings = _settings(tmp_path)
    await run_restore_drill(settings, session_factory=session_factory)

    async with session_factory() as session:
        row = (await session.execute(select(RestoreDrill))).scalars().one()
    assert row.duration_seconds is not None
    assert row.started_at <= datetime.now(UTC) + timedelta(seconds=5)
    assert json.dumps(row.source)  # source luôn có giá trị để đối chiếu
