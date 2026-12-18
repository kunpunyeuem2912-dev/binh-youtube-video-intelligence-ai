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

RLS_KEYS = {"app.tenant_id", "app.user_id", "app.invitation_token", "app.refresh_token"}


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


def set_rls_context(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    invitation_token: str | None = None,
) -> None:
    context: dict[str, str] = {}
    if tenant_id:
        context["app.tenant_id"] = str(tenant_id)
    if user_id:
        context["app.user_id"] = str(user_id)
    if invitation_token:
        context["app.invitation_token"] = invitation_token
    session.sync_session.info["rls"] = context


async def apply_rls(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    invitation_token: str | None = None,
    refresh_token: str | None = None,
) -> None:
    """Đặt biến RLS ngay trong transaction hiện tại (khi id chỉ biết sau khi query)."""
    pairs = {
        "app.tenant_id": tenant_id,
        "app.user_id": user_id,
        "app.invitation_token": invitation_token,
        "app.refresh_token": refresh_token,
    }
    for key, value in pairs.items():
        if value:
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
    role: str = ROLE_RW,
) -> AsyncIterator[AsyncSession]:
    async with get_session_factory(role)() as session:
        set_rls_context(session, tenant_id=tenant_id, user_id=user_id)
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
    return str(row["role"])
