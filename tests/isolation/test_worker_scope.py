"""Worker chỉ được chạm đúng tenant của job, không còn quyền đọc mọi tenant.

Trước `0006`, policy có nhánh `current_user = 'app_worker'` cho phép role này đọc/ghi toàn bộ
dữ liệu tenant. Nhánh đó đã bị xoá; worker phải có context ký riêng cho từng tenant.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine

from tests.isolation.rls_context import forge_worker_context, set_worker_context

pytestmark = pytest.mark.asyncio

TENANT_A = uuid.UUID("33333333-3333-3333-3333-333333333333")
TENANT_B = uuid.UUID("44444444-4444-4444-4444-444444444444")
USER_A = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
USER_B = uuid.UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")


async def _seed() -> None:
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(:a, 'worker-a@example.com', 'x'), (:b, 'worker-b@example.com', 'x')"
            ),
            {"a": USER_A, "b": USER_B},
        )
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, slug) VALUES "
                "(:a, 'Worker A', 'worker-a'), (:b, 'Worker B', 'worker-b')"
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
                "(:a, 'UC_WA', 'Kênh A'), (:b, 'UC_WB', 'Kênh B')"
            ),
            {"a": TENANT_A, "b": TENANT_B},
        )
        await conn.execute(
            text(
                "INSERT INTO background_jobs (tenant_id, kind, payload) VALUES "
                "(:a, 'analysis.run', '{}'::jsonb), (:b, 'analysis.run', '{}'::jsonb)"
            ),
            {"a": TENANT_A, "b": TENANT_B},
        )
    await engine.dispose()


def _worker_engine():
    return create_async_engine(os.environ["WORKER_DATABASE_URL"])


async def test_worker_without_context_sees_nothing():
    await _seed()
    engine = _worker_engine()
    async with engine.begin() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM channels")) == 0
        assert await conn.scalar(text("SELECT count(*) FROM background_jobs")) == 0
        assert await conn.scalar(text("SELECT count(*) FROM memberships")) == 0
    await engine.dispose()


async def test_worker_with_forged_context_sees_nothing():
    await _seed()
    engine = _worker_engine()
    async with engine.begin() as conn:
        await forge_worker_context(conn, tenant_id=TENANT_A)
        assert await conn.scalar(text("SELECT count(*) FROM channels")) == 0
    await engine.dispose()


async def test_worker_only_sees_assigned_tenant():
    await _seed()
    engine = _worker_engine()
    async with engine.begin() as conn:
        await set_worker_context(conn, tenant_id=TENANT_A)
        titles = (await conn.execute(text("SELECT title FROM channels"))).scalars().all()
        jobs = (await conn.execute(text("SELECT count(*) FROM background_jobs"))).scalar()
    await engine.dispose()
    assert titles == ["Kênh A"]
    assert jobs == 1


async def test_worker_cannot_insert_into_other_tenant():
    await _seed()
    engine = _worker_engine()
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await set_worker_context(conn, tenant_id=TENANT_A)
            await conn.execute(
                text(
                    "INSERT INTO channels (tenant_id, youtube_channel_id, title) "
                    "VALUES (:b, 'UC_WORKER_HACK', 'Chèn lậu')"
                ),
                {"b": TENANT_B},
            )
    await engine.dispose()


async def test_worker_update_and_delete_are_scoped():
    await _seed()
    engine = _worker_engine()
    async with engine.begin() as conn:
        await set_worker_context(conn, tenant_id=TENANT_A)
        updated = await conn.execute(
            text("UPDATE channels SET title = 'hacked' WHERE tenant_id = :b"), {"b": TENANT_B}
        )
        deleted = await conn.execute(
            text("DELETE FROM background_jobs WHERE tenant_id = :b"), {"b": TENANT_B}
        )
    await engine.dispose()
    assert updated.rowcount == 0
    assert deleted.rowcount == 0

    admin = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with admin.begin() as conn:
        titles = (
            (await conn.execute(text("SELECT title FROM channels WHERE tenant_id = :b"), {"b": TENANT_B}))
            .scalars()
            .all()
        )
        jobs = await conn.scalar(
            text("SELECT count(*) FROM background_jobs WHERE tenant_id = :b"), {"b": TENANT_B}
        )
    await admin.dispose()
    assert titles == ["Kênh B"]
    assert jobs == 1


async def test_worker_cannot_read_users_or_tenants():
    await _seed()
    engine = _worker_engine()
    with pytest.raises(DBAPIError):
        async with engine.begin() as conn:
            await set_worker_context(conn, tenant_id=TENANT_A)
            await conn.execute(text("SELECT email FROM users"))
    with pytest.raises(DBAPIError):
        async with engine.begin() as conn:
            await set_worker_context(conn, tenant_id=TENANT_A)
            await conn.execute(text("SELECT name FROM tenants"))
    await engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM tenant_member_directory()",
        "SELECT * FROM my_workspaces()",
        "SELECT * FROM auth_user_by_email('worker-a@example.com')",
        "SELECT auth_password_hash_by_id(:uid)",
    ],
)
async def test_worker_cannot_call_pii_functions(statement):
    await _seed()
    engine = _worker_engine()
    with pytest.raises(DBAPIError):
        async with engine.begin() as conn:
            await set_worker_context(conn, tenant_id=TENANT_A)
            await conn.execute(text(statement), {"uid": str(USER_A)})
    await engine.dispose()


async def test_worker_job_discovery_returns_only_tenants_with_jobs():
    """Đường đọc chéo tenant duy nhất còn lại: danh sách tenant_id có job đến hạn."""
    await _seed()
    engine = _worker_engine()
    async with engine.begin() as conn:
        tenants = (
            (await conn.execute(text("SELECT tenant_id FROM worker_tenant_ids_with_jobs()"))).scalars().all()
        )
    await engine.dispose()
    assert set(tenants) == {TENANT_A, TENANT_B}


async def test_worker_authorized_tenant_ids_is_empty():
    """Worker không có danh tính người dùng nên không mượn được membership của ai."""
    await _seed()
    engine = _worker_engine()
    async with engine.begin() as conn:
        await set_worker_context(conn, tenant_id=TENANT_A)
        ids = (await conn.execute(text("SELECT app_authorized_tenant_ids()"))).scalars().all()
        verified_user = await conn.scalar(text("SELECT app_identity_verified_user()"))
    await engine.dispose()
    assert ids == []
    assert verified_user is None
