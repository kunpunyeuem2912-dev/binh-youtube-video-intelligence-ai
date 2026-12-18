"""P5-R1: backup tự động ra đích ngoài — kiểm bằng file/S3 thật, không mock.

Mỗi test dùng storage local thật + PostgreSQL thật (advisory lock thật). Test S3 chỉ chạy khi
có `TEST_S3_ENDPOINT`.
"""

from __future__ import annotations

import logging
import os
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import Settings
from app.services.backup_destination import run_name
from app.services.backup_runner import BACKUP_LOCK_ID, run_backup_once
from app.services.storage import LocalStorageBackend, tenant_key
from app.services.storage_backup import restore_storage, verify_backup
from sqlalchemy import text

S3_ENDPOINT = os.environ.get("TEST_S3_ENDPOINT", "")
S3_BUCKET = os.environ.get("TEST_S3_BUCKET", "byvia-test")
S3_ACCESS_KEY = os.environ.get("TEST_S3_ACCESS_KEY", "s3mock")
S3_SECRET_KEY = os.environ.get("TEST_S3_SECRET_KEY", "s3mock")


@contextmanager
def capture_logs(logger_name: str, level: int = logging.INFO):
    """Gắn handler trực tiếp vào logger của app: `configure_logging` thay handler root nên caplog
    không bắt được record của app."""
    records: list[logging.LogRecord] = []
    logger = logging.getLogger(logger_name)
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    previous_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(level)
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


@pytest.fixture(scope="module", autouse=True)
def _ensure_s3_bucket():
    if not S3_ENDPOINT:
        yield
        return
    import boto3
    from botocore.exceptions import ClientError

    client = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name="us-east-1",
    )
    try:
        client.head_bucket(Bucket=S3_BUCKET)
    except ClientError:
        client.create_bucket(Bucket=S3_BUCKET)
    yield


def _settings(tmp_path, **overrides) -> Settings:
    values = {
        "APP_ENV": "test",
        "STORAGE_BACKEND": "local",
        "STORAGE_LOCAL_DIR": str(tmp_path / "storage"),
        "BACKUP_ENABLED": True,
        "BACKUP_WORK_DIR": str(tmp_path / "work"),
        "BACKUP_DESTINATION": f"file://{tmp_path / 'offsite'}",
        "BACKUP_RETENTION_DAYS": 14,
        "BACKUP_ALERT_EMAIL": "",
        "EMAIL_BACKEND": "console",
        "STORAGE_HEALTH_CACHE_SECONDS": 0,
    }
    values.update(overrides)
    return Settings(**values)


async def _seed_objects(settings: Settings, count: int = 2) -> list[str]:
    backend = LocalStorageBackend(settings.STORAGE_LOCAL_DIR)
    tenant = uuid.uuid4()
    keys = []
    for index in range(count):
        key = tenant_key(tenant, "reports", f"analysis-{index}.md")
        await backend.save(key, f"# Báo cáo {index}\n\nnội dung thật".encode())
        keys.append(key)
    return keys


async def test_backup_pushes_verifiable_copy_to_external_directory(tmp_path):
    settings = _settings(tmp_path)
    keys = await _seed_objects(settings)

    status = await run_backup_once(settings)

    assert status["status"] == "ok", status
    assert status["object_count"] == len(keys)
    assert status["destination_kind"] == "file"
    pushed = tmp_path / "offsite" / status["run_id"]
    assert pushed.is_dir()
    verification = await verify_backup(pushed)
    assert verification["ok"] is True
    assert verification["object_count"] == len(keys)
    assert (tmp_path / "work" / "last_status.json").is_file()


async def test_external_copy_can_restore_after_primary_storage_loss(tmp_path):
    settings = _settings(tmp_path)
    keys = await _seed_objects(settings, count=1)
    status = await run_backup_once(settings)
    assert status["status"] == "ok", status

    primary = LocalStorageBackend(settings.STORAGE_LOCAL_DIR)
    original = await primary.read(keys[0])
    await primary.delete(keys[0])
    assert await primary.list() == []

    restored = await restore_storage(primary, tmp_path / "offsite" / status["run_id"])
    assert restored["restored"] == 1
    assert await primary.read(keys[0]) == original


async def test_backup_prunes_runs_older_than_retention(tmp_path):
    settings = _settings(tmp_path, BACKUP_RETENTION_DAYS=7)
    await _seed_objects(settings)
    offsite = tmp_path / "offsite"
    old_run = offsite / run_name(datetime.now(UTC) - timedelta(days=30))
    old_run.mkdir(parents=True)
    (old_run / "manifest.json").write_text("{}", "utf-8")
    recent_run = offsite / run_name(datetime.now(UTC) - timedelta(days=2))
    recent_run.mkdir(parents=True)
    (recent_run / "manifest.json").write_text("{}", "utf-8")

    status = await run_backup_once(settings)

    assert status["status"] == "ok", status
    assert old_run.name in status["removed_runs"]
    assert not old_run.exists()
    assert recent_run.exists()
    assert status["run_id"] in status["kept_runs"]


async def test_backup_failure_sends_alert_email(tmp_path):
    blocker = tmp_path / "offsite-blocked"
    blocker.write_text("file chặn thư mục", "utf-8")
    settings = _settings(
        tmp_path,
        BACKUP_DESTINATION=f"file://{blocker}",
        BACKUP_ALERT_EMAIL="ops@example.com",
    )
    await _seed_objects(settings)

    with capture_logs("app.email") as records:
        status = await run_backup_once(settings)

    assert status["status"] == "failed"
    assert "StorageError" in status["error"]
    alerts = [record for record in records if record.getMessage() == "email.console"]
    assert alerts, "phải gửi cảnh báo khi backup thất bại"
    assert alerts[0].mail_to == "ops@example.com"
    assert "Backup thất bại" in alerts[0].mail_subject

    stored = (tmp_path / "work" / "last_status.json").read_text("utf-8")
    assert '"failed"' in stored


async def test_backup_without_alert_email_still_logs_failure(tmp_path):
    blocker = tmp_path / "offsite-blocked-2"
    blocker.write_text("x", "utf-8")
    settings = _settings(tmp_path, BACKUP_DESTINATION=f"file://{blocker}")
    await _seed_objects(settings)

    with capture_logs("app.backup", logging.WARNING) as records:
        status = await run_backup_once(settings)

    assert status["status"] == "failed"
    skipped = [r for r in records if r.getMessage() == "backup.alert_skipped"]
    assert skipped, "không có email cảnh báo thì phải ghi log rõ"


async def test_backup_skips_when_another_instance_holds_lock(tmp_path):
    from app.db.session import ROLE_WORKER, get_engine

    settings = _settings(tmp_path)
    await _seed_objects(settings)

    engine = get_engine(ROLE_WORKER)
    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": BACKUP_LOCK_ID})
        try:
            status = await run_backup_once(settings)
        finally:
            await connection.scalar(text("SELECT pg_advisory_unlock(:key)"), {"key": BACKUP_LOCK_ID})

    assert status["status"] == "skipped"
    assert not (tmp_path / "offsite" / status["run_id"]).exists()


@pytest.mark.skipif(not S3_ENDPOINT, reason="cần S3 thật: đặt TEST_S3_ENDPOINT")
async def test_backup_to_s3_destination_and_prune(tmp_path):
    settings = _settings(
        tmp_path,
        BACKUP_DESTINATION=f"s3://{S3_BUCKET}/byvia-backups",
        BACKUP_S3_ENDPOINT=S3_ENDPOINT,
        BACKUP_S3_ACCESS_KEY=S3_ACCESS_KEY,
        BACKUP_S3_SECRET_KEY=S3_SECRET_KEY,
        BACKUP_S3_REGION="us-east-1",
        BACKUP_S3_SSE="AES256",
        STORAGE_S3_TIMEOUT_SECONDS=5,
        BACKUP_RETENTION_DAYS=7,
    )
    keys = await _seed_objects(settings)

    status = await run_backup_once(settings)
    assert status["status"] == "ok", status
    assert status["destination_kind"] == "s3"
    assert status["files_pushed"] == len(keys) + 1  # + manifest.json

    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name="us-east-1",
    )
    listed = client.list_objects_v2(Bucket=S3_BUCKET, Prefix=f"byvia-backups/{status['run_id']}/")
    contents = listed.get("Contents", [])
    assert len(contents) == len(keys) + 1
    head = client.head_object(Bucket=S3_BUCKET, Key=contents[0]["Key"])
    assert head["ServerSideEncryption"] == "AES256"

    old_run = run_name(datetime.now(UTC) - timedelta(days=30))
    client.put_object(Bucket=S3_BUCKET, Key=f"byvia-backups/{old_run}/manifest.json", Body=b"{}")
    second = await run_backup_once(settings)
    assert second["status"] == "ok", second
    assert old_run in second["removed_runs"]
    remaining = client.list_objects_v2(Bucket=S3_BUCKET, Prefix=f"byvia-backups/{old_run}/")
    assert remaining.get("Contents", []) == []


@pytest.mark.skipif(not S3_ENDPOINT, reason="cần S3 thật: đặt TEST_S3_ENDPOINT")
async def test_backup_to_missing_bucket_reports_clear_error(tmp_path):
    missing = f"byvia-nobucket-{uuid.uuid4().hex[:8]}"
    settings = _settings(
        tmp_path,
        BACKUP_DESTINATION=f"s3://{missing}/byvia-backups",
        BACKUP_S3_ENDPOINT=S3_ENDPOINT,
        BACKUP_S3_ACCESS_KEY=S3_ACCESS_KEY,
        BACKUP_S3_SECRET_KEY=S3_SECRET_KEY,
        BACKUP_S3_REGION="us-east-1",
        STORAGE_S3_TIMEOUT_SECONDS=5,
    )
    await _seed_objects(settings)

    status = await run_backup_once(settings)

    assert status["status"] == "failed"
    assert missing in status["error"]
    assert "chưa tồn tại" in status["error"]


def test_migrations_do_not_disable_app_loggers():
    """Alembic `fileConfig` mặc định tắt logger đã tồn tại; log backup/cảnh báo sẽ câm."""
    import logging

    for name in ("app.backup", "app.email", "app.worker", "app.storage_backup"):
        assert logging.getLogger(name).disabled is False, f"logger {name} bị tắt"
