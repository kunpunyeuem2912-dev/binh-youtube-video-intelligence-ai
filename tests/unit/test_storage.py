"""Đơn vị: Storage Adapter local và chống path traversal."""

from __future__ import annotations

import uuid

import pytest
from app.core.config import Settings
from app.services.storage import (
    LocalStorageBackend,
    S3StorageBackend,
    StorageError,
    get_storage,
    tenant_key,
)


async def test_local_save_read_delete(tmp_path):
    backend = LocalStorageBackend(tmp_path)
    key = tenant_key(uuid.uuid4(), "transcripts", "video.srt")
    await backend.save(key, "1\n00:00:00,000 --> 00:00:01,000\nXin chào\n".encode())
    assert await backend.exists(key)
    assert "Xin chào" in (await backend.read(key)).decode()
    await backend.delete(key)
    assert not await backend.exists(key)


async def test_local_rejects_path_traversal(tmp_path):
    backend = LocalStorageBackend(tmp_path)
    with pytest.raises(StorageError):
        await backend.save("../etc/passwd", b"x")
    with pytest.raises(StorageError):
        await backend.read("/etc/passwd")


def test_tenant_key_scopes_files_by_tenant():
    tenant_id = uuid.uuid4()
    key = tenant_key(tenant_id, "reports", "r1.md")
    assert key.startswith(f"tenants/{tenant_id}/reports/")


def test_s3_requires_bucket():
    with pytest.raises(StorageError):
        S3StorageBackend(Settings(STORAGE_S3_BUCKET=""))


def test_storage_factory_switches_backend(tmp_path):
    local = get_storage(Settings(STORAGE_BACKEND="local", STORAGE_LOCAL_DIR=str(tmp_path)))
    assert isinstance(local, LocalStorageBackend)
    s3 = get_storage(Settings(STORAGE_BACKEND="s3", STORAGE_S3_BUCKET="bucket"))
    assert isinstance(s3, S3StorageBackend)
    with pytest.raises(StorageError):
        get_storage(Settings(STORAGE_BACKEND="khong-ton-tai"))
