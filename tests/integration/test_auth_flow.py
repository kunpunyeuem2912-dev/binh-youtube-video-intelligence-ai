"""Luồng xác thực đầy đủ: đăng ký, đăng nhập, refresh rotation, reset mật khẩu."""

from __future__ import annotations

import re

import pytest

from tests.conftest import auth_header

pytestmark = pytest.mark.asyncio

PASSWORD = "MatKhauRatManh123"
NEW_PASSWORD = "MatKhauMoiRatManh456"


async def test_register_returns_token_and_cookies(client, register_user):
    body = await register_user("a@example.com", workspace="Kênh Bình")
    assert body["role"] == "owner"
    assert body["user"]["email"] == "a@example.com"
    assert body["refresh_token"] is None  # không trả trong body cho web
    assert client.cookies.get("refresh_token")
    assert client.cookies.get("csrf_token")

    me = await client.get("/api/v1/auth/me", headers=auth_header(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["role"] == "owner"
    assert len(me.json()["tenants"]) == 1


async def test_register_duplicate_email_conflict(client, register_user):
    await register_user("dup@example.com")
    response = await client.post(
        "/api/v1/auth/register", json={"email": "DUP@example.com", "password": PASSWORD}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EMAIL_TAKEN"


async def test_weak_password_rejected(client):
    response = await client.post(
        "/api/v1/auth/register", json={"email": "weak@example.com", "password": "123"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_login_wrong_password_and_lockout(client, register_user):
    await register_user("lock@example.com")
    for _ in range(5):
        bad = await client.post(
            "/api/v1/auth/login", json={"email": "lock@example.com", "password": "SaiMatKhau123"}
        )
        assert bad.status_code == 401
        assert bad.json()["error"]["code"] == "INVALID_CREDENTIALS"

    locked = await client.post("/api/v1/auth/login", json={"email": "lock@example.com", "password": PASSWORD})
    assert locked.status_code == 423
    assert locked.json()["error"]["code"] == "ACCOUNT_LOCKED"


async def test_refresh_rotates_and_detects_reuse(client, register_user):
    await register_user("rotate@example.com")
    old_refresh = client.cookies.get("refresh_token")
    csrf = client.cookies.get("csrf_token")

    refreshed = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert refreshed.status_code == 200
    new_refresh = client.cookies.get("refresh_token")
    assert new_refresh and new_refresh != old_refresh

    reuse = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "REFRESH_TOKEN_REUSE"

    # Cả family bị thu hồi: token mới cũng không dùng được
    after = await client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh})
    assert after.status_code == 401
    assert after.json()["error"]["code"] == "REFRESH_TOKEN_REUSE"


async def test_refresh_requires_csrf_when_using_cookie(client, register_user):
    await register_user("csrf@example.com")
    response = await client.post("/api/v1/auth/refresh")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "CSRF_FAILED"


async def test_logout_revokes_session(client, register_user):
    await register_user("logout@example.com")
    csrf = client.cookies.get("csrf_token")
    response = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    retry = await client.post("/api/v1/auth/refresh", json={"refresh_token": "x" * 40})
    assert retry.status_code == 401


async def test_password_reset_flow(client, register_user):
    from app.db.session import ROLE_AUTH, session_scope
    from app.services import auth as auth_service

    await register_user("reset@example.com")

    class CaptureSender:
        def __init__(self) -> None:
            self.bodies: list[str] = []

        async def send(self, *, to: str, subject: str, body: str) -> None:
            self.bodies.append(body)

    sender = CaptureSender()
    async with session_scope(role=ROLE_AUTH) as db:
        from app.core.config import get_settings

        await auth_service.request_password_reset(
            db, get_settings(), "reset@example.com", sender, ip="127.0.0.1"
        )
    assert sender.bodies, "phải gửi email đặt lại mật khẩu"
    token = re.search(r"token=([A-Za-z0-9._\-]+)", sender.bodies[0]).group(1)

    reset = await client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD}
    )
    assert reset.status_code == 200, reset.text

    old_login = await client.post(
        "/api/v1/auth/login", json={"email": "reset@example.com", "password": PASSWORD}
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login", json={"email": "reset@example.com", "password": NEW_PASSWORD}
    )
    assert new_login.status_code == 200

    reuse_token = await client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD}
    )
    assert reuse_token.status_code == 401
    assert reuse_token.json()["error"]["code"] == "RESET_TOKEN_INVALID"


async def test_forgot_password_does_not_leak_existence(client, register_user):
    await register_user("exists@example.com")
    known = await client.post("/api/v1/auth/forgot-password", json={"email": "exists@example.com"})
    unknown = await client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()


async def test_meta_limits_requires_auth(client):
    assert (await client.get("/api/v1/meta/limits")).status_code == 401


async def test_meta_limits_for_member(client, register_user):
    body = await register_user("limits@example.com")
    response = await client.get("/api/v1/meta/limits", headers=auth_header(body["access_token"]))
    assert response.status_code == 200
    payload = response.json()
    assert payload["plan"] == "free"
    assert payload["limits"]["youtube_units_per_day"] == 10000
    assert payload["usage"]["analyses_today"] == 0
