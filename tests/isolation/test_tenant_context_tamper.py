"""Giả mạo tenant context (mô phỏng SQL injection) không đọc/ghi được tenant khác.

Mọi assertion chạy bằng role ứng dụng thật (`app_rw`), không dùng superuser.
Dữ liệu mồi được tạo bằng connection quản trị — đó là bước setup, không phải
điều kiện được kiểm chứng.
"""

from __future__ import annotations

import os
import uuid

import pytest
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
                "(:a, 'tamper-a@example.com', 'hash-a'), (:b, 'tamper-b@example.com', 'hash-b')"
            ),
            {"a": USER_A, "b": USER_B},
        )
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, slug) VALUES "
                "(:a, 'Tenant A', 'tamper-a'), (:b, 'Tenant B', 'tamper-b')"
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
                "(:a, 'UC_TA', 'Kênh A'), (:b, 'UC_TB', 'Kênh B')"
            ),
            {"a": TENANT_A, "b": TENANT_B},
        )
        await conn.execute(
            text(
                "INSERT INTO audit_logs (id, tenant_id, action, created_at) VALUES "
                "(:a, :ta, 'secret.of.a', now()), (:b, :tb, 'secret.of.b', now())"
            ),
            {"a": uuid.uuid4(), "b": uuid.uuid4(), "ta": TENANT_A, "tb": TENANT_B},
        )
    await engine.dispose()


def _engine():
    return create_async_engine(os.environ["DATABASE_URL"])


async def _forge(conn, *, tenant: uuid.UUID, user: uuid.UUID) -> None:
    """Đặt GUC như một câu SQL injection có thể làm — không có chữ ký danh tính."""
    await forge_user_context(conn, user_id=user, tenant_id=tenant)


async def _sign(conn, *, tenant: uuid.UUID, user: uuid.UUID) -> None:
    """Context hợp lệ do ứng dụng ký (mô phỏng request bình thường)."""
    await set_user_context(conn, user_id=user, tenant_id=tenant)


async def test_forged_tenant_context_reads_nothing():
    await _seed()
    engine = _engine()
    async with engine.begin() as conn:
        await _forge(conn, tenant=TENANT_B, user=USER_A)  # A không phải thành viên B
        channels = (await conn.execute(text("SELECT title FROM channels"))).scalars().all()
        audits = (await conn.execute(text("SELECT action FROM audit_logs"))).scalars().all()
    await engine.dispose()
    assert channels == []
    assert audits == []


async def test_forged_tenant_context_cannot_write():
    await _seed()
    engine = _engine()
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await _forge(conn, tenant=TENANT_B, user=USER_A)
            await conn.execute(
                text(
                    "INSERT INTO channels (tenant_id, youtube_channel_id, title) "
                    "VALUES (:b, 'UC_HACK', 'Kênh chèn lậu')"
                ),
                {"b": TENANT_B},
            )
    await engine.dispose()


async def test_forged_tenant_context_cannot_update_or_delete():
    await _seed()
    engine = _engine()
    async with engine.begin() as conn:
        await _forge(conn, tenant=TENANT_B, user=USER_A)
        updated = await conn.execute(
            text("UPDATE channels SET title = 'hacked' WHERE tenant_id = :b"), {"b": TENANT_B}
        )
        deleted = await conn.execute(text("DELETE FROM channels WHERE tenant_id = :b"), {"b": TENANT_B})
        remaining = (await conn.execute(text("SELECT count(*) FROM channels"), {"b": TENANT_B})).scalar()
    await engine.dispose()
    assert updated.rowcount == 0
    assert deleted.rowcount == 0
    assert remaining == 0  # không thấy dòng nào của tenant B


async def test_cannot_move_row_into_another_tenant():
    """Context hợp lệ của A nhưng ghi `tenant_id = B` → vi phạm WITH CHECK."""
    await _seed()
    engine = _engine()
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await _sign(conn, tenant=TENANT_A, user=USER_A)
            await conn.execute(
                text("UPDATE channels SET tenant_id = :b WHERE tenant_id = :a"),
                {"a": TENANT_A, "b": TENANT_B},
            )
    await engine.dispose()


async def test_cannot_add_self_to_foreign_tenant():
    """Đây là đường leo thang nguy hiểm nhất: tự thêm mình vào tenant người khác."""
    await _seed()
    engine = _engine()
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await _forge(conn, tenant=TENANT_B, user=USER_A)
            await conn.execute(
                text("INSERT INTO memberships (tenant_id, user_id, role) VALUES (:b, :ua, 'owner')"),
                {"b": TENANT_B, "ua": USER_A},
            )
    await engine.dispose()


async def test_cannot_promote_self_inside_foreign_tenant():
    await _seed()
    engine = _engine()
    async with engine.begin() as conn:
        await _forge(conn, tenant=TENANT_B, user=USER_A)
        result = await conn.execute(
            text("UPDATE memberships SET role = 'owner' WHERE tenant_id = :b AND user_id = :ua"),
            {"b": TENANT_B, "ua": USER_A},
        )
    await engine.dispose()
    assert result.rowcount == 0


async def test_forged_context_does_not_leak_member_directory():
    """Không có chữ ký → mọi hàm definer trả rỗng, kể cả danh bạ và danh sách workspace."""
    await _seed()
    engine = _engine()
    async with engine.begin() as conn:
        await _forge(conn, tenant=TENANT_B, user=USER_A)
        directory = (await conn.execute(text("SELECT email FROM tenant_member_directory()"))).scalars().all()
        workspaces = (await conn.execute(text("SELECT name FROM my_workspaces()"))).scalars().all()
    await engine.dispose()
    assert directory == []
    assert workspaces == []


async def test_signed_context_cannot_reach_foreign_tenant_directory():
    """Chữ ký hợp lệ của A nhưng trỏ tenant B (A không là thành viên) → danh bạ rỗng."""
    await _seed()
    engine = _engine()
    async with engine.begin() as conn:
        await _sign(conn, tenant=TENANT_B, user=USER_A)
        directory = (await conn.execute(text("SELECT email FROM tenant_member_directory()"))).scalars().all()
        workspaces = (await conn.execute(text("SELECT name FROM my_workspaces()"))).scalars().all()
    await engine.dispose()
    assert directory == []
    assert workspaces == ["Tenant A"]


async def test_member_of_both_tenants_sees_only_current_tenant():
    """Có membership cả hai tenant vẫn chỉ thấy tenant đang đặt trong context."""
    await _seed()
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO memberships (tenant_id, user_id, role) VALUES (:b, :ua, 'viewer')"),
            {"b": TENANT_B, "ua": USER_A},
        )
    await engine.dispose()

    engine = _engine()
    async with engine.begin() as conn:
        await _sign(conn, tenant=TENANT_B, user=USER_A)
        channels = (await conn.execute(text("SELECT title FROM channels"))).scalars().all()
    await engine.dispose()
    assert channels == ["Kênh B"]
