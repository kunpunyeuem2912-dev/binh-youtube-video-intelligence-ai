"""Tách quyền theo role và cô lập password hash ở tầng database.

Không dùng superuser để kiểm chứng quyền: mỗi role đăng nhập bằng chính
credential của nó. Connection quản trị chỉ dùng để đọc metadata `pg_roles`
và tạo dữ liệu mồi.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio

USER_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
TENANT_A = uuid.UUID("11111111-1111-1111-1111-111111111111")

HASH_A = "argon2id$v=19$m=65536,t=3,p=4$hash-a-secret"
HASH_B = "argon2id$v=19$m=65536,t=3,p=4$hash-b-secret"


async def _seed() -> None:
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(:a, 'role-a@example.com', :ha), (:b, 'role-b@example.com', :hb)"
            ),
            {"a": USER_A, "b": USER_B, "ha": HASH_A, "hb": HASH_B},
        )
        await conn.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:a, 'Role A', 'role-a')"),
            {"a": TENANT_A},
        )
        await conn.execute(
            text("INSERT INTO memberships (tenant_id, user_id, role) VALUES (:a, :ua, 'owner')"),
            {"a": TENANT_A, "ua": USER_A},
        )
    await engine.dispose()


def _engine(env_key: str):
    return create_async_engine(os.environ[env_key])


async def test_app_rw_cannot_select_password_hash():
    await _seed()
    engine = _engine("DATABASE_URL")
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await conn.execute(text("SELECT password_hash FROM users LIMIT 1"))
    await engine.dispose()


async def test_app_rw_cannot_execute_credential_functions():
    await _seed()
    engine = _engine("DATABASE_URL")
    for sql in (
        "SELECT * FROM auth_credentials_by_email('role-a@example.com')",
        f"SELECT auth_password_hash_by_id('{USER_A}')",
    ):
        with pytest.raises(ProgrammingError):
            async with engine.begin() as conn:
                await conn.execute(text(sql))
    await engine.dispose()


async def test_app_auth_reads_one_hash_by_exact_email_only():
    await _seed()
    engine = _engine("AUTH_DATABASE_URL")
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text("SELECT id, password_hash FROM auth_credentials_by_email(:e)"),
                {"e": "role-a@example.com"},
            )
        ).all()
        empty = (
            await conn.execute(
                text("SELECT * FROM auth_credentials_by_email(:e)"), {"e": "khong-ton-tai@example.com"}
            )
        ).all()
    await engine.dispose()
    assert rows == [(USER_A, HASH_A)]
    assert empty == []


async def test_app_auth_cannot_select_password_hash_column():
    """Ngay cả role xác thực cũng không SELECT hàng loạt được hash."""
    await _seed()
    engine = _engine("AUTH_DATABASE_URL")
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await conn.execute(text("SELECT password_hash FROM users"))
    await engine.dispose()


async def test_app_auth_hash_lookup_returns_no_other_user():
    await _seed()
    engine = _engine("AUTH_DATABASE_URL")
    async with engine.begin() as conn:
        rows = (
            (
                await conn.execute(
                    text("SELECT password_hash FROM auth_credentials_by_email(:e)"),
                    {"e": "role-b@example.com"},
                )
            )
            .scalars()
            .all()
        )
    await engine.dispose()
    assert rows == [HASH_B]  # đúng email yêu cầu, không trả cả bảng


async def test_app_worker_cannot_touch_identity_tables():
    await _seed()
    engine = _engine("WORKER_DATABASE_URL")
    for sql in ("SELECT count(*) FROM users", "SELECT count(*) FROM tenants"):
        with pytest.raises(ProgrammingError):
            async with engine.begin() as conn:
                await conn.execute(text(sql))
    await engine.dispose()


async def test_app_rw_cannot_delete_identity_rows():
    await _seed()
    engine = _engine("DATABASE_URL")
    for sql in ("DELETE FROM users", "DELETE FROM tenants"):
        with pytest.raises(ProgrammingError):
            async with engine.begin() as conn:
                await conn.execute(text(sql))
    await engine.dispose()


async def test_role_attributes_are_least_privilege():
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT rolname, rolsuper, rolbypassrls, rolcanlogin FROM pg_roles "
                    "WHERE rolname IN ('app_rw','app_auth','app_worker','app_migrator','app_definer')"
                )
            )
        ).all()
    await engine.dispose()
    roles = {row[0]: {"super": row[1], "bypass": row[2], "login": row[3]} for row in rows}

    for name in ("app_rw", "app_auth", "app_worker", "app_migrator"):
        assert roles[name]["super"] is False, f"{name} không được là superuser"
        assert roles[name]["bypass"] is False, f"{name} không được BYPASSRLS"

    assert roles["app_definer"]["super"] is False
    assert roles["app_definer"]["bypass"] is True
    assert roles["app_definer"]["login"] is False, "app_definer chỉ được dùng qua hàm definer"


async def test_definer_functions_pin_search_path():
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT p.proname, p.prosecdef, coalesce(array_to_string(p.proconfig, ','), '') "
                    "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'public' AND p.prosecdef"
                )
            )
        ).all()
    await engine.dispose()
    assert rows, "phải có hàm SECURITY DEFINER"
    for name, is_definer, config in rows:
        assert is_definer is True
        assert "search_path=public" in config.replace(" ", ""), f"{name} chưa pin search_path"


async def test_app_migrator_can_run_ddl_for_future_migrations():
    """Role migration phải đủ quyền cho migration mới, nhưng không phải superuser."""
    await _seed()
    engine = _engine("MIGRATOR_DATABASE_URL")
    async with engine.begin() as conn:
        await conn.execute(text("CREATE TABLE migrator_ddl_probe (id integer)"))
        await conn.execute(text("ALTER TABLE migrator_ddl_probe ADD COLUMN note text"))
        await conn.execute(text("DROP TABLE migrator_ddl_probe"))
    await engine.dispose()


async def test_app_migrator_is_still_subject_to_rls():
    """Chủ sở hữu bảng vẫn bị RLS chặn (FORCE ROW LEVEL SECURITY).

    Bảng phải có dữ liệu thật, nếu không assertion `count == 0` là vô nghĩa.
    """
    await _seed()
    admin = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO channels (tenant_id, youtube_channel_id, title) "
                "VALUES (:t, 'UCforceRlsProbe000000000', 'Kênh riêng của tenant A')"
            ),
            {"t": TENANT_A},
        )
    await admin.dispose()

    engine = _engine("MIGRATOR_DATABASE_URL")
    async with engine.begin() as conn:
        channels = (await conn.execute(text("SELECT count(*) FROM channels"))).scalar()
        users = (await conn.execute(text("SELECT count(*) FROM users"))).scalar()
    await engine.dispose()
    assert channels == 0
    assert users == 0


async def test_all_tenant_tables_force_rls():
    """Mọi bảng có RLS phải bật FORCE, nếu không chủ bảng (app_migrator) đọc được hết."""
    engine = _engine("MIGRATION_DATABASE_URL")
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT relname FROM pg_class WHERE relkind = 'r' "
                    "AND relnamespace = 'public'::regnamespace "
                    "AND relrowsecurity AND NOT relforcerowsecurity ORDER BY 1"
                )
            )
        ).scalars()
        missing = list(rows)
    await engine.dispose()
    assert missing == [], f"Bảng chưa FORCE RLS: {missing}"


async def test_app_roles_cannot_set_role_or_escalate():
    """Không role ứng dụng nào được đổi role/session authorization."""
    admin = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with admin.begin() as conn:
        grants = (
            await conn.execute(
                text(
                    "SELECT g.rolname || ' -> ' || m.rolname FROM pg_auth_members am "
                    "JOIN pg_roles g ON g.oid = am.roleid JOIN pg_roles m ON m.oid = am.member "
                    "WHERE g.rolname LIKE 'app!_%' OR m.rolname LIKE 'app!_%' ESCAPE '!'"
                )
            )
        ).scalars()
        grants = list(grants)
    await admin.dispose()
    assert grants == [], f"Role ứng dụng không được cấp membership: {grants}"

    for env_key in ("DATABASE_URL", "AUTH_DATABASE_URL", "WORKER_DATABASE_URL"):
        engine = _engine(env_key)
        for target in ("app_definer", "app_migrator", "postgres"):
            with pytest.raises(ProgrammingError):
                async with engine.begin() as conn:
                    await conn.execute(text(f'SET ROLE "{target}"'))
        with pytest.raises(ProgrammingError):
            async with engine.begin() as conn:
                await conn.execute(text('SET SESSION AUTHORIZATION "app_definer"'))
        await engine.dispose()


async def test_app_roles_cannot_create_objects_in_public_schema():
    """Không tạo được hàm/bảng giả trong `public` để che hàm policy."""
    for env_key in ("DATABASE_URL", "AUTH_DATABASE_URL", "WORKER_DATABASE_URL"):
        engine = _engine(env_key)
        for sql in (
            "CREATE TABLE public.evil_probe (id int)",
            "CREATE FUNCTION public.app_authorized_tenant_ids() RETURNS SETOF uuid "
            "LANGUAGE sql AS 'SELECT gen_random_uuid()'",
            "CREATE SCHEMA evil_probe",
        ):
            with pytest.raises(ProgrammingError):
                async with engine.begin() as conn:
                    await conn.execute(text(sql))
        await engine.dispose()


async def test_policy_functions_cannot_be_shadowed_by_temp_function():
    """Hàm policy là schema-qualified/OID-bound: hàm tạm không đánh lừa được RLS."""
    await _seed()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, false)"), {"u": str(USER_B)})
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(TENANT_A)})
        await conn.execute(
            text(
                "CREATE FUNCTION pg_temp.app_authorized_tenant_ids() RETURNS SETOF uuid "
                f"LANGUAGE sql AS 'SELECT ''{TENANT_A}''::uuid'"
            )
        )
        await conn.execute(text("SET search_path = pg_temp, public"))
        rows = (await conn.execute(text("SELECT count(*) FROM memberships"))).scalar()
    await engine.dispose()
    assert rows == 0, "Hàm tạm đã che được hàm policy — RLS bị vô hiệu"
