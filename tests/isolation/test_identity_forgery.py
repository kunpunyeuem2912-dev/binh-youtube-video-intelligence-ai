"""Giả mạo danh tính người dùng: chữ ký HMAC là hàng rào cuối.

Mọi test chạy bằng role ứng dụng thật (`app_rw`, `app_auth`, `app_worker`), không superuser.
Kịch bản mô phỏng SQL injection: kẻ tấn công đặt được GUC `app.user_id`/`app.tenant_id`
nhưng **không** có khoá ký, nên không tạo được `app.identity_sig` hợp lệ.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
import uuid

import pytest
from app.core.config import get_settings
from app.core.identity import user_context
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine

from tests.isolation.rls_context import forge_user_context, set_user_context

pytestmark = pytest.mark.asyncio

TENANT_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
TENANT_B = uuid.UUID("22222222-2222-2222-2222-222222222222")
USER_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")


async def _seed() -> None:
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(:a, 'identity-a@example.com', 'hash-a'), (:b, 'identity-b@example.com', 'hash-b')"
            ),
            {"a": USER_A, "b": USER_B},
        )
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, slug) VALUES "
                "(:a, 'Tenant A', 'identity-a'), (:b, 'Tenant B', 'identity-b')"
            ),
            {"a": TENANT_A, "b": TENANT_B},
        )
        await conn.execute(
            text(
                "INSERT INTO memberships (tenant_id, user_id, role) VALUES "
                "(:a, :ua, 'owner'), (:b, :ub, 'owner')"
            ),
            {"a": TENANT_A, "b": TENANT_B, "ua": USER_A, "ub": USER_B},
        )
        await conn.execute(
            text(
                "INSERT INTO channels (tenant_id, youtube_channel_id, title) VALUES "
                "(:a, 'UC_IA', 'Kênh A'), (:b, 'UC_IB', 'Kênh B')"
            ),
            {"a": TENANT_A, "b": TENANT_B},
        )
    await engine.dispose()


def _engine(url_env: str):
    return create_async_engine(os.environ[url_env])


async def _count(conn, sql: str, **params) -> int:
    return int(await conn.scalar(text(sql), params or None) or 0)


async def test_unsigned_context_sees_nothing():
    """Đặt app.user_id/app.tenant_id nhưng không ký → mọi bảng trả 0 dòng."""
    await _seed()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await forge_user_context(conn, user_id=USER_A, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        assert await _count(conn, "SELECT count(*) FROM users") == 0
        assert await _count(conn, "SELECT count(*) FROM tenants") == 0
        assert await _count(conn, "SELECT count(*) FROM memberships") == 0
    await engine.dispose()


async def test_wrong_signature_sees_nothing():
    await _seed()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await forge_user_context(
            conn, user_id=USER_A, tenant_id=TENANT_A, exp=str(int(time.time()) + 600), signature="0" * 64
        )
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
    await engine.dispose()


async def test_signature_with_foreign_key_sees_nothing():
    """Kẻ tấn công tự chọn một khoá khác → chữ ký không khớp khoá trong database."""
    await _seed()
    engine = _engine("DATABASE_URL")
    exp = str(int(time.time()) + 600)
    message = f"user:{USER_A}:{TENANT_A}:{exp}".encode()
    attacker_sig = hmac.new(b"attacker-key-" + b"x" * 32, message, hashlib.sha256).hexdigest()
    async with engine.begin() as conn:
        await forge_user_context(conn, user_id=USER_A, tenant_id=TENANT_A, exp=exp, signature=attacker_sig)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
    await engine.dispose()


async def test_replayed_signature_for_other_user_sees_nothing():
    """Chữ ký hợp lệ của A gắn vào user_id của B → không khớp thông điệp đã ký."""
    await _seed()
    engine = _engine("DATABASE_URL")
    context = user_context(USER_A, TENANT_A, settings=get_settings())
    async with engine.begin() as conn:
        await forge_user_context(
            conn,
            user_id=USER_B,
            tenant_id=TENANT_A,
            exp=context["app.identity_exp"],
            signature=context["app.identity_sig"],
        )
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        assert await _count(conn, "SELECT count(*) FROM users") == 0
    await engine.dispose()


async def test_expired_signature_sees_nothing():
    await _seed()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(
            conn, user_id=USER_A, tenant_id=TENANT_A, ttl_seconds=60, now=int(time.time()) - 120
        )
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
    await engine.dispose()


async def test_swapping_tenant_after_signing_sees_nothing():
    """Ký context của A@A rồi đổi `app.tenant_id` sang B → chữ ký không còn khớp."""
    await _seed()
    engine = _engine("DATABASE_URL")
    context = user_context(USER_A, TENANT_A, settings=get_settings())
    async with engine.begin() as conn:
        await forge_user_context(
            conn,
            user_id=USER_A,
            tenant_id=TENANT_B,
            exp=context["app.identity_exp"],
            signature=context["app.identity_sig"],
        )
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
    await engine.dispose()


async def test_valid_signature_still_bounded_by_membership():
    """Chữ ký hợp lệ của A nhưng trỏ tenant B (A không là thành viên) → 0 dòng."""
    await _seed()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A, tenant_id=TENANT_B)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        assert await _count(conn, "SELECT count(*) FROM memberships WHERE tenant_id = :b", b=TENANT_B) == 0
    await engine.dispose()


async def test_valid_signature_cannot_write_into_foreign_tenant():
    await _seed()
    engine = _engine("DATABASE_URL")
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await set_user_context(conn, user_id=USER_A, tenant_id=TENANT_B)
            await conn.execute(
                text(
                    "INSERT INTO channels (tenant_id, youtube_channel_id, title) "
                    "VALUES (:b, 'UC_HACK', 'Chèn lậu')"
                ),
                {"b": TENANT_B},
            )
    await engine.dispose()


async def test_worker_cannot_use_user_identity_context():
    """Worker có khoá ký (để ký worker context) nhưng `session_user` chặn context người dùng."""
    await _seed()
    engine = _engine("WORKER_DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        assert await _count(conn, "SELECT count(*) FROM memberships") == 0
    await engine.dispose()


async def test_api_role_cannot_use_worker_context():
    """Ngược lại: `app_rw` không dùng được context worker (chữ ký worker chỉ cho app_worker)."""
    await _seed()
    engine = _engine("DATABASE_URL")
    settings = get_settings()
    from app.core.identity import worker_context

    context = worker_context(TENANT_A, settings=settings)
    async with engine.begin() as conn:
        for key, value in context.items():
            await conn.execute(text("SELECT set_config(:k, :v, true)"), {"k": key, "v": value})
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
    await engine.dispose()


async def test_auth_role_also_requires_signature():
    await _seed()
    engine = _engine("AUTH_DATABASE_URL")
    async with engine.begin() as conn:
        await forge_user_context(conn, user_id=USER_A, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM users") == 0
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
    await engine.dispose()


async def test_auth_role_with_valid_signature_sees_only_self():
    await _seed()
    engine = _engine("AUTH_DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A, tenant_id=TENANT_A)
        emails = (await conn.execute(text("SELECT email FROM users"))).scalars().all()
        assert emails == ["identity-a@example.com"]
    await engine.dispose()


@pytest.mark.parametrize("url_env", ["DATABASE_URL", "AUTH_DATABASE_URL", "WORKER_DATABASE_URL"])
async def test_every_runtime_role_is_blocked_without_signature(url_env):
    """Vượt RLS bằng role khác nhau: cả ba role runtime đều trả 0 dòng khi không ký."""
    await _seed()
    engine = _engine(url_env)
    async with engine.begin() as conn:
        await forge_user_context(conn, user_id=USER_A, tenant_id=TENANT_B)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        assert await _count(conn, "SELECT count(*) FROM memberships") == 0
    await engine.dispose()


async def test_migrator_sees_no_tenant_rows_without_context():
    """Owner bảng cũng bị FORCE RLS: không context thì 0 dòng."""
    await _seed()
    engine = _engine("MIGRATOR_DATABASE_URL")
    async with engine.begin() as conn:
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        assert await _count(conn, "SELECT count(*) FROM users") == 0
    await engine.dispose()


async def test_signing_key_matches_database_secret():
    """Khoá tiến trình phải trùng khoá đã seed; lệch khoá = mọi request 0 dòng (fail-closed)."""
    engine = _engine("MIGRATION_DATABASE_URL")
    async with engine.connect() as conn:
        stored = await conn.scalar(
            text("SELECT convert_from(secret, 'UTF8') FROM app_rls_secret WHERE id = 1")
        )
    await engine.dispose()
    assert stored == get_settings().RLS_SIGNING_KEY
