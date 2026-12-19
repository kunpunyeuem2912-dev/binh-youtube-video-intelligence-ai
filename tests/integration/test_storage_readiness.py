"""P5-R5: readiness phải phát hiện storage hỏng, không chỉ kiểm tra DB.

Phần S3 chạy với S3 thật (S3Mock/MinIO) qua `TEST_S3_ENDPOINT`; phần local dùng route thật
với thư mục không tạo được.
"""

from __future__ import annotations

import os
import uuid

import pytest
from app.core.config import Settings, get_settings
from app.services.storage import reset_storage_health_cache, storage_health

S3_ENDPOINT = os.environ.get("TEST_S3_ENDPOINT", "")
S3_BUCKET = os.environ.get("TEST_S3_BUCKET", "byvia-test")
S3_ACCESS_KEY = os.environ.get("TEST_S3_ACCESS_KEY", "s3mock")
S3_SECRET_KEY = os.environ.get("TEST_S3_SECRET_KEY", "s3mock")
requires_s3 = pytest.mark.skipif(
    not S3_ENDPOINT, reason="cần S3 thật: đặt TEST_S3_ENDPOINT (xem test_s3_storage.py)"
)


def _s3_settings(bucket: str, **overrides) -> Settings:
    values = {
        "STORAGE_BACKEND": "s3",
        "STORAGE_S3_BUCKET": bucket,
        "STORAGE_S3_ENDPOINT": S3_ENDPOINT,
        "STORAGE_S3_ACCESS_KEY": S3_ACCESS_KEY,
        "STORAGE_S3_SECRET_KEY": S3_SECRET_KEY,
        "STORAGE_S3_REGION": "us-east-1",
        "STORAGE_S3_TIMEOUT_SECONDS": 5,
        "STORAGE_HEALTH_CACHE_SECONDS": 60,
    }
    values.update(overrides)
    return Settings(**values)


def _s3_client():
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name="us-east-1",
    )


@pytest.fixture(autouse=True)
def _clear_cache():
    reset_storage_health_cache()
    yield
    reset_storage_health_cache()


async def test_ready_reports_storage_ok(client):
    response = await client.get("/api/v1/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["storage"] == "ok"
    assert body["storage_detail"] is None


async def test_ready_returns_503_when_storage_dir_unusable(client, tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("không phải thư mục", "utf-8")
    settings = Settings(
        STORAGE_BACKEND="local",
        STORAGE_LOCAL_DIR=str(blocker / "storage"),
        STORAGE_HEALTH_CACHE_SECONDS=0,
    )
    client._transport.app.dependency_overrides[get_settings] = lambda: settings
    try:
        response = await client.get("/api/v1/health/ready")
    finally:
        client._transport.app.dependency_overrides.pop(get_settings, None)

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["database"] == "ok"
    assert body["storage"] == "error"
    assert "storage" in body["storage_detail"].lower()


async def test_ready_recovers_after_storage_fixed(client, tmp_path):
    blocker = tmp_path / "blocker2"
    blocker.write_text("x", "utf-8")
    bad = Settings(
        STORAGE_BACKEND="local",
        STORAGE_LOCAL_DIR=str(blocker / "storage"),
        STORAGE_HEALTH_CACHE_SECONDS=0,
    )
    app = client._transport.app
    app.dependency_overrides[get_settings] = lambda: bad
    try:
        assert (await client.get("/api/v1/health/ready")).status_code == 503
        good = Settings(
            STORAGE_BACKEND="local",
            STORAGE_LOCAL_DIR=str(tmp_path / "storage-ok"),
            STORAGE_HEALTH_CACHE_SECONDS=0,
        )
        app.dependency_overrides[get_settings] = lambda: good
        response = await client.get("/api/v1/health/ready")
        assert response.status_code == 200
        assert response.json()["storage"] == "ok"
    finally:
        app.dependency_overrides.pop(get_settings, None)


@requires_s3
async def test_s3_health_reports_missing_bucket_then_recovers():
    missing = f"byvia-missing-{uuid.uuid4().hex[:10]}"
    ok, detail = await storage_health(_s3_settings(missing), use_cache=False)
    assert ok is False
    assert missing in detail
    assert "chưa tồn tại" in detail

    _s3_client().create_bucket(Bucket=missing)
    try:
        ok, detail = await storage_health(_s3_settings(missing), use_cache=False)
        assert ok is True, detail
        assert detail == ""
    finally:
        _s3_client().delete_bucket(Bucket=missing)


@requires_s3
async def test_s3_health_cache_avoids_probing_every_request():
    bucket = f"byvia-cache-{uuid.uuid4().hex[:10]}"
    settings = _s3_settings(bucket)
    ok, detail = await storage_health(settings)
    assert ok is False and "chưa tồn tại" in detail

    _s3_client().create_bucket(Bucket=bucket)
    try:
        cached_ok, cached_detail = await storage_health(settings)
        assert cached_ok is False and cached_detail == detail, "trong TTL phải dùng kết quả cache"

        fresh_ok, fresh_detail = await storage_health(settings, use_cache=False)
        assert fresh_ok is True, fresh_detail
    finally:
        _s3_client().delete_bucket(Bucket=bucket)


@requires_s3
async def test_s3_write_error_explains_missing_bucket():
    from app.services.storage import S3StorageBackend, StorageError, tenant_key

    missing = f"byvia-nobucket-{uuid.uuid4().hex[:10]}"
    backend = S3StorageBackend(_s3_settings(missing))
    with pytest.raises(StorageError, match="chưa tồn tại"):
        await backend.save(tenant_key(uuid.uuid4(), "reports", "x.md"), b"noi dung")
