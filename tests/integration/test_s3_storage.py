"""S3StorageBackend chạy với S3 thật (MinIO) — bỏ qua nếu chưa cấu hình endpoint.

Đặt biến môi trường để chạy:
  TEST_S3_ENDPOINT=http://127.0.0.1:9000 TEST_S3_BUCKET=byvia-test \
  TEST_S3_ACCESS_KEY=minioadmin TEST_S3_SECRET_KEY=minioadmin \
  pytest tests/integration/test_s3_storage.py
"""

from __future__ import annotations

import os
import uuid

import pytest
from app.core.config import Settings
from app.services.storage import S3StorageBackend, StorageError, tenant_key

S3_ENDPOINT = os.environ.get("TEST_S3_ENDPOINT", "")
pytestmark = pytest.mark.skipif(
    not S3_ENDPOINT, reason="cần S3/MinIO thật: đặt TEST_S3_ENDPOINT (xem docstring)"
)

BUCKET = os.environ.get("TEST_S3_BUCKET", "byvia-test")
ACCESS_KEY = os.environ.get("TEST_S3_ACCESS_KEY", "minioadmin")
SECRET_KEY = os.environ.get("TEST_S3_SECRET_KEY", "minioadmin")


def _settings(**overrides) -> Settings:
    values = {
        "STORAGE_BACKEND": "s3",
        "STORAGE_S3_BUCKET": BUCKET,
        "STORAGE_S3_ENDPOINT": S3_ENDPOINT,
        "STORAGE_S3_ACCESS_KEY": ACCESS_KEY,
        "STORAGE_S3_SECRET_KEY": SECRET_KEY,
        "STORAGE_S3_REGION": "us-east-1",
        "STORAGE_S3_SSE": "AES256",
        "STORAGE_S3_TIMEOUT_SECONDS": 5,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture(scope="module", autouse=True)
def _bucket() -> None:
    import boto3
    from botocore.exceptions import ClientError

    client = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
        region_name="us-east-1",
    )
    try:
        client.head_bucket(Bucket=BUCKET)
    except ClientError:
        client.create_bucket(Bucket=BUCKET)


async def test_roundtrip_save_read_list_delete() -> None:
    backend = S3StorageBackend(_settings())
    tenant_id = uuid.uuid4()
    key = tenant_key(tenant_id, "analyses", str(uuid.uuid4()), "report.md")
    payload = "# Báo cáo\nnội dung tiếng Việt".encode()

    assert await backend.save(key, payload, content_type="text/markdown") == key
    assert await backend.exists(key) is True
    assert await backend.read(key) == payload
    assert key in await backend.list(prefix=f"tenants/{tenant_id}/")

    await backend.delete(key)
    assert await backend.exists(key) is False
    with pytest.raises(StorageError, match="không tìm thấy file"):
        await backend.read(key)


async def test_object_is_encrypted_at_rest() -> None:
    import boto3

    backend = S3StorageBackend(_settings())
    key = tenant_key(uuid.uuid4(), "analyses", str(uuid.uuid4()), "report.md")
    await backend.save(key, b"bi mat", content_type="text/markdown")

    client = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
        region_name="us-east-1",
    )
    head = client.head_object(Bucket=BUCKET, Key=key)
    assert head.get("ServerSideEncryption") == "AES256", "object phải được mã hoá khi lưu"
    await backend.delete(key)


async def test_missing_object_is_not_reported_as_infrastructure_error() -> None:
    backend = S3StorageBackend(_settings())
    missing = tenant_key(uuid.uuid4(), "analyses", "khong-ton-tai", "report.md")
    assert await backend.exists(missing) is False
