"""Xoay vòng khoá: OAuth token keyring, SECRET_KEY (JWT) và RLS_SIGNING_KEY.

Mọi test chạy với PostgreSQL thật và crypto thật. Mục tiêu là chứng minh quy trình xoay khoá
trong `OPERATIONS_CHECKLIST.md` §2 không làm mất dữ liệu và không mở lỗ hổng:
- token OAuth mã hoá bằng khoá cũ vẫn giải mã được khi khoá cũ còn trong keyring;
- xoá hẳn khoá cũ thì báo lỗi rõ ràng, không trả dữ liệu rác;
- đổi `SECRET_KEY` làm access token cũ mất hiệu lực;
- đổi `RLS_SIGNING_KEY` mà chưa đồng bộ database thì **fail closed** (0 dòng).
"""

from __future__ import annotations

import base64
import os
import secrets
import uuid

import jwt
import pytest
from app.core.config import Settings, get_settings
from app.core.identity import user_context
from app.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    oauth_keyring,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

AAD = "tenant:user:google"
TENANT_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")
USER_ID = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")


def _key() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode()


def _settings(**overrides) -> Settings:
    base = {
        "OAUTH_TOKEN_ENC_KEY": "",
        "OAUTH_TOKEN_ENC_KEY_ID": "v1",
        "OAUTH_TOKEN_ENC_KEYS": "",
        "SECRET_KEY": "x" * 48,
    }
    base.update(overrides)
    return Settings(**base)


@pytest.mark.asyncio
async def test_oauth_tokens_survive_key_rotation_in_database() -> None:
    """Token đã lưu (khoá v1) vẫn dùng được sau khi chuyển sang khoá v2."""
    key_v1, key_v2 = _key(), _key()
    before = _settings(OAUTH_TOKEN_ENC_KEY=key_v1, OAUTH_TOKEN_ENC_KEY_ID="v1")
    blob = encrypt_secret("refresh-token-that", aad=AAD, settings=before)

    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (:id, :email, 'hash')"),
            {"id": USER_ID, "email": "rotation@example.com"},
        )
        await conn.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, 'Rotation', 'rotation')"),
            {"id": TENANT_ID},
        )
        await conn.execute(
            text(
                "INSERT INTO oauth_connections "
                "(tenant_id, user_id, provider, provider_account_id, scopes, access_token_enc, "
                "refresh_token_enc, token_key_id) VALUES "
                "(:t, :u, 'google', 'acc-1', ARRAY['openid'], :access, :refresh, 'v1')"
            ),
            {"t": TENANT_ID, "u": USER_ID, "access": blob, "refresh": blob},
        )
    await engine.dispose()

    after = _settings(
        OAUTH_TOKEN_ENC_KEYS=f'{{"v1": "{key_v1}", "v2": "{key_v2}"}}',
        OAUTH_TOKEN_ENC_KEY_ID="v2",
    )
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT refresh_token_enc, token_key_id FROM oauth_connections "
                    "WHERE tenant_id = :t AND user_id = :u"
                ),
                {"t": TENANT_ID, "u": USER_ID},
            )
        ).one()
    await engine.dispose()

    assert row.token_key_id == "v1"
    assert decrypt_secret(bytes(row.refresh_token_enc), aad=AAD, settings=after, key_id=row.token_key_id) == (
        "refresh-token-that"
    )

    # Token mới phải mã hoá bằng khoá đang dùng (v2) để xoay khoá có ý nghĩa.
    new_blob = encrypt_secret("refresh-token-moi", aad=AAD, settings=after)
    assert decrypt_secret(new_blob, aad=AAD, settings=after, key_id="v2") == "refresh-token-moi"


@pytest.mark.asyncio
async def test_removed_key_fails_loudly() -> None:
    """Xoá khoá cũ khỏi keyring: báo lỗi nêu khoá đã thử, không trả chuỗi rác."""
    key_v1, key_v2 = _key(), _key()
    before = _settings(OAUTH_TOKEN_ENC_KEY=key_v1, OAUTH_TOKEN_ENC_KEY_ID="v1")
    blob = encrypt_secret("refresh-token-that", aad=AAD, settings=before)

    only_v2 = _settings(OAUTH_TOKEN_ENC_KEYS=f'{{"v2": "{key_v2}"}}', OAUTH_TOKEN_ENC_KEY_ID="v2")
    with pytest.raises(ValueError) as excinfo:
        decrypt_secret(blob, aad=AAD, settings=only_v2, key_id="v1")
    assert "OAUTH_TOKEN_ENC_KEYS" in str(excinfo.value)


def test_keyring_requires_current_key_id_in_map() -> None:
    key_v1 = _key()
    problems = _settings(
        APP_ENV="production",
        SECRET_KEY="p" * 48,
        CORS_ORIGINS="https://app.example.com",
        DATABASE_URL="postgresql+asyncpg://u:p@db:5432/x",
        GEMINI_API_KEY="fake-key",
        RLS_SIGNING_KEY="r" * 40,
        OAUTH_TOKEN_ENC_KEYS=f'{{"v1": "{key_v1}"}}',
        OAUTH_TOKEN_ENC_KEY_ID="v2",
    )
    with pytest.raises(RuntimeError) as excinfo:
        problems.validate_for_startup()
    assert "OAUTH_TOKEN_ENC_KEY_ID" in str(excinfo.value)


def test_keyring_rejects_malformed_json() -> None:
    broken = _settings(OAUTH_TOKEN_ENC_KEYS="{not-json}", OAUTH_TOKEN_ENC_KEY_ID="v1")
    with pytest.raises(RuntimeError):
        oauth_keyring(broken)


def test_keyring_rejects_wrong_length_key() -> None:
    short = base64.b64encode(b"too-short").decode()
    with pytest.raises(RuntimeError):
        oauth_keyring(_settings(OAUTH_TOKEN_ENC_KEY=short, OAUTH_TOKEN_ENC_KEY_ID="v1"))


def test_secret_key_rotation_invalidates_access_tokens() -> None:
    """Xoay `SECRET_KEY`: token cũ bị từ chối, token mới hợp lệ (refresh token DB không đổi)."""
    old = _settings(SECRET_KEY="a" * 48)
    new = _settings(SECRET_KEY="b" * 48)
    token, _ = create_access_token(user_id=USER_ID, tenant_id=TENANT_ID, role="owner", settings=old)
    assert decode_access_token(token, old)["sub"] == str(USER_ID)
    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(token, new)

    fresh, _ = create_access_token(user_id=USER_ID, tenant_id=TENANT_ID, role="owner", settings=new)
    assert decode_access_token(fresh, new)["tid"] == str(TENANT_ID)


@pytest.mark.asyncio
async def test_rls_key_rotation_fails_closed_until_database_synced() -> None:
    """Đổi `RLS_SIGNING_KEY` nhưng chưa cập nhật `app_rls_secret` → 0 dòng, không lộ dữ liệu."""
    tenant_id = uuid.UUID("44444444-4444-4444-4444-444444444444")
    user_id = uuid.UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
    admin = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with admin.begin() as conn:
        await conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (:id, :e, 'hash')"),
            {"id": user_id, "e": "rls-rotation@example.com"},
        )
        await conn.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, 'RLS Rot', 'rls-rot')"),
            {"id": tenant_id},
        )
        await conn.execute(
            text("INSERT INTO memberships (tenant_id, user_id, role) VALUES (:t, :u, 'owner')"),
            {"t": tenant_id, "u": user_id},
        )
        await conn.execute(
            text("INSERT INTO channels (tenant_id, youtube_channel_id, title) VALUES (:t, 'UC_ROT', 'Kênh')"),
            {"t": tenant_id},
        )
        original = (
            await conn.execute(text("SELECT convert_from(secret, 'UTF8') FROM app_rls_secret WHERE id = 1"))
        ).scalar_one()

    app_engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        # Khoá trong DB vẫn là khoá cũ, ứng dụng đã đổi sang khoá mới → fail closed.
        rotated = get_settings().model_copy(update={"RLS_SIGNING_KEY": "k" * 40})
        context = user_context(user_id, tenant_id, settings=rotated)
        async with app_engine.begin() as conn:
            for key, value in context.items():
                await conn.execute(text("SELECT set_config(:k, :v, true)"), {"k": key, "v": value})
            rows = int(await conn.scalar(text("SELECT count(*) FROM channels")) or 0)
        assert rows == 0

        # Sau khi đồng bộ khoá xuống database (bước 2 của quy trình xoay khoá) → thấy lại dữ liệu.
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE app_rls_secret SET secret = convert_to(:key, 'UTF8'), updated_at = now() "
                    "WHERE id = 1"
                ),
                {"key": rotated.RLS_SIGNING_KEY},
            )
        async with app_engine.begin() as conn:
            for key, value in context.items():
                await conn.execute(text("SELECT set_config(:k, :v, true)"), {"k": key, "v": value})
            rows = int(await conn.scalar(text("SELECT count(*) FROM channels")) or 0)
        assert rows == 1
    finally:
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE app_rls_secret SET secret = convert_to(:key, 'UTF8'), updated_at = now() "
                    "WHERE id = 1"
                ),
                {"key": original},
            )
        await app_engine.dispose()
        await admin.dispose()
