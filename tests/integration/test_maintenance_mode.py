"""Chế độ bảo trì: chặn route nghiệp vụ, vẫn phục vụ health/metrics, tự hết hạn.

Dùng PostgreSQL thật cho cờ `ops_flags`; cache ngắn của middleware được xoá qua
`maintenance.invalidate_cache()` để test không phụ thuộc thời gian chờ.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import get_settings

pytestmark = pytest.mark.asyncio


def _reset_cache() -> None:
    from app.services import maintenance

    maintenance.invalidate_cache()


async def _set_flag(enabled: bool, minutes: int = 30, reason: str = "test") -> None:
    from tests.conftest import admin_connection

    expires = datetime.now(UTC) + timedelta(minutes=minutes) if enabled else None
    conn = await admin_connection()
    try:
        await conn.execute(
            "INSERT INTO ops_flags (name, value, expires_at) VALUES "
            "('maintenance_mode', $1::jsonb, $2) "
            "ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value, expires_at = EXCLUDED.expires_at",
            f'{{"enabled": {str(enabled).lower()}, "reason": "{reason}"}}',
            expires,
        )
    finally:
        await conn.close()


async def test_flag_blocks_business_routes_but_not_observability(client):
    _reset_cache()
    await _set_flag(True, reason="nâng cấp database")

    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 503
    body = ready.json()
    assert body["status"] == "maintenance"
    assert body["maintenance"] is True
    assert "nâng cấp database" in body["maintenance_detail"]

    login = await client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": "MatKhauRatManh123"}
    )
    assert login.status_code == 503
    assert login.json()["error"]["code"] == "MAINTENANCE_MODE"
    assert login.headers["Retry-After"] == "300"

    assert (await client.get("/api/v1/health")).status_code == 200
    assert (await client.get("/metrics")).status_code == 200


async def test_expired_flag_no_longer_blocks(client):
    _reset_cache()
    await _set_flag(True, minutes=-5)

    response = await client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json()["maintenance"] is False


async def test_disabled_flag_allows_traffic(client):
    _reset_cache()
    await _set_flag(False)

    assert (await client.get("/api/v1/health/ready")).status_code == 200


async def test_env_switch_blocks_without_database_flag(client, monkeypatch):
    _reset_cache()
    settings = get_settings()
    monkeypatch.setattr(settings, "MAINTENANCE_MODE", True)

    response = await client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "maintenance"


async def test_is_allowed_path_covers_health_and_metrics():
    from app.services.maintenance import is_allowed_path

    assert is_allowed_path("/api/v1/health")
    assert is_allowed_path("/api/v1/health/ready")
    assert is_allowed_path("/metrics")
    assert is_allowed_path("/api/v1/metrics")
    assert is_allowed_path("/docs")
    assert is_allowed_path("/openapi.json")
    assert is_allowed_path("/api/v1/admin/ops/status")
    assert not is_allowed_path("/api/v1/analyses")
    assert not is_allowed_path("/api/v1/auth/login")
