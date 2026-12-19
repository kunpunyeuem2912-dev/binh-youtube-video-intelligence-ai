"""Phase 5: backup/restore object storage — kiểm tra bằng file thật, không mock.

Kịch bản giống sự cố thật: báo cáo đã lưu, volume bị mất, API trả lỗi; phục hồi từ backup
thì API trả lại đúng nội dung cũ. Toàn bộ đi qua `LocalStorageBackend` và route thật.
"""

from __future__ import annotations

import json

import pytest
from app.core.config import Settings, get_settings
from app.services.storage import LocalStorageBackend, StorageError, get_storage, tenant_key
from app.services.storage_backup import backup_storage, restore_storage, verify_backup
from app.worker import run_once

from tests.conftest import auth_header


async def _create_completed_analysis(client, email: str) -> tuple[str, str]:
    register = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "MatKhauRatManh123", "workspace_name": "Storage WS"},
    )
    assert register.status_code == 201, register.text
    token = register.json()["access_token"]
    created = await client.post(
        "/api/v1/analyses",
        json={"mode": "video_public", "video_url": "https://youtu.be/dQw4w9WgXcQ", "data_mode": "mock"},
        headers=auth_header(token),
    )
    assert created.status_code == 202, created.text
    return token, created.json()["id"]


async def test_backup_restore_recovers_report_from_total_storage_loss(client, tmp_path):
    token, analysis_id = await _create_completed_analysis(client, "recovery@example.com")
    processed = await run_once("storage-test")
    assert processed == 1, "worker phải chạy job phân tích vừa tạo"
    backend = get_storage(get_settings())

    first = await client.get(f"/api/v1/analyses/{analysis_id}/report", headers=auth_header(token))
    assert first.status_code == 200, first.text
    original_markdown = first.json()["markdown"]
    assert len(original_markdown) > 500

    backup_dir = tmp_path / "backup"
    manifest = await backup_storage(backend, backup_dir)
    assert manifest["object_count"] >= 1
    keys = [item["key"] for item in manifest["objects"]]
    assert all(key.startswith("tenants/") for key in keys)
    stored = (backup_dir / "manifest.json").read_text("utf-8")
    assert json.loads(stored)["object_count"] == manifest["object_count"]

    # Mất toàn bộ storage: xoá file thật trên đĩa
    for key in keys:
        await backend.delete(key)
    assert await backend.list() == []

    lost = await client.get(f"/api/v1/analyses/{analysis_id}/report", headers=auth_header(token))
    assert lost.status_code == 503
    assert lost.json()["error"]["code"] == "STORAGE_UNAVAILABLE"

    report = await restore_storage(backend, backup_dir)
    assert report["ok"] is True and report["restored"] == manifest["object_count"]

    recovered = await client.get(f"/api/v1/analyses/{analysis_id}/report", headers=auth_header(token))
    assert recovered.status_code == 200
    assert recovered.json()["markdown"] == original_markdown, "nội dung phục hồi phải giống hệt bản gốc"


async def test_restore_refuses_corrupted_backup(tmp_path):
    backend = LocalStorageBackend(tmp_path / "storage")
    key = tenant_key(__import__("uuid").uuid4(), "analyses", "x", "report.md")
    await backend.save(key, b"noi dung goc")

    backup_dir = tmp_path / "backup-bad"
    await backup_storage(backend, backup_dir)
    target = backup_dir / key
    target.write_bytes(b"noi dung bi sua")

    verification = await verify_backup(backup_dir)
    assert verification["ok"] is False
    assert verification["corrupted"] == [key]

    with pytest.raises(StorageError, match="không toàn vẹn"):
        await restore_storage(backend, backup_dir)


async def test_s3_backend_rejects_keys_outside_tenant_prefix():
    settings = Settings(STORAGE_BACKEND="s3", STORAGE_S3_BUCKET="byvia-test")
    backend = get_storage(settings)
    with pytest.raises(StorageError, match="tenants/"):
        await backend.save("reports/leak.md", b"x")
    with pytest.raises(StorageError, match="tenants/"):
        await backend.read("tenants/../secret.md")


async def test_s3_backend_requires_bucket():
    with pytest.raises(StorageError, match="STORAGE_S3_BUCKET"):
        get_storage(Settings(STORAGE_BACKEND="s3", STORAGE_S3_BUCKET=""))


async def test_backup_refuses_empty_storage(tmp_path):
    """Backup rỗng = cấu hình sai, không được báo thành công."""
    backend = LocalStorageBackend(tmp_path / "empty")
    with pytest.raises(StorageError, match="không có object nào"):
        await backup_storage(backend, tmp_path / "backup-empty")

    manifest = await backup_storage(backend, tmp_path / "backup-ok", allow_empty=True)
    assert manifest["object_count"] == 0
