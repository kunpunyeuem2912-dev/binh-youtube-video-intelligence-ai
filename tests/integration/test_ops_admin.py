"""`/api/v1/admin/ops/*`: chỉ platform admin, dữ liệu lấy từ PostgreSQL thật.

Không mock: user/membership tạo qua API thật, cờ bảo trì và backup_runs ghi thật vào DB.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

pytestmark = pytest.mark.asyncio


async def _make_platform_admin(email: str) -> None:
    from tests.conftest import admin_connection

    conn = await admin_connection()
    try:
        await conn.execute("UPDATE users SET is_platform_admin = true WHERE email = $1", email)
    finally:
        await conn.close()


async def _login(client, email: str, tenant_id: str) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "MatKhauRatManh123", "tenant_id": tenant_id},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


async def test_status_requires_authentication(client):
    response = await client.get("/api/v1/admin/ops/status")
    assert response.status_code == 401


async def test_status_forbidden_for_regular_user(client, register_user):
    registered = await register_user("thuong@example.com", workspace="Workspace thường")
    token = await _login(client, "thuong@example.com", registered["tenant_id"])

    response = await client.get("/api/v1/admin/ops/status", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PLATFORM_ADMIN_REQUIRED"


async def test_status_returns_real_backup_and_storage_state(client, register_user):
    registered = await register_user("admin@example.com", workspace="Platform")
    await _make_platform_admin("admin@example.com")
    token = await _login(client, "admin@example.com", registered["tenant_id"])

    from tests.conftest import admin_connection

    conn = await admin_connection()
    try:
        await conn.execute(
            "INSERT INTO backup_runs (run_id, status, started_at, finished_at, duration_seconds, "
            "object_count, total_bytes) VALUES ('byvia-ops-1', 'ok', $1, $2, 3.5, 7, 4096)",
            datetime.now(UTC) - timedelta(hours=1),
            datetime.now(UTC),
        )
    finally:
        await conn.close()

    response = await client.get("/api/v1/admin/ops/status", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["backup"]["total_runs"] == 1
    assert body["backup"]["stale"] is False
    assert body["backup_runs"][0]["run_id"] == "byvia-ops-1"
    assert body["backup_runs"][0]["duration_seconds"] == 3.5
    assert body["storage"]["ok"] is True
    assert body["maintenance"]["enabled"] is False
    assert body["restore_drills"] == []


async def test_toggle_maintenance_through_api(client, register_user):
    from app.services import maintenance

    maintenance.invalidate_cache()
    registered = await register_user("admin2@example.com", workspace="Platform 2")
    await _make_platform_admin("admin2@example.com")
    token = await _login(client, "admin2@example.com", registered["tenant_id"])
    headers = {"Authorization": f"Bearer {token}"}

    opened = await client.post(
        "/api/v1/admin/ops/maintenance",
        json={"enabled": True, "minutes": 15, "reason": "nâng cấp schema"},
        headers=headers,
    )
    assert opened.status_code == 200, opened.text
    assert opened.json()["enabled"] is True

    maintenance.invalidate_cache()
    status = await client.get("/api/v1/admin/ops/status", headers=headers)
    assert status.json()["maintenance"]["enabled"] is True
    assert status.json()["maintenance"]["reason"] == "nâng cấp schema"

    closed = await client.post(
        "/api/v1/admin/ops/maintenance",
        json={"enabled": False, "minutes": 1, "reason": "xong"},
        headers=headers,
    )
    assert closed.status_code == 200
    maintenance.invalidate_cache()
    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 200


async def test_maintenance_toggle_rejects_invalid_payload(client, register_user):
    registered = await register_user("admin3@example.com", workspace="Platform 3")
    await _make_platform_admin("admin3@example.com")
    token = await _login(client, "admin3@example.com", registered["tenant_id"])

    response = await client.post(
        "/api/v1/admin/ops/maintenance",
        json={"enabled": True, "minutes": 0, "reason": "x"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 422


async def test_maintenance_toggle_takes_effect_immediately(client, register_user):
    """Bật cờ qua API phải chặn request kế tiếp, không chờ cache hết hạn."""
    from app.services import maintenance

    registered = await register_user("admin4@example.com", workspace="Platform 4")
    await _make_platform_admin("admin4@example.com")
    token = await _login(client, "admin4@example.com", registered["tenant_id"])
    headers = {"Authorization": f"Bearer {token}"}

    maintenance.invalidate_cache()
    assert (await client.get("/api/v1/analyses", headers=headers)).status_code == 200

    opened = await client.post(
        "/api/v1/admin/ops/maintenance",
        json={"enabled": True, "minutes": 15, "reason": "nâng cấp schema"},
        headers=headers,
    )
    assert opened.status_code == 200

    blocked = await client.get("/api/v1/analyses", headers=headers)
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == "MAINTENANCE_MODE"
    assert blocked.headers["Retry-After"] == "300"
    assert (await client.get("/api/v1/health/ready")).status_code == 503
    assert (await client.get("/metrics")).status_code == 200

    closed = await client.post(
        "/api/v1/admin/ops/maintenance",
        json={"enabled": False, "minutes": 1, "reason": "xong"},
        headers=headers,
    )
    assert closed.status_code == 200
    assert (await client.get("/api/v1/analyses", headers=headers)).status_code == 200
