"""RLS ở tầng database: không phụ thuộc code ứng dụng."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio

TENANT_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
TENANT_B = uuid.UUID("22222222-2222-2222-2222-222222222222")
USER_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")


async def _seed() -> None:
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:a, 'A', 'a'), (:b, 'B', 'b')"),
            {"a": TENANT_A, "b": TENANT_B},
        )
        await conn.execute(
            text(
                "INSERT INTO channels (tenant_id, youtube_channel_id, title) VALUES "
                "(:a, 'UC_A', 'Kênh A'), (:b, 'UC_B', 'Kênh B')"
            ),
            {"a": TENANT_A, "b": TENANT_B},
        )
        await conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(:ua, 'a@example.com', 'x'), (:ub, 'b@example.com', 'x')"
            ),
            {"ua": USER_A, "ub": USER_B},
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


async def test_without_tenant_context_no_rows_visible():
    await _seed()
    engine = await _app_engine()
    async with engine.connect() as conn:
        count = await conn.scalar(text("SELECT count(*) FROM channels"))
    await engine.dispose()
    assert count == 0


async def test_tenant_context_alone_is_not_enough():
    """Đặt app.tenant_id (như SQL injection) mà không phải thành viên → không thấy gì."""
    await _seed()
    engine = await _app_engine()
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_A)})
        rows = (await conn.execute(text("SELECT title FROM channels"))).scalars().all()
    await engine.dispose()
    assert rows == []


async def test_with_member_context_only_own_rows():
    await _seed()
    engine = await _app_engine()
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_A)})
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(USER_A)})
        rows = (await conn.execute(text("SELECT title FROM channels"))).scalars().all()
    await engine.dispose()
    assert rows == ["Kênh A"]


async def test_cross_tenant_write_is_blocked():
    await _seed()
    engine = await _app_engine()
    with pytest.raises(Exception) as excinfo:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(TENANT_A)})
            await conn.execute(
                text("INSERT INTO channels (tenant_id, youtube_channel_id, title) VALUES (:t, 'UC_X', 'x')"),
                {"t": str(TENANT_B)},
            )
    await engine.dispose()
    assert "row-level security" in str(excinfo.value).lower()


async def test_audit_logs_cannot_be_deleted_by_app_role():
    engine = await _app_engine()
    async with engine.connect() as conn:
        can_delete = await conn.scalar(text("SELECT has_table_privilege('app_rw', 'audit_logs', 'DELETE')"))
    await engine.dispose()
    assert can_delete is False


async def test_rls_enabled_on_all_tenant_tables():
    tenant_tables = [
        "memberships",
        "invitations",
        "refresh_tokens",
        "oauth_connections",
        "audit_logs",
        "channels",
        "videos",
        "video_metrics_snapshots",
        "transcripts",
        "analyses",
        "agent_runs",
        "agent_artifacts",
        "evidence_items",
        "reports",
        "usage_ledger",
        "background_jobs",
    ]
    engine = await _app_engine()
    async with engine.connect() as conn:
        enabled = (
            (
                await conn.execute(
                    text("SELECT relname FROM pg_class WHERE relrowsecurity AND relname = ANY(:tables)"),
                    {"tables": tenant_tables},
                )
            )
            .scalars()
            .all()
        )
    await engine.dispose()
    assert sorted(enabled) == sorted(tenant_tables)
