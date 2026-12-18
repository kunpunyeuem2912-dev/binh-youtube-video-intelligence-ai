"""Kiểm soát role migration: quyền owner, BYPASSRLS, NO FORCE và khoá ký.

`app_migrator` sở hữu bảng nên về lý thuyết có thể `NO FORCE ROW LEVEL SECURITY`. Các hàng rào:
- không phải superuser, không `BYPASSRLS`, không `CREATEROLE`;
- không là thành viên của role nào khác (không `SET ROLE app_definer`);
- khoá ký nằm trong bảng `app_rls_secret` bật FORCE RLS **không policy** → chủ bảng cũng không đọc;
- credential migration không xuất hiện ở API/worker (compose + config guard).
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio

TENANT_A = uuid.UUID("55555555-5555-5555-5555-555555555555")
USER_A = uuid.UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")


async def _seed() -> None:
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (:a, 'migrator@example.com', 'x')"),
            {"a": USER_A},
        )
        await conn.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:a, 'Migrator', 'migrator')"),
            {"a": TENANT_A},
        )
        await conn.execute(
            text("INSERT INTO memberships (tenant_id, user_id, role) VALUES (:a, :u, 'owner')"),
            {"a": TENANT_A, "u": USER_A},
        )
        await conn.execute(
            text(
                "INSERT INTO channels (tenant_id, youtube_channel_id, title) "
                "VALUES (:a, 'UC_MIG', 'Kênh Migration')"
            ),
            {"a": TENANT_A},
        )
    await engine.dispose()


def _migrator_engine():
    return create_async_engine(os.environ["MIGRATOR_DATABASE_URL"])


async def test_migrator_is_not_superuser_or_bypassrls():
    engine = _migrator_engine()
    async with engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text(
                        "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication "
                        "FROM pg_roles WHERE rolname = 'app_migrator'"
                    )
                )
            )
            .mappings()
            .one()
        )
    await engine.dispose()
    assert row["rolsuper"] is False
    assert row["rolbypassrls"] is False
    assert row["rolcreaterole"] is False
    assert row["rolcreatedb"] is False
    assert row["rolreplication"] is False


async def test_migrator_cannot_set_role_to_definer_or_app_roles():
    engine = _migrator_engine()
    for target in ("app_definer", "app_rw", "app_auth", "app_worker"):
        with pytest.raises(DBAPIError):
            async with engine.begin() as conn:
                await conn.execute(text(f"SET ROLE {target}"))
    await engine.dispose()


async def test_no_role_membership_between_app_roles():
    engine = _migrator_engine()
    async with engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        """
                        SELECT r.rolname AS member, g.rolname AS granted
                        FROM pg_auth_members m
                        JOIN pg_roles r ON r.oid = m.member
                        JOIN pg_roles g ON g.oid = m.roleid
                        WHERE r.rolname LIKE 'app!_%' ESCAPE '!'
                           OR g.rolname LIKE 'app!_%' ESCAPE '!'
                        """
                    )
                )
            )
            .mappings()
            .all()
        )
    await engine.dispose()
    assert rows == [], f"có membership chéo giữa role ứng dụng: {rows}"


async def test_migrator_cannot_read_signing_secret():
    """`app_migrator` không có quyền trên bảng khoá (chủ bảng là `app_definer`)."""
    engine = _migrator_engine()
    with pytest.raises(DBAPIError):
        async with engine.begin() as conn:
            await conn.execute(text("SELECT secret FROM app_rls_secret"))
    await engine.dispose()


async def test_app_role_cannot_read_signing_secret():
    engine = create_async_engine(os.environ["DATABASE_URL"])
    with pytest.raises(DBAPIError):
        async with engine.begin() as conn:
            await conn.execute(text("SELECT secret FROM app_rls_secret"))
    await engine.dispose()


async def test_secret_table_is_force_rls_protected():
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text(
                        "SELECT relrowsecurity, relforcerowsecurity, pg_get_userbyid(relowner) AS owner "
                        "FROM pg_class WHERE relname = 'app_rls_secret'"
                    )
                )
            )
            .mappings()
            .one()
        )
        policies = await conn.scalar(
            text("SELECT count(*) FROM pg_policies WHERE tablename = 'app_rls_secret'")
        )
    await engine.dispose()
    assert row["relrowsecurity"] is True
    assert row["relforcerowsecurity"] is True
    assert row["owner"] == "app_definer"
    assert policies == 0


async def test_migrator_cannot_read_tenant_data_without_context():
    await _seed()
    engine = _migrator_engine()
    async with engine.begin() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM channels")) == 0
        assert await conn.scalar(text("SELECT count(*) FROM users")) == 0
        assert await conn.scalar(text("SELECT count(*) FROM memberships")) == 0
    await engine.dispose()


async def test_migrator_cannot_forge_identity():
    """Kể cả owner cũng không qua được policy khi không có chữ ký hợp lệ."""
    await _seed()
    engine = _migrator_engine()
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(USER_A)})
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_A)})
        assert await conn.scalar(text("SELECT count(*) FROM channels")) == 0
    await engine.dispose()


async def test_definer_role_cannot_login():
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.connect() as conn:
        can_login = await conn.scalar(text("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'app_definer'"))
        bypass = await conn.scalar(text("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'app_definer'"))
    await engine.dispose()
    assert can_login is False
    assert bypass is True


async def test_api_worker_do_not_carry_migration_credential():
    """Bất biến cấu hình: chỉ service migrate có DSN của role migration."""
    from app.core.config import Settings

    settings = Settings(
        APP_ENV="production",
        DATABASE_URL="postgresql+asyncpg://app_rw:x@db/byvia",
        MIGRATION_DATABASE_URL="postgresql+asyncpg://postgres:x@db/byvia",
        SECRET_KEY="k" * 48,
        RLS_SIGNING_KEY="r" * 40,
        CORS_ORIGINS="https://app.example.com",
    )
    with pytest.raises(RuntimeError, match="MIGRATION_DATABASE_URL"):
        settings.validate_for_startup()
