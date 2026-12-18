"""Engine async và cơ chế đặt context RLS cho từng transaction."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.identity import user_context, worker_context

RLS_KEYS = {
    "app.tenant_id",
    "app.user_id",
    "app.identity_exp",
    "app.identity_sig",
    "app.worker_tenant",
    "app.worker_exp",
    "app.worker_sig",
    "app.invitation_token",
    "app.refresh_token",
}


@event.listens_for(Session, "after_begin")
def _apply_rls_context(session: Session, transaction: Any, connection: Any) -> None:
    """Đặt biến phiên Postgres trước truy vấn đầu tiên của transaction."""
    context: dict[str, str] | None = session.info.get("rls")
    if not context:
        return
    for key, value in context.items():
        if key not in RLS_KEYS:
            raise ValueError(f"RLS key không hợp lệ: {key}")
        connection.execute(text("SELECT set_config(:key, :value, true)"), {"key": key, "value": str(value)})


ROLE_RW = "rw"
ROLE_AUTH = "auth"
ROLE_WORKER = "worker"


def build_engine(settings: Settings | None = None, url: str | None = None) -> AsyncEngine:
    settings = settings or get_settings()
    return create_async_engine(
        url or settings.DATABASE_URL,
        echo=settings.DB_ECHO,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_POOL_SIZE,
        pool_pre_ping=True,
    )


_engines: dict[str, AsyncEngine] = {}
_factories: dict[str, async_sessionmaker[AsyncSession]] = {}


def _role_url(role: str) -> str:
    settings = get_settings()
    if role == ROLE_AUTH:
        return settings.auth_database_url
    if role == ROLE_WORKER:
        return settings.worker_database_url
    return settings.DATABASE_URL


def get_engine(role: str = ROLE_RW) -> AsyncEngine:
    if role not in _engines:
        _engines[role] = build_engine(url=_role_url(role))
    return _engines[role]


def get_session_factory(role: str = ROLE_RW) -> async_sessionmaker[AsyncSession]:
    if role not in _factories:
        _factories[role] = async_sessionmaker(get_engine(role), expire_on_commit=False, autoflush=False)
    return _factories[role]


def _signed_context(
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    worker_tenant: uuid.UUID | str | None = None,
    settings: Settings | None = None,
) -> dict[str, str]:
    """Context RLS kèm chữ ký; không có chữ ký thì policy trả 0 dòng."""
    settings = settings or get_settings()
    context: dict[str, str] = {}
    if user_id:
        context.update(user_context(user_id, tenant_id, settings=settings))
    elif tenant_id:
        # Tenant không kèm danh tính đã ký thì vô nghĩa với policy — không gửi lên.
        context["app.tenant_id"] = str(tenant_id).lower()
    if worker_tenant:
        context.update(worker_context(worker_tenant, settings=settings))
    return context


def set_rls_context(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    worker_tenant: uuid.UUID | str | None = None,
    invitation_token: str | None = None,
) -> None:
    context = _signed_context(tenant_id=tenant_id, user_id=user_id, worker_tenant=worker_tenant)
    if invitation_token:
        context["app.invitation_token"] = invitation_token
    session.sync_session.info["rls"] = context


async def apply_rls(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    worker_tenant: uuid.UUID | str | None = None,
    invitation_token: str | None = None,
    refresh_token: str | None = None,
) -> None:
    """Đặt biến RLS ngay trong transaction hiện tại (khi id chỉ biết sau khi query)."""
    context = _signed_context(tenant_id=tenant_id, user_id=user_id, worker_tenant=worker_tenant)
    if invitation_token:
        context["app.invitation_token"] = invitation_token
    if refresh_token:
        context["app.refresh_token"] = refresh_token
    for key, value in context.items():
        await session.execute(
            text("SELECT set_config(:key, :value, true)"), {"key": key, "value": str(value)}
        )


async def get_db() -> AsyncIterator[AsyncSession]:
    """Session của role `app_rw` cho endpoint thường."""
    async with get_session_factory()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def get_auth_db() -> AsyncIterator[AsyncSession]:
    """Session của role `app_auth` — chỉ dùng cho endpoint xác thực (có quyền đọc hash)."""
    async with get_session_factory(ROLE_AUTH)() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def session_scope(
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    worker_tenant: uuid.UUID | str | None = None,
    role: str = ROLE_RW,
) -> AsyncIterator[AsyncSession]:
    async with get_session_factory(role)() as session:
        set_rls_context(session, tenant_id=tenant_id, user_id=user_id, worker_tenant=worker_tenant)
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    for engine in _engines.values():
        await engine.dispose()
    _engines.clear()
    _factories.clear()


PRIVILEGED_ROLE_ATTRS = ("rolsuper", "rolbypassrls", "rolcreaterole")


async def verify_runtime_role(engine: AsyncEngine) -> str:
    """Từ chối chạy nếu role kết nối có quyền vượt least privilege.

    Chặn cấu hình sai (ví dụ trỏ `DATABASE_URL` vào `postgres`): khi đó RLS bị bỏ qua
    hoàn toàn và mọi test cách ly trở nên vô nghĩa.
    """
    async with engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text(
                        "SELECT current_user AS role, rolsuper, rolbypassrls, rolcreaterole "
                        "FROM pg_roles WHERE rolname = current_user"
                    )
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise RuntimeError("Không xác định được role database hiện tại")
    dangerous = [attr for attr in PRIVILEGED_ROLE_ATTRS if row[attr]]
    if dangerous:
        raise RuntimeError(
            f"Role '{row['role']}' có quyền {', '.join(dangerous)}: API/worker phải dùng role "
            "ứng dụng không phải superuser, không BYPASSRLS, không CREATEROLE"
        )

    async with engine.connect() as conn:
        unprotected: list[str] = list(
            (
                await conn.execute(
                    text(
                        "SELECT c.relname FROM pg_class c "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'public' AND c.relkind = 'r' "
                        "AND EXISTS (SELECT 1 FROM information_schema.columns col "
                        "  WHERE col.table_schema = 'public' AND col.table_name = c.relname "
                        "  AND col.column_name = 'tenant_id') "
                        "AND NOT (c.relrowsecurity AND c.relforcerowsecurity)"
                    )
                )
            ).scalars()
        )
    if unprotected:
        raise RuntimeError(
            "Bảng có tenant_id nhưng không bật FORCE ROW LEVEL SECURITY: "
            f"{', '.join(sorted(unprotected))} — từ chối khởi động để không phục vụ dữ liệu không cách ly"
        )
    return str(row["role"])
