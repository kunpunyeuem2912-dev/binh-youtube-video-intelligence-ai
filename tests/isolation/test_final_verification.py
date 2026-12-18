"""Xác minh bảo mật cuối (final verification) trên PostgreSQL thật.

Kịch bản: **2 tenant × 2 user** (owner + analyst), dữ liệu tenant thật trong `channels`
và `background_jobs`. Mỗi kiểm chứng dùng đúng credential của role (không dùng superuser
để chứng minh quyền), connection quản trị chỉ dùng để seed và đọc metadata.

Nhóm kiểm chứng:
1. User A không đọc/sửa/xoá dữ liệu tenant B (SQL với role `app_rw` + API thật).
2. User A không đọc dòng `users` của user B, không đọc `password_hash`.
3. Trong cùng tenant: dữ liệu workspace dùng chung theo thiết kế, nhưng credential và
   hành động quản trị vẫn bị chặn.
4. Worker chỉ chạm tenant của job được giao.
5. Chữ ký identity: thiếu/sai/hết hạn/đổi tenant/đổi user/chép chữ ký/đổi khoá → 0 dòng.
6. Role: không `BYPASSRLS`, không membership, không `SET ROLE`, không đọc `app_rls_secret`.
"""

from __future__ import annotations

import os
import time
import uuid

import pytest
from app.core.config import get_settings
from app.core.identity import user_context, worker_context
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import auth_header
from tests.isolation.rls_context import (
    forge_user_context,
    forge_worker_context,
    set_user_context,
    set_worker_context,
)

pytestmark = pytest.mark.asyncio

PASSWORD = "MatKhauRatManh123"

TENANT_A = uuid.UUID("a1111111-1111-1111-1111-111111111111")
TENANT_B = uuid.UUID("b2222222-2222-2222-2222-222222222222")
USER_A1 = uuid.UUID("a1000000-0000-0000-0000-000000000001")  # owner tenant A
USER_A2 = uuid.UUID("a2000000-0000-0000-0000-000000000002")  # analyst tenant A
USER_B1 = uuid.UUID("b1000000-0000-0000-0000-000000000003")  # owner tenant B
USER_B2 = uuid.UUID("b2000000-0000-0000-0000-000000000004")  # analyst tenant B

CHANNEL_A = uuid.UUID("ca000000-0000-0000-0000-00000000000a")
CHANNEL_B = uuid.UUID("cb000000-0000-0000-0000-00000000000b")
JOB_A = uuid.UUID("1a000000-0000-0000-0000-00000000000a")
JOB_B = uuid.UUID("1b000000-0000-0000-0000-00000000000b")

TENANT_TABLES = ("channels", "background_jobs")


async def _seed_scenario() -> None:
    """2 tenant, 4 user, 1 kênh + 1 job cho mỗi tenant (seed bằng quyền quản trị)."""
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(:a1, 'owner-a@example.com', 'argon2id$hash-a1'),"
                "(:a2, 'analyst-a@example.com', 'argon2id$hash-a2'),"
                "(:b1, 'owner-b@example.com', 'argon2id$hash-b1'),"
                "(:b2, 'analyst-b@example.com', 'argon2id$hash-b2')"
            ),
            {"a1": USER_A1, "a2": USER_A2, "b1": USER_B1, "b2": USER_B2},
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
                "(:a, :a1, 'owner'), (:a, :a2, 'analyst'), "
                "(:b, :b1, 'owner'), (:b, :b2, 'analyst')"
            ),
            {"a": TENANT_A, "b": TENANT_B, "a1": USER_A1, "a2": USER_A2, "b1": USER_B1, "b2": USER_B2},
        )
        await conn.execute(
            text(
                "INSERT INTO channels (id, tenant_id, youtube_channel_id, title) VALUES "
                "(:ca, :a, 'UC_TENANT_A', 'Kênh của A'), (:cb, :b, 'UC_TENANT_B', 'Kênh của B')"
            ),
            {"ca": CHANNEL_A, "cb": CHANNEL_B, "a": TENANT_A, "b": TENANT_B},
        )
        await conn.execute(
            text(
                "INSERT INTO background_jobs (id, tenant_id, kind, status) VALUES "
                "(:ja, :a, 'analysis.run', 'queued'), (:jb, :b, 'analysis.run', 'queued')"
            ),
            {"ja": JOB_A, "jb": JOB_B, "a": TENANT_A, "b": TENANT_B},
        )
    await engine.dispose()


def _engine(env_key: str):
    return create_async_engine(os.environ[env_key])


async def _count(conn, sql: str, **params) -> int:
    return int(await conn.scalar(text(sql), params or None) or 0)


# ----------------------------------------------------------------- 1. cross-tenant (SQL)
@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_user_a_cannot_read_update_delete_tenant_b_rows(table):
    """Role thật `app_rw` + context đã ký của user A/tenant A: tenant B vô hình và bất biến."""
    await _seed_scenario()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)

        assert await _count(conn, f"SELECT count(*) FROM {table} WHERE tenant_id = :b", b=TENANT_B) == 0
        assert await _count(conn, f"SELECT count(*) FROM {table} WHERE tenant_id = :a", a=TENANT_A) == 1

        updated = await conn.scalar(
            text(f"UPDATE {table} SET tenant_id = tenant_id WHERE tenant_id = :b RETURNING 1"),
            {"b": TENANT_B},
        )
        assert updated is None, "UPDATE xuyên tenant phải không ảnh hưởng dòng nào"

        deleted = await conn.scalar(
            text(f"DELETE FROM {table} WHERE tenant_id = :b RETURNING 1"), {"b": TENANT_B}
        )
        assert deleted is None, "DELETE xuyên tenant phải không ảnh hưởng dòng nào"
    await engine.dispose()

    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        assert await _count(conn, f"SELECT count(*) FROM {table} WHERE tenant_id = :b", b=TENANT_B) == 1
    await admin.dispose()


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_user_a_cannot_insert_into_tenant_b(table):
    """INSERT gán `tenant_id` của B bị `WITH CHECK` từ chối."""
    await _seed_scenario()
    engine = _engine("DATABASE_URL")
    sql = {
        "channels": "INSERT INTO channels (tenant_id, youtube_channel_id, title) VALUES (:b, 'UC_X', 'x')",
        "background_jobs": "INSERT INTO background_jobs (tenant_id, kind) VALUES (:b, 'x')",
    }[table]
    with pytest.raises(DBAPIError) as excinfo:
        async with engine.begin() as conn:
            await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)
            await conn.execute(text(sql), {"b": TENANT_B})
    await engine.dispose()
    assert "row-level security" in str(excinfo.value).lower()


async def test_user_a_cannot_read_other_user_row_or_password_hash():
    """`users` là bảng toàn cục: mỗi user chỉ thấy chính mình; hash bị cô lập ở tầng cột."""
    await _seed_scenario()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM users") == 1
        assert await _count(conn, "SELECT count(*) FROM users WHERE id = :u", u=USER_B1) == 0
        assert await _count(conn, "SELECT count(*) FROM users WHERE id = :u", u=USER_A2) == 0
        assert await _count(conn, "SELECT count(*) FROM users WHERE id = :u", u=USER_A1) == 1
    await engine.dispose()

    for env_key in ("DATABASE_URL", "AUTH_DATABASE_URL", "WORKER_DATABASE_URL"):
        engine = _engine(env_key)
        with pytest.raises(ProgrammingError):
            async with engine.begin() as conn:
                await conn.execute(text("SELECT password_hash FROM users LIMIT 1"))
        await engine.dispose()


async def test_switching_tenant_in_context_does_not_leak_other_tenant():
    """Context đã ký trỏ sang tenant B (user A không phải thành viên): **không** dữ liệu nào của B lộ.

    Từ `0007`, `tenants_self_select` đòi membership (hoặc tenant rỗng lúc đăng ký, hoặc lời mời
    đang chờ) nên cả hàng `tenants` của B cũng không đọc được — R-3 đã đóng.
    """
    await _seed_scenario()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_B)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        assert await _count(conn, "SELECT count(*) FROM background_jobs") == 0
        assert await _count(conn, "SELECT count(*) FROM tenants") == 0
        assert await _count(conn, "SELECT count(*) FROM tenants WHERE id = :b", b=TENANT_B) == 0
        # `memberships_select` cho phép thấy membership của chính mình (để chọn workspace khi login),
        # nhưng không thấy membership nào của tenant B.
        assert await _count(conn, "SELECT count(*) FROM memberships WHERE tenant_id = :b", b=TENANT_B) == 0
        assert await _count(conn, "SELECT count(*) FROM memberships") == 1
    await engine.dispose()


async def test_tenant_row_is_readable_for_own_membership():
    """Đối chứng: cùng user A nhưng context tenant A (có membership) vẫn đọc được hàng tenants của A."""
    await _seed_scenario()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM tenants WHERE id = :a", a=TENANT_A) == 1
        assert await _count(conn, "SELECT count(*) FROM tenants WHERE id = :b", b=TENANT_B) == 0
    await engine.dispose()


async def test_tenants_policy_definition_requires_membership():
    """Policy `tenants_self_select/update` phải tham chiếu membership, không chỉ `id = context`."""
    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        rows = (
            (
                await conn.execute(
                    text("SELECT policyname, qual, with_check FROM pg_policies WHERE tablename = 'tenants'")
                )
            )
            .mappings()
            .all()
        )
    await admin.dispose()

    by_name = {row["policyname"]: row for row in rows}
    assert set(by_name) == {"tenants_self_select", "tenants_self_insert", "tenants_self_update"}
    for name in ("tenants_self_select", "tenants_self_update"):
        assert "app_authorized_tenant_ids" in by_name[name]["qual"], name
    assert "app_tenant_has_no_members" in by_name["tenants_self_select"]["qual"]
    assert "app_invitation_allows_membership" in by_name["tenants_self_select"]["qual"]
    assert "app_authorized_tenant_ids" in by_name["tenants_self_update"]["with_check"]


async def test_tenant_row_not_writable_without_membership():
    """UPDATE hàng `tenants` của B bằng context A: 0 dòng, tên B không đổi."""
    await _seed_scenario()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_B)
        changed = await conn.execute(
            text("UPDATE tenants SET name = 'hijacked' WHERE id = :b RETURNING id"), {"b": TENANT_B}
        )
        assert changed.first() is None
    await engine.dispose()

    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        name = (await conn.execute(text("SELECT name FROM tenants WHERE id = :b"), {"b": TENANT_B})).scalar()
    await admin.dispose()
    assert name == "Tenant B"


# ----------------------------------------------------------------- 2. cross-tenant (API)
async def test_api_user_a_cannot_see_or_modify_tenant_b(client):
    """Token thật của owner A: không thấy member/invitation của B, sửa/xoá đều 404."""
    await _seed_scenario()
    settings = get_settings()
    from app.core.security import create_access_token

    token_a, _ = create_access_token(user_id=USER_A1, tenant_id=TENANT_A, role="owner", settings=settings)
    token_b, _ = create_access_token(user_id=USER_B1, tenant_id=TENANT_B, role="owner", settings=settings)

    members_a = await client.get("/api/v1/tenants/current/members", headers=auth_header(token_a))
    assert members_a.status_code == 200
    assert {row["email"] for row in members_a.json()} == {"owner-a@example.com", "analyst-a@example.com"}

    members_b = await client.get("/api/v1/tenants/current/members", headers=auth_header(token_b))
    victim_membership = next(row["id"] for row in members_b.json() if row["email"] == "analyst-b@example.com")

    patched = await client.patch(
        f"/api/v1/tenants/current/members/{victim_membership}",
        json={"role": "viewer"},
        headers=auth_header(token_a),
    )
    assert patched.status_code == 404
    assert patched.json()["error"]["code"] == "MEMBER_NOT_FOUND"

    deleted = await client.delete(
        f"/api/v1/tenants/current/members/{victim_membership}", headers=auth_header(token_a)
    )
    assert deleted.status_code == 404

    tenant_a = await client.get("/api/v1/tenants/current", headers=auth_header(token_a))
    assert tenant_a.json()["id"] == str(TENANT_A)


async def test_api_token_with_foreign_tenant_claim_is_rejected(client):
    """JWT hợp lệ (đúng chữ ký) nhưng `tid` = tenant B cho user A → 403, không lộ dữ liệu."""
    await _seed_scenario()
    settings = get_settings()
    from app.core.security import create_access_token

    forged, _ = create_access_token(user_id=USER_A1, tenant_id=TENANT_B, role="owner", settings=settings)
    response = await client.get("/api/v1/tenants/current", headers=auth_header(forged))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MEMBERSHIP_INACTIVE"

    members = await client.get("/api/v1/tenants/current/members", headers=auth_header(forged))
    assert members.status_code == 403


async def test_api_same_tenant_member_cannot_administer_workspace(client):
    """Trong cùng tenant, analyst dùng chung dữ liệu workspace nhưng không có quyền admin."""
    await _seed_scenario()
    settings = get_settings()
    from app.core.security import create_access_token

    analyst, _ = create_access_token(user_id=USER_A2, tenant_id=TENANT_A, role="analyst", settings=settings)
    renamed = await client.patch(
        "/api/v1/tenants/current", json={"name": "Đổi tên"}, headers=auth_header(analyst)
    )
    assert renamed.status_code == 403
    invited = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": "x@example.com", "role": "viewer"},
        headers=auth_header(analyst),
    )
    assert invited.status_code == 403

    me = await client.get("/api/v1/auth/me", headers=auth_header(analyst))
    assert me.status_code == 200
    assert "password_hash" not in me.text and "argon2" not in me.text


# ----------------------------------------------------------------- 3. worker scope
async def test_worker_only_sees_assigned_tenant():
    """Worker ký context cho tenant A: chỉ thấy dữ liệu A, không đọc/ghi/xoá được B."""
    await _seed_scenario()
    engine = _engine("WORKER_DATABASE_URL")
    async with engine.begin() as conn:
        await set_worker_context(conn, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM channels WHERE tenant_id = :a", a=TENANT_A) == 1
        assert await _count(conn, "SELECT count(*) FROM channels WHERE tenant_id = :b", b=TENANT_B) == 0
        assert (
            await _count(conn, "SELECT count(*) FROM background_jobs WHERE tenant_id = :b", b=TENANT_B) == 0
        )

        assert (
            await conn.scalar(
                text("UPDATE channels SET title = 'hacked' WHERE tenant_id = :b RETURNING 1"), {"b": TENANT_B}
            )
            is None
        )
        assert (
            await conn.scalar(
                text("DELETE FROM background_jobs WHERE tenant_id = :b RETURNING 1"), {"b": TENANT_B}
            )
            is None
        )
    await engine.dispose()

    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        assert (
            await conn.scalar(text("SELECT title FROM channels WHERE id = :id"), {"id": CHANNEL_B})
            == "Kênh của B"
        )
        assert await _count(conn, "SELECT count(*) FROM background_jobs WHERE id = :id", id=JOB_B) == 1
    await admin.dispose()


async def test_worker_without_context_or_with_foreign_tenant_is_blind():
    """Không context, chữ ký của tenant khác, chữ ký hết hạn → 0 dòng."""
    await _seed_scenario()
    engine = _engine("WORKER_DATABASE_URL")

    async with engine.begin() as conn:
        assert await _count(conn, "SELECT count(*) FROM channels") == 0

    async with engine.begin() as conn:
        await forge_worker_context(conn, tenant_id=TENANT_B)  # không chữ ký
        assert await _count(conn, "SELECT count(*) FROM channels") == 0

    async with engine.begin() as conn:
        signed_a = worker_context(TENANT_A, settings=get_settings())
        await forge_worker_context(
            conn, tenant_id=TENANT_B, signature=signed_a["app.worker_sig"], exp=signed_a["app.worker_exp"]
        )
        assert await _count(conn, "SELECT count(*) FROM channels") == 0

    async with engine.begin() as conn:
        await set_worker_context(conn, tenant_id=TENANT_A, now=int(time.time()) - 10_000)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0

    await engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT count(*) FROM users",
        "SELECT count(*) FROM tenants",
        "SELECT * FROM tenant_member_directory()",
        "SELECT * FROM my_workspaces()",
    ],
)
async def test_worker_cannot_read_users_tenants_or_pii_functions(statement):
    """Worker không đọc `users`/`tenants`, không EXECUTE hàm PII, không lấy danh sách tenant uỷ quyền."""
    await _seed_scenario()
    engine = _engine("WORKER_DATABASE_URL")
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await set_worker_context(conn, tenant_id=TENANT_A)
            await conn.execute(text(statement))
    await engine.dispose()


# ----------------------------------------------------------------- 4. chữ ký & thời hạn
@pytest.mark.parametrize(
    "case",
    ["missing", "wrong_key", "expired", "swapped_tenant", "swapped_user", "replayed_from_other_user"],
)
async def test_identity_signature_forgery_matrix(case):
    """Mọi biến thể giả mạo identity context đều trả 0 dòng."""
    await _seed_scenario()
    settings = get_settings()
    engine = _engine("DATABASE_URL")

    async with engine.begin() as conn:
        if case == "missing":
            await forge_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)
        elif case == "wrong_key":
            forged = user_context(
                USER_A1, TENANT_A, settings=settings.model_copy(update={"RLS_SIGNING_KEY": "x" * 48})
            )
            await forge_user_context(
                conn,
                user_id=USER_A1,
                tenant_id=TENANT_A,
                signature=forged["app.identity_sig"],
                exp=forged["app.identity_exp"],
            )
        elif case == "expired":
            await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A, now=int(time.time()) - 10_000)
        elif case == "swapped_tenant":
            signed = user_context(USER_A1, TENANT_A, settings=settings)
            await forge_user_context(
                conn,
                user_id=USER_A1,
                tenant_id=TENANT_B,
                signature=signed["app.identity_sig"],
                exp=signed["app.identity_exp"],
            )
        elif case == "swapped_user":
            signed = user_context(USER_A1, TENANT_A, settings=settings)
            await forge_user_context(
                conn,
                user_id=USER_B1,
                tenant_id=TENANT_A,
                signature=signed["app.identity_sig"],
                exp=signed["app.identity_exp"],
            )
        else:  # replayed_from_other_user: chữ ký hợp lệ của A1 nhưng khai là A2
            signed = user_context(USER_A1, TENANT_A, settings=settings)
            await forge_user_context(
                conn,
                user_id=USER_A2,
                tenant_id=TENANT_A,
                signature=signed["app.identity_sig"],
                exp=signed["app.identity_exp"],
            )
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        assert await _count(conn, "SELECT count(*) FROM tenants") == 0
        assert await conn.scalar(text("SELECT app_identity_verified_user()")) is None
    await engine.dispose()


async def test_valid_signature_expires_after_ttl():
    """Context đúng chữ ký nhưng quá `RLS_CONTEXT_TTL_SECONDS` → 0 dòng."""
    await _seed_scenario()
    settings = get_settings()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(
            conn,
            user_id=USER_A1,
            tenant_id=TENANT_A,
            now=int(time.time()) - settings.RLS_CONTEXT_TTL_SECONDS - 5,
        )
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM channels") == 1
    await engine.dispose()


async def test_role_cross_use_of_context_is_rejected():
    """`app_rw` dùng context worker và ngược lại đều 0 dòng (hàm xác minh kiểm tra role)."""
    await _seed_scenario()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_worker_context(conn, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
    await engine.dispose()

    engine = _engine("WORKER_DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
    await engine.dispose()


async def test_key_rotation_invalidates_old_signatures():
    """Xoay khoá trong `app_rls_secret` làm chữ ký cũ vô hiệu (0 dòng), khoá mới hoạt động."""
    await _seed_scenario()
    settings = get_settings()
    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)
        assert await _count(conn, "SELECT count(*) FROM channels") == 1
    await engine.dispose()

    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        await conn.execute(
            text("UPDATE app_rls_secret SET secret = convert_to('rotated-key-' || repeat('r', 40), 'UTF8')")
        )
    await admin.dispose()

    engine = _engine("DATABASE_URL")
    async with engine.begin() as conn:
        await set_user_context(conn, user_id=USER_A1, tenant_id=TENANT_A)  # khoá cũ
        assert await _count(conn, "SELECT count(*) FROM channels") == 0
        rotated = settings.model_copy(update={"RLS_SIGNING_KEY": "rotated-key-" + "r" * 40})
        signed = user_context(USER_A1, TENANT_A, settings=rotated)
        await forge_user_context(
            conn,
            user_id=USER_A1,
            tenant_id=TENANT_A,
            signature=signed["app.identity_sig"],
            exp=signed["app.identity_exp"],
        )
        assert await _count(conn, "SELECT count(*) FROM channels") == 1
    await engine.dispose()

    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        await conn.execute(
            text("UPDATE app_rls_secret SET secret = convert_to(:k, 'UTF8')"), {"k": settings.RLS_SIGNING_KEY}
        )
    await admin.dispose()


# ----------------------------------------------------------------- 5. role & owner
async def test_runtime_roles_have_no_bypassrls_and_no_membership():
    """Role runtime: không superuser/BYPASSRLS/CREATEROLE, không membership."""
    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcanlogin "
                        "FROM pg_roles WHERE rolname IN "
                        "('app_rw','app_auth','app_worker','app_migrator','app_definer')"
                    )
                )
            )
            .mappings()
            .all()
        )
        roles = {row["rolname"]: row for row in rows}

        for name in ("app_rw", "app_auth", "app_worker", "app_migrator"):
            assert roles[name]["rolsuper"] is False
            assert roles[name]["rolbypassrls"] is False
            assert roles[name]["rolcreaterole"] is False
            assert roles[name]["rolcanlogin"] is True
        assert roles["app_definer"]["rolcanlogin"] is False
        assert roles["app_definer"]["rolbypassrls"] is True

        memberships = await conn.scalar(
            text(
                "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid "
                "WHERE r.rolname LIKE 'app_%'"
            )
        )
        assert int(memberships) == 0

        owners = dict(
            (
                await conn.execute(
                    text(
                        "SELECT c.relname, pg_get_userbyid(c.relowner) FROM pg_class c "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'public' AND c.relkind = 'r'"
                    )
                )
            ).all()
        )
        assert owners["app_rls_secret"] == "app_definer"
        assert set(owners.values()) <= {"app_migrator", "app_definer"}, owners
    await admin.dispose()


@pytest.mark.parametrize(
    ("env_key", "targets"),
    [
        ("DATABASE_URL", ("app_definer", "app_migrator", "app_auth", "app_worker")),
        ("AUTH_DATABASE_URL", ("app_definer", "app_migrator", "app_rw", "app_worker")),
        ("WORKER_DATABASE_URL", ("app_definer", "app_migrator", "app_rw", "app_auth")),
        ("MIGRATOR_DATABASE_URL", ("app_definer", "app_rw", "app_auth", "app_worker")),
    ],
)
async def test_app_roles_cannot_set_role_or_read_secret_table(env_key, targets):
    """Mọi role ứng dụng: `SET ROLE` sang role khác bị từ chối, `app_rls_secret` bị từ chối."""
    await _seed_scenario()
    engine = _engine(env_key)
    for target in targets:
        with pytest.raises(ProgrammingError):
            async with engine.begin() as conn:
                await conn.execute(text(f"SET ROLE {target}"))
    with pytest.raises(ProgrammingError):
        async with engine.begin() as conn:
            await conn.execute(text("SELECT * FROM app_rls_secret"))
    await engine.dispose()


async def test_superuser_owner_can_read_everything_documented():
    """Chủ database (`postgres`) đọc được mọi tenant — ranh giới tin cậy đã ghi trong SECURITY_PLAN §5.1."""
    await _seed_scenario()
    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        assert await _count(conn, "SELECT count(*) FROM channels") == 2
        assert await _count(conn, "SELECT count(*) FROM app_rls_secret") == 1
    await admin.dispose()


async def test_every_tenant_table_policy_has_no_worker_bypass():
    """Toàn bộ 16 bảng tenant: policy `tenant_isolation` dùng context ký, không có nhánh worker cũ."""
    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "SELECT tablename, qual, with_check FROM pg_policies "
                        "WHERE policyname = 'tenant_isolation' ORDER BY tablename"
                    )
                )
            )
            .mappings()
            .all()
        )
        forced = await conn.scalar(
            text(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relrowsecurity AND c.relforcerowsecurity"
            )
        )
    await admin.dispose()

    # 14 bảng dùng policy `tenant_isolation` + `audit_logs`; `memberships` tách 4 policy theo lệnh.
    assert len(rows) == 15
    for row in rows:
        assert "app_identity_verified_worker_tenant" in row["qual"], row["tablename"]
        assert "app_identity_verified_worker_tenant" in row["with_check"], row["tablename"]
        assert "current_user = 'app_worker'" not in row["qual"], row["tablename"]
        assert "app_authorized_tenant_ids" in row["qual"], row["tablename"]
    assert int(forced) >= 18

    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        membership_policies = (
            (
                await conn.execute(
                    text("SELECT policyname, qual FROM pg_policies WHERE tablename = 'memberships'")
                )
            )
            .mappings()
            .all()
        )
        tenant_policies = (
            (await conn.execute(text("SELECT policyname, qual FROM pg_policies WHERE tablename = 'tenants'")))
            .mappings()
            .all()
        )
    await admin.dispose()

    assert {row["policyname"] for row in membership_policies} == {
        "memberships_select",
        "memberships_insert",
        "memberships_update",
        "memberships_delete",
    }
    for row in membership_policies:
        assert "current_user = 'app_worker'" not in (row["qual"] or "")
    assert {row["policyname"] for row in tenant_policies} == {
        "tenants_self_select",
        "tenants_self_insert",
        "tenants_self_update",
    }


# ----------------------------------------------------------------- 7. harden bổ sung (vòng 3)
async def test_app_roles_cannot_create_objects_in_public_schema():
    """Role phục vụ request không được tạo bảng/function trong `public` (chặn chiếm `search_path`).

    `app_migrator` là ngoại lệ có chủ đích: nó phải tạo bảng khi chạy migration (xem R-6).
    """
    for env_key in ("DATABASE_URL", "AUTH_DATABASE_URL", "WORKER_DATABASE_URL"):
        engine = _engine(env_key)
        async with engine.connect() as conn:
            with pytest.raises(ProgrammingError):
                await conn.execute(text("CREATE TABLE public.rls_probe_escape (id int)"))
            await conn.rollback()
        await engine.dispose()


async def test_startup_guard_refuses_table_without_force_rls():
    """Guard khởi động phải từ chối phục vụ nếu có bảng `tenant_id` không bật FORCE RLS (R-6)."""
    from app.db.session import verify_runtime_role

    admin = _engine("MIGRATION_DATABASE_URL")
    async with admin.begin() as conn:
        await conn.execute(text("CREATE TABLE IF NOT EXISTS zz_guard_probe (tenant_id uuid)"))
    try:
        engine = _engine("DATABASE_URL")
        with pytest.raises(RuntimeError, match="zz_guard_probe"):
            await verify_runtime_role(engine)
        await engine.dispose()

        async with admin.begin() as conn:
            await conn.execute(text("ALTER TABLE zz_guard_probe ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text("ALTER TABLE zz_guard_probe FORCE ROW LEVEL SECURITY"))
        engine = _engine("DATABASE_URL")
        assert await verify_runtime_role(engine) == "app_rw"
        await engine.dispose()
    finally:
        async with admin.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS zz_guard_probe"))
        await admin.dispose()


async def test_register_and_invitation_accept_survive_tenant_hardening(client):
    """Luồng thật vẫn chạy sau `0007`: đăng ký (tenant rỗng) và nhận lời mời (có membership)."""
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"reg-owner-{suffix}@example.com"
    member_email = f"reg-member-{suffix}@example.com"
    password = "MatKhauRatManh123"

    registered = await client.post(
        "/api/v1/auth/register",
        json={"email": owner_email, "password": password, "workspace_name": f"WS {suffix}"},
    )
    assert registered.status_code == 201, registered.text
    owner = registered.json()

    me = await client.get("/api/v1/auth/me", headers=auth_header(owner["access_token"]))
    assert me.status_code == 200
    assert owner["tenant_id"] in [t["id"] for t in me.json()["tenants"]]

    invitation = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": member_email, "role": "analyst"},
        headers=auth_header(owner["access_token"]),
    )
    assert invitation.status_code == 201, invitation.text

    joined = await client.post(
        "/api/v1/auth/register",
        json={"email": member_email, "password": password, "workspace_name": f"WS member {suffix}"},
    )
    assert joined.status_code == 201, joined.text
    accepted = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": invitation.json()["token"]},
        headers=auth_header(joined.json()["access_token"]),
    )
    assert accepted.status_code == 200, accepted.text

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": member_email, "password": password, "tenant_id": owner["tenant_id"]},
    )
    assert login.status_code == 200, login.text
    members = await client.get(
        "/api/v1/tenants/current/members", headers=auth_header(login.json()["access_token"])
    )
    assert members.status_code == 200
    assert {row["email"] for row in members.json()} == {owner_email, member_email}
