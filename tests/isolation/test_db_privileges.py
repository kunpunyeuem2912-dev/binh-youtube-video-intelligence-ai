"""Quyền database của `app_rw` trên `users`/`tenants` (least privilege).

Kiểm tra trực tiếp ở tầng PostgreSQL, không phụ thuộc code ứng dụng.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio

TENANT_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
TENANT_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
USER_A = uuid.UUID("a1a1a1a1-a1a1-a1a1-a1a1-a1a1a1a1a1a1")
USER_B = uuid.UUID("b2b2b2b2-b2b2-b2b2-b2b2-b2b2b2b2b2b2")


async def _seed() -> None:
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, full_name) VALUES "
                "(:a, 'user-a@example.com', 'hash-a', 'User A'), "
                "(:b, 'user-b@example.com', 'hash-b', 'User B')"
            ),
            {"a": USER_A, "b": USER_B},
        )
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, slug) VALUES "
                "(:a, 'Tenant A', 'tenant-a'), (:b, 'Tenant B', 'tenant-b')"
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
    await engine.dispose()


async def _app_engine():
    return create_async_engine(os.environ["DATABASE_URL"])


async def test_users_invisible_without_context():
    await _seed()
    engine = await _app_engine()
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM users")) == 0
        assert await conn.scalar(text("SELECT count(*) FROM tenants")) == 0
    await engine.dispose()


async def test_only_own_user_row_visible():
    await _seed()
    engine = await _app_engine()
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(USER_A)})
        emails = (await conn.execute(text("SELECT email FROM users"))).scalars().all()
    await engine.dispose()
    assert emails == ["user-a@example.com"]


async def test_other_tenant_not_readable():
    await _seed()
    engine = await _app_engine()
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_A)})
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(USER_A)})
        names = (await conn.execute(text("SELECT name FROM tenants"))).scalars().all()
        other = (
            await conn.execute(text("SELECT count(*) FROM tenants WHERE id = :b"), {"b": TENANT_B})
        ).scalar()
    await engine.dispose()
    assert names == ["Tenant A"]
    assert other == 0


async def test_tenant_context_does_not_reveal_other_users():
    """Kể cả khi có tenant context, users chỉ trả về chính mình (không đọc đồng nghiệp)."""
    await _seed()
    engine = await _app_engine()
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_A)})
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(USER_B)})
        rows = (await conn.execute(text("SELECT email FROM users"))).scalars().all()
    await engine.dispose()
    assert rows == ["user-b@example.com"]


async def test_cannot_insert_foreign_tenant():
    await _seed()
    engine = await _app_engine()
    with pytest.raises(DBAPIError):
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_A)})
            await conn.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:b, 'Xâm nhập', 'xam-nhap')"),
                {"b": TENANT_B},
            )
    await engine.dispose()


async def test_cannot_delete_users_or_tenants():
    await _seed()
    engine = await _app_engine()
    for statement in ("DELETE FROM users", "DELETE FROM tenants", "TRUNCATE TABLE users"):
        with pytest.raises((ProgrammingError, DBAPIError)):
            async with engine.begin() as conn:
                await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(USER_A)})
                await conn.execute(text(statement))
    await engine.dispose()


async def test_lookup_functions_are_narrow():
    await _seed()
    engine = await _app_engine()
    async with engine.begin() as conn:
        found = (
            await conn.execute(text("SELECT id, status FROM auth_user_by_email('user-a@example.com')"))
        ).all()
        missing = (
            await conn.execute(text("SELECT * FROM auth_user_by_email('khong-ton-tai@example.com')"))
        ).all()
        assert found[0][0] == USER_A
        assert found[0][1] == "active"
        assert missing == []

        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_A)})
        directory = (await conn.execute(text("SELECT email FROM tenant_member_directory()"))).scalars().all()
        assert directory == []  # chỉ có tenant context, chưa có danh tính

        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(USER_A)})
        directory = (await conn.execute(text("SELECT email FROM tenant_member_directory()"))).scalars().all()
        assert directory == ["user-a@example.com"]

        # giả mạo tenant B (không phải thành viên) → không lộ danh bạ
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_B)})
        directory = (await conn.execute(text("SELECT email FROM tenant_member_directory()"))).scalars().all()
        assert directory == []

        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(USER_A)})
        workspaces = (await conn.execute(text("SELECT name FROM my_workspaces()"))).scalars().all()
        assert workspaces == ["Tenant A"]
    await engine.dispose()


async def test_row_level_security_is_forced():
    """FORCE RLS: ngay cả chủ bảng cũng bị policy chi phối."""
    engine = await _app_engine()
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname IN ('users', 'tenants')"
                )
            )
        ).all()
    await engine.dispose()
    assert len(rows) == 2
    for _name, enabled, forced in rows:
        assert enabled is True
        assert forced is True


async def test_security_definer_functions_pin_search_path():
    engine = await _app_engine()
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT p.proname, p.prosecdef, p.proconfig FROM pg_proc p "
                    "WHERE p.proname IN ('auth_user_by_email', 'auth_tenant_slug_exists', "
                    "'tenant_member_directory', 'my_workspaces', 'worker_tenant_ids_with_jobs')"
                )
            )
        ).all()
    await engine.dispose()
    assert len(rows) == 5
    for name, is_definer, config in rows:
        assert is_definer is True, name
        assert config is not None and any("search_path" in item for item in config), name
