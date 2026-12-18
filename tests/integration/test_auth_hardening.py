"""Kiểm tra gia cố bảo mật: token, cookie, audit, rate limit, tenant bị ngưng."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

from tests.conftest import admin_connection, auth_header

pytestmark = pytest.mark.asyncio
PASSWORD = "MatKhauRatManh123"


async def _register(client, email: str, workspace: str = "WS Hardening") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "workspace_name": workspace},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_missing_token_is_401(client):
    response = await client.get("/api/v1/tenants/current")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


async def test_malformed_token_is_401(client):
    response = await client.get("/api/v1/tenants/current", headers={"Authorization": "Bearer khong-phai-jwt"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_INVALID"


async def test_expired_token_is_401(client):
    import uuid

    from app.core.config import Settings, get_settings
    from app.core.security import create_access_token

    settings = get_settings()
    expired_settings = Settings(SECRET_KEY=settings.SECRET_KEY, ACCESS_TOKEN_TTL_MINUTES=0)
    token, _ = create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="owner", settings=expired_settings
    )
    response = await client.get("/api/v1/tenants/current", headers=auth_header(token))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_password_hash_never_returned(client):
    body = await _register(client, "leak@example.com")
    assert "password" not in str(body).lower()

    login = await client.post("/api/v1/auth/login", json={"email": "leak@example.com", "password": PASSWORD})
    assert "password" not in login.text.lower()

    me = await client.get("/api/v1/auth/me", headers=auth_header(body["access_token"]))
    assert "password" not in me.text.lower()
    assert "argon2" not in me.text.lower()


async def test_audit_log_records_register_and_failed_login(client):
    await _register(client, "audit@example.com")
    await client.post("/api/v1/auth/login", json={"email": "audit@example.com", "password": "SaiMatKhau123"})
    await client.post("/api/v1/auth/login", json={"email": "audit@example.com", "password": PASSWORD})

    conn = await admin_connection()
    try:
        rows = await conn.fetch("SELECT action, count(*) AS total FROM audit_logs GROUP BY action")
    finally:
        await conn.close()
    actions = {row["action"]: row["total"] for row in rows}
    assert actions.get("auth.register") == 1
    assert actions.get("auth.login.failed") == 1
    assert actions.get("auth.login.success") == 1


async def test_expired_refresh_token_rejected(client):
    await _register(client, "refresh-exp@example.com")
    conn = await admin_connection()
    try:
        await conn.execute(
            "UPDATE refresh_tokens SET expires_at = $1 WHERE revoked_at IS NULL",
            datetime.now(UTC) - timedelta(minutes=1),
        )
    finally:
        await conn.close()

    csrf = client.cookies.get("csrf_token")
    response = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "REFRESH_TOKEN_EXPIRED"


async def test_auth_rate_limit_returns_429(client):
    from app.core.rate_limit import AUTH_RATE_LIMIT_PER_MINUTE

    for _ in range(AUTH_RATE_LIMIT_PER_MINUTE):
        response = await client.post("/api/v1/auth/forgot-password", json={"email": "flood@example.com"})
        assert response.status_code == 200

    blocked = await client.post("/api/v1/auth/forgot-password", json={"email": "flood@example.com"})
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert blocked.json()["error"]["details"]["retry_after_seconds"] >= 1


async def test_refresh_cookie_is_hardened(client):
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "cookie@example.com", "password": PASSWORD},
    )
    cookies = response.headers.get_list("set-cookie")
    refresh = next(c for c in cookies if c.startswith("refresh_token="))
    lowered = refresh.lower()
    assert "httponly" in lowered
    assert "samesite=lax" in lowered
    assert "path=/api/v1/auth" in lowered

    csrf = next(c for c in cookies if c.startswith("csrf_token="))
    assert "httponly" not in csrf.lower()


async def test_native_client_gets_refresh_token_in_body(client):
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "native@example.com", "password": PASSWORD},
        headers={"X-Client-Type": "native"},
    )
    assert response.status_code == 201
    assert response.json()["refresh_token"]


async def test_suspended_tenant_is_blocked(client):
    body = await _register(client, "suspended@example.com")
    conn = await admin_connection()
    try:
        await conn.execute("UPDATE tenants SET status = 'suspended' WHERE id = $1", body["tenant_id"])
    finally:
        await conn.close()

    response = await client.get("/api/v1/tenants/current", headers=auth_header(body["access_token"]))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "TENANT_SUSPENDED"


async def test_locked_account_blocks_valid_token(client):
    """Access token còn hạn nhưng user bị khoá → từ chối ngay."""
    body = await _register(client, "locked@example.com")
    headers = auth_header(body["access_token"])
    assert (await client.get("/api/v1/tenants/current", headers=headers)).status_code == 200

    conn = await admin_connection()
    try:
        await conn.execute("UPDATE users SET status = 'locked' WHERE id = $1", body["user"]["id"])
    finally:
        await conn.close()

    blocked = await client.get("/api/v1/tenants/current", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "ACCOUNT_DISABLED"


async def test_deleted_account_blocks_valid_token(client):
    body = await _register(client, "deleted@example.com")
    conn = await admin_connection()
    try:
        await conn.execute("UPDATE users SET status = 'deleted' WHERE id = $1", body["user"]["id"])
    finally:
        await conn.close()

    response = await client.get("/api/v1/tenants/current", headers=auth_header(body["access_token"]))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"


async def test_lockout_window_blocks_valid_token(client):
    body = await _register(client, "lockout-window@example.com")
    conn = await admin_connection()
    try:
        await conn.execute(
            "UPDATE users SET locked_until = $1 WHERE id = $2",
            datetime.now(UTC) + timedelta(minutes=10),
            body["user"]["id"],
        )
    finally:
        await conn.close()

    response = await client.get("/api/v1/tenants/current", headers=auth_header(body["access_token"]))
    assert response.status_code == 423
    assert response.json()["error"]["code"] == "ACCOUNT_LOCKED"


async def test_unlocking_restores_access(client):
    body = await _register(client, "unlock@example.com")
    conn = await admin_connection()
    try:
        await conn.execute("UPDATE users SET status = 'locked' WHERE id = $1", body["user"]["id"])
        await conn.execute(
            "UPDATE users SET status = 'active', locked_until = NULL WHERE id = $1",
            body["user"]["id"],
        )
    finally:
        await conn.close()

    response = await client.get("/api/v1/tenants/current", headers=auth_header(body["access_token"]))
    assert response.status_code == 200


async def test_refresh_rejected_when_account_locked(client):
    body = await _register(client, "refresh-locked@example.com")
    conn = await admin_connection()
    try:
        await conn.execute("UPDATE users SET status = 'locked' WHERE id = $1", body["user"]["id"])
    finally:
        await conn.close()

    csrf = client.cookies.get("csrf_token")
    response = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"


async def test_api_never_returns_password_hash(client):
    """Không endpoint nào trả hash; DB vẫn lưu hash argon2 thật."""
    import json

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    email = "no-hash@example.com"
    register = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "MatKhauRatManh123", "workspace_name": "WS Hash"},
    )
    assert register.status_code == 201, register.text
    token = register.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    login = await client.post("/api/v1/auth/login", json={"email": email, "password": "MatKhauRatManh123"})
    me = await client.get("/api/v1/auth/me", headers=headers)
    members = await client.get("/api/v1/tenants/current/members", headers=headers)
    assert login.status_code == 200, login.text
    assert me.status_code == 200 and members.status_code == 200

    for payload in (register.json(), login.json(), me.json(), members.json()):
        raw = json.dumps(payload)
        assert "password_hash" not in raw
        assert "argon2" not in raw

    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.connect() as conn:
        stored = await conn.scalar(text("SELECT password_hash FROM users WHERE email = :e"), {"e": email})
    await engine.dispose()
    assert stored and stored.startswith("$argon2"), "DB phải lưu hash argon2, không phải plaintext"
